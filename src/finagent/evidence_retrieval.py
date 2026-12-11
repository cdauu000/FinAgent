"""Local projection of admitted facts and typed narrative, with canonical rechecks."""
import json
import math
import re
import unicodedata

from .contracts.base import ContractError
from .financial_kernel import calculate
from .manifest import pin_manifest
from .statements import fingerprint
from .table_structure import folded

DDL = """CREATE TABLE IF NOT EXISTS evidence_projection (
 source TEXT NOT NULL, pin TEXT NOT NULL REFERENCES outbox(pin), item TEXT NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(source,item))"""


def tokens(text):
    return re.findall(r"[^\W_]+",unicodedata.normalize("NFC",text.casefold()),re.UNICODE)


def bm25(documents,query,*,fold_accents=False):
    tokenize=(lambda text:tokens(folded(text))) if fold_accents else tokens
    terms=set(tokenize(query))
    if not documents or not terms:
        return []
    vectors=[tokenize(doc["lexical"]) for doc in documents]
    mean=sum(map(len,vectors))/len(vectors)
    if not mean:
        return []
    weights={}
    for term in terms:
        frequency=sum(term in vector for vector in vectors)
        weights[term]=math.log1p((len(vectors)-frequency+0.5)/(frequency+0.5))
    results=[]
    for doc,vector in zip(documents,vectors):
        normalizer=1.2*(0.25+0.75*len(vector)/mean)
        score=sum(weights[t]*2.2*vector.count(t)/(vector.count(t)+normalizer) for t in sorted(terms))
        if score:
            results.append((score,doc))
    return [doc for _,doc in sorted(results,key=lambda x:(-x[0],x[1]["snapshot"],x[1]["id"]))]


def fuse_ranks(*rankings):
    scores,documents={},{}
    for ranking in rankings:
        for rank,doc in enumerate(ranking,start=1):
            key=(doc["snapshot"],doc["id"])
            documents[key]=doc
            scores[key]=scores.get(key,0)+1/(3+rank)
    return [documents[key] for key in sorted(scores,key=lambda key:(-scores[key],key))]


def evidence_documents(body,regions,notes,ref):
    source=ref.source.model_dump(mode="json")
    base=dict(snapshot=ref.sha256,revision=ref.revision,source=source)
    entities={(f["entity"],f["context"]["scope"]) for f in body["facts"]}
    documents=[]
    for fact in body["facts"]:
        resolved=(fact["context"]["state"]=="RESOLVED" or body.get("reporting") is not None
            and fact.get("reporting")==body["reporting"] and fact["context"]["ambiguities"]==["precision"])
        if fact["grade"] not in ("A","B") or not resolved:
            raise ContractError("INDEX_FACT_ELIGIBILITY")
        identifier=fact["candidate_id"]
        row=dict(base,kind="ADMITTED_FACT",id=identifier,concept=fact["concept"],statement=fact["statement"],
                 entity=fact["entity"],scope=fact["context"]["scope"],period=fact["context"]["period"],
                 grade=fact["grade"],value=fact["value"],support=fact["support_sha256"],region=regions[identifier],
                 role=fact["context"]["row_role"],lexical=fact["concept"]+" "+(fact["printed_code"] or ""))
        documents.append(row | ({"reporting":fact["reporting"]} if "reporting" in fact else {}))
    # The note layout carries document-level context only when canonical facts agree.
    if len(entities)==1:
        entity,scope=next(iter(entities))
        for note in notes:
            documents.append(dict(base,**note,entity=entity,scope=scope,period=None,concept=None,grade=None,lexical=note["text"]))
    return documents


class EvidenceIndex:
    def __init__(self,store):
        self.store=store
        with store.transaction() as db:
            db.execute(DDL)

    def apply(self,ctx,ref):
        with self.store.transaction() as db:
            body,regions,notes=self.store.projection(db,ctx,ref,"consume")
            if self.store.head(db,ref.source)["pin"]!=ref.sha256:
                raise ContractError("STALE_PROJECTION_EVENT")
            applied=self.store.acknowledge(db,ref,"m4-evidence-projection")
            if applied:
                db.execute("DELETE FROM evidence_projection WHERE source=?",(ref.source.source_id.root,))
                docs=evidence_documents(body,regions,notes,ref)
                db.executemany("INSERT INTO evidence_projection VALUES(?,?,?,?)",[
                    (ref.source.source_id.root,ref.sha256,d["id"],json.dumps(d)) for d in docs])
            self.store.authorize(ctx,ref.source,"consume")
            return applied

    def search(self,ctx,refs,*,query="",filters=None,limit=10,kind="ADMITTED_FACT"):
        filters=filters or {}
        allowed={"tenant","entity","document","source_id","concept","period","scope","statement","revision","snapshot","grade","evidence"}
        if (set(filters)-allowed or kind not in ("ADMITTED_FACT","NARRATIVE_OBSERVATION") or
                not 1<=len(refs)<=16 or len(set(refs))!=len(refs) or not 1<=limit<=64 or len(query)>512):
            raise ContractError("INVALID_EVIDENCE_QUERY")
        output=[]
        with self.store.transaction() as db:
            for ref in refs:
                self.store.authorize(ctx,ref.source,"read")
                head=self.store.head(db,ref.source)
                if not head or head["pin"]!=ref.sha256 or head["removed"]:
                    continue
                rows=db.execute("SELECT payload FROM evidence_projection WHERE source=? AND pin=?",
                                (ref.source.source_id.root,ref.sha256)).fetchall()
                canonical,regions,notes=self.store.projection(db,ctx,ref)
                authoritative={doc["id"]:doc for doc in evidence_documents(canonical,regions,notes,ref)}
                for raw in rows:
                    row=json.loads(raw["payload"])
                    if authoritative.get(row["id"])!=row or row["kind"]!=kind:
                        continue
                    values=row | {"tenant":row["source"]["tenant_id"],"document":row["source"]["document_id"],
                                  "source_id":row["source"]["source_id"],"evidence":row["id"]}
                    if all(values.get(k)==v for k,v in filters.items()):
                        output.append(row)
        if not query:
            ranked=sorted(output,key=lambda d:(d["snapshot"],d["id"]))[:limit]
        elif kind=="NARRATIVE_OBSERVATION":
            folded_hits=bm25(output,query,fold_accents=True)
            exact=bm25(output,query) if tokens(query)!=tokens(folded(query)) else []
            seen={(doc["snapshot"],doc["id"]) for doc in exact}
            ranked=[*exact,*(doc for doc in folded_hits if (doc["snapshot"],doc["id"]) not in seen)][:limit]
        else:
            ranked=bm25(output,query)[:limit]
        # Rank outside the transaction. Resolve current ACL and tombstone immediately before return.
        with self.store.transaction() as db:
            for ref in refs:
                self.store.authorize(ctx,ref.source,"read")
            verified=[]
            for ref in refs:
                head=self.store.head(db,ref.source)
                if head and head["pin"]==ref.sha256 and not head["removed"]:
                    self.store.pinned(db,ctx,ref,"read")
                    verified.extend(d for d in ranked if d["snapshot"]==ref.sha256)
        return [{k:v for k,v in d.items() if k!="lexical"} for d in ranked if d in verified]

    def calculation_evidence(self,ctx,expected,profile,ratio,period,*,variant="default",**pin_parameters):
        manifest=pin_manifest(self.store,ctx,profile=profile,**pin_parameters)
        result=calculate(manifest,profile,ratio,period,variant=variant,
                         public_development=self.store.public_development,as_reported=self.store.as_reported)
        if result["status"]!="AVAILABLE" or result["sha256"]!=expected:
            raise ContractError("CALCULATION_PIN_CHANGED")
        for release in manifest.selected:
            self.store.read(ctx,release.snapshot)
        return dict(kind="DERIVED_CALCULATION",id=result["sha256"],calculation=result)
