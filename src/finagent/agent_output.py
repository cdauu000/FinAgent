"""Closed local draft, independent byte verification, and authoritative receipt."""
from datetime import datetime, timezone
from fractions import Fraction
import json
import secrets
from typing import NamedTuple

from .contracts.agent import AnswerDraft, AnswerSet, DraftNode
from .contracts.analytics import AsReportedSnapshotManifest, Requirement
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import LocaleProfile
from .contracts.publication import PublicDevSnapshotRef, SnapshotRef
from .local_store import digest
from .financial_analysis import exact,trend
from .financial_kernel import REGISTRY,calculate,fact_for
from .manifest import manifest_hash
from .native_numbers import normalize
from .public_development import AS_REPORTED, ReportedFlowApproval
from .statements import fingerprint

ENCODING = "m5-json-1"
VERIFIER = "m5-verifier-1"
PHRASES = {"ANSWER":"Evidence verified","CAVEATS":"Evidence verified with limitations",
           "ABSTAIN":"Required evidence unavailable","CLARIFICATION":"Selection needs clarification"}
RELATIONS = {"INCREASED":"Increased","DECREASED":"Decreased","UNCHANGED":"Unchanged",
             "NEGATIVE":"Negative","MATCH":"Matches the admitted value","MISMATCH":"Differs from the admitted value"}
WARNINGS = {
    "TERM_DEPOSITS_NOT_IMMEDIATE_CASH":"Term deposits may not be immediately available as cash",
    "RECEIVABLES_BASIS_130":"Chỉ số vòng quay đang được tính dựa trên Tổng các khoản phải thu (130) thay vì Phải thu khách hàng (131)",
    "SOURCE_INEXACT":"Calculation rounded under the pinned numeric profile",
    "AS_REPORTED_PRECISION_UNKNOWN":"Values as reported. Precision before presentation is unknown.",
}


def canonical(payload):
    return json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")


def citation_set(outcome):
    subject=outcome.claim or outcome.relation
    return subject.citations if subject else ()


def header(answer):
    return dict(encoding=ENCODING,status=answer.status,message=PHRASES[answer.status],
        policy=answer.policy,mode=answer.mode,tier=answer.tier,manifest=answer.manifest,trace=answer.trace,
        selection=answer.selection.model_dump(mode="json") if answer.selection else None,next_actions=list(answer.next_actions))


def reference_manifest(answer):
    refs={}
    for index,outcome in enumerate(answer.outcomes):
        prefix=f"outcome-{index}"
        refs[prefix]=("phrase_ref",dict(target=outcome.target,verdict=outcome.verdict,reason=outcome.reason,
            missing=[m.model_dump(mode="json") for m in outcome.missing],details=list(outcome.details)))
        if outcome.claim:
            refs[prefix+"-claim"]=("claim_ref",outcome.claim.model_dump(mode="json",exclude={"citations"}))
        if outcome.relation:
            refs[prefix+"-relation"]=("relation_ref",outcome.relation.model_dump(mode="json",exclude={"citations"}) |
                                      {"phrase":RELATIONS[outcome.relation.predicate]})
        if answer.selection and answer.selection.entity and (outcome.claim or outcome.relation):
            refs[prefix+"-entity"]=("entity_ref",answer.selection.entity)
        for i,w in enumerate(outcome.warnings):
            if w not in WARNINGS:
                raise ContractError("UNKNOWN_WARNING")
            refs[f"{prefix}-warning-{i}"]=("warning_ref",dict(id=w,message=WARNINGS[w]))
        for i,citation in enumerate(citation_set(outcome)):
            refs[f"{prefix}-citation-{i}"]=("citation_ref",citation.model_dump(mode="json"))
    return refs


def compose(refs):
    sections=[]
    for name,kind in refs.items():
        if kind=="phrase_ref":
            sections.append([])
        sections[-1].append(DraftNode(kind=kind,ref=name))
    return AnswerDraft(root=DraftNode(kind="sequence",children=tuple(
        DraftNode(kind="section",children=(nodes[0],DraftNode(kind="list",children=tuple(nodes[1:]))))
        if len(nodes)>1 else DraftNode(kind="section",children=tuple(nodes)) for nodes in sections)))


def validate(draft,refs):
    if not isinstance(draft,AnswerDraft):
        raise ContractError("DRAFT_SCHEMA")
    root=draft.root
    if root.kind!="sequence" or len(root.children)>8 or len(refs)>384:
        raise ContractError("DRAFT_LIMITS")
    actual=[]
    for section in root.children:
        if section.kind!="section" or not section.children or section.children[0].kind!="phrase_ref":
            raise ContractError("DRAFT_SECTION")
        start=section.children[0].ref
        leaves=[leaf for node in section.children for leaf in (node.children if node.kind=="list" else (node,))]
        for node in leaves:
            if (node.children or node.ref not in refs or refs[node.ref][0]!=node.kind or
                    not (node.ref==start or node.ref.startswith(start+"-"))):
                raise ContractError("DRAFT_REFERENCE")
            actual.append(node.ref)
    if actual!=list(refs):
        raise ContractError("DRAFT_COVERAGE_ORDER")
    return draft


def render(draft,answer,refs):
    sections=[]
    for section in draft.root.children:
        row={}
        row["warnings"],row["citations"]=[],[]
        leaves=(leaf for node in section.children for leaf in (node.children if node.kind=="list" else (node,)))
        for node in leaves:
            _,payload=refs[node.ref]
            if node.kind=="phrase_ref":
                row.update(payload)
            elif node.kind=="warning_ref":
                row["warnings"].append(payload)
            elif node.kind=="citation_ref":
                row["citations"].append(payload)
            elif node.kind=="entity_ref":
                row["entity"]=payload
            else:
                row["claim" if node.kind=="claim_ref" else "relation"]=payload
        sections.append(row)
    return canonical(dict(header(answer),outcomes=sections))


def expected_output(answer):
    """Verifier constructs the binding directly from Gate records, without the draft."""
    records=[]
    for outcome in answer.outcomes:
        data=outcome.model_dump(mode="json")
        claim=data.pop("claim")
        relation=data.pop("relation")
        data["citations"]=[c.model_dump(mode="json") for c in citation_set(outcome)]
        data["warnings"]=[{"id":w,"message":WARNINGS[w]} for w in outcome.warnings]
        if claim:
            del claim["citations"]
            data["claim"]=claim
        if relation:
            del relation["citations"]
            relation["phrase"]=RELATIONS[outcome.relation.predicate]
            data["relation"]=relation
        if answer.selection and answer.selection.entity and (claim or relation):
            data["entity"]=answer.selection.entity
        records.append(data)
    return canonical(header(answer)|{"outcomes":records})


DDL="""CREATE TABLE IF NOT EXISTS agent_verified_receipts (
 id TEXT PRIMARY KEY, binding TEXT NOT NULL, artifact BLOB NOT NULL)"""


class Delivery(NamedTuple):
    receipt: str
    artifact: bytes


def selection_hash(selection):
    return fingerprint(selection.model_dump(mode="json") if selection else None)


def sign(value):
    number=Fraction(value)
    return "negative" if number<0 else "positive" if number>0 else "zero"


def source_keys(inputs):
    return {(i["pin"],i["fact"],i["support"]) for i in inputs}


def citation_keys(citations):
    return {(c.snapshot,c.fact,c.support) for c in citations}


class OutputVerifier:
    def __init__(self,store):
        self.store=store
        with store.transaction() as db:
            db.execute(DDL)

    def check_sources(self,db,ctx,refs,*,policy=None,flow_policy=None):
        decisions=[]
        for ref in refs:
            body=self.store.pinned(db,ctx,ref,"read")
            if policy is not None and (body.get("policy"),body.get("flow_policy"))!=(policy,flow_policy):
                raise ContractError("VERIFIER_REPORTED_POLICY")
            if self.store.head(db,ref.source)["pin"]!=ref.sha256:
                raise ContractError("VERIFIER_STALE_SELECTION")
            self.store.native.blobs.read(ref.source,ctx)
            self.store.verify_symbol_publication(db,ctx,ref,body)
            decisions.append(require_current_authorization(ctx,ref.source.source_id.root,"read",
                self.store.native.blobs.authorizer).decision_ref)
        return decisions

    @staticmethod
    def verify_document_cause(ctx,ledger,recovery,objective,claim):
        state,observed=recovery.cause_round(ctx,ledger,objective,recovery.verify_lookup,"retrieve_context",verify=True)
        if state!="FOUND" or observed!=claim:
            raise ContractError("VERIFIER_CONTEXT_EVIDENCE")
        return dict(status="VERIFIED_SOURCE_STATED_CAUSE",claim=observed,answer=observed["quote"])

    @staticmethod
    def verify_document_metadata(ctx,ledger,recovery,claim):
        """Reopen the committed evidence before delivering a typed document claim."""
        state,observed=recovery.round(ctx,ledger,claim["field"],recovery.verify_lookup,"retrieve_context",verify=True)
        if state!="FOUND" or {k:v for k,v in claim.items() if k!="tool"}!={
                k:v for k,v in observed.items() if k!="tool"}:
            raise ContractError("VERIFIER_CONTEXT_EVIDENCE")
        value=observed["value"]
        if observed["field"]=="period":
            start_month,start_day,end_month,end_day=value
            answer=f"Năm kế toán hằng năm bắt đầu ngày {start_day:02d}/{start_month:02d} và kết thúc ngày {end_day:02d}/{end_month:02d}."
        else:
            answer=str(value)
        return dict(status="VERIFIED_DOCUMENT_METADATA",claim=observed,answer=answer)

    def verify_note_quote(self,ctx,ref,passage,*,entity,scope):
        self.store.authorize_output(ctx,"verify")
        with self.store.transaction() as db:
            self.check_sources(db,ctx,(ref,))
            body,_,notes=self.store.projection(db,ctx,ref)
            if {(fact["entity"],fact["context"]["scope"]) for fact in body["facts"]}!={(entity,scope)}:
                raise ContractError("VERIFIER_NOTE_CONTEXT")
            matches=[note for note in notes if note["id"]==passage["id"]]
            if (len(matches)!=1 or any(passage.get(key)!=value for key,value in matches[0].items())
                    or passage.get("source")!=ref.source.model_dump(mode="json") or passage.get("snapshot")!=ref.sha256
                    or passage.get("revision")!=ref.revision or passage.get("period") is not None):
                raise ContractError("VERIFIER_NOTE_EVIDENCE")
            note=matches[0]
            if (note["kind"]!="NARRATIVE_OBSERVATION" or not 0<len(note["text"])<=4096
                    or any(char.isnumeric() for char in note["text"])
                    or note["region"]["page"]["source"]!=ref.source.model_dump(mode="json")):
                raise ContractError("VERIFIER_NOTE_EVIDENCE")
            self.store.authorize_output(ctx,"deliver")
            self.store.authorize(ctx,ref.source,"read")
            return dict(status="VERIFIED_QUOTE",quote=note["text"],entity=entity,scope=scope,period=None,
                        citation=dict(snapshot=ref.sha256,revision=ref.revision,region=note["region"],
                                      text_sha256=digest(note["text"].encode())))

    def check_admitted_inputs(self,db,ctx,manifest):
        for release in manifest.selected:
            ref=release.snapshot
            body,regions,_=self.store.projection(db,ctx,ref)
            by_id={r["candidate_id"]:r for r in body["facts"]}
            for fact in manifest.facts:
                if fact.snapshot!=ref:
                    continue
                row=by_id.get(fact.fact_id)
                if row is None:
                    raise ContractError("VERIFIER_FACT_NOT_ADMITTED")
                binding=row["context"]
                supplied=(fact.concept,fact.statement,fact.entity,fact.scope,fact.period.model_dump(mode="json"),
                          fact.currency,fact.multiplier.value,fact.basis,fact.role,fact.value.value,fact.grade,fact.support,
                          fact.precision.model_dump(mode="json"),fact.region.model_dump(mode="json"))
                actual=(row["concept"],row["statement"],row["entity"],binding["scope"],binding["period"],binding["currency"],
                        binding["unit_multiplier"]["value"],binding["basis"],binding["row_role"],row["value"],row["grade"],
                        row["support_sha256"],binding["precision"],regions[fact.fact_id])
                reported=getattr(fact,"reporting",None)
                if supplied!=actual or (reported.model_dump(mode="json") if reported else None)!=row.get("reporting"):
                    raise ContractError("VERIFIER_ADMITTED_BINDING")

    def verify_claim(self,outcome,answer,manifest,request):
        claim=outcome.claim
        relation=outcome.relation
        target=outcome.target
        if claim and claim.variant=="relative_growth":
            if (target!="Revenue" or claim.label!=target or claim.unit!="ratio" or relation is None
                    or self.store.as_reported is not None or len(relation.periods)!=2
                    or claim.period!=relation.periods[-1] or claim.calculation!=relation.proof
                    or claim.basis!=relation.basis or claim.citations!=relation.citations
                    or outcome.warnings or claim.id!="claim-"+fingerprint([relation.proof,"relative_growth"])):
                raise ContractError("VERIFIER_CALCULATION")
            evaluation=trend(manifest,self.store.profile,target,relation.periods,
                             public_development=self.store.public_development)
            if (evaluation["status"]!="AVAILABLE" or evaluation["sha256"]!=relation.proof
                    or evaluation["changes"][0]["relative"] is None
                    or evaluation["changes"][0]["relative"]["value"]["value"]!=claim.value):
                raise ContractError("VERIFIER_CALCULATION")
        elif claim and claim.calculation:
            calc=calculate(manifest,self.store.profile,target,claim.period,variant=claim.variant,
                           public_development=self.store.public_development,as_reported=self.store.as_reported)
            expected_warnings=["AS_REPORTED_PRECISION_UNKNOWN"] if self.store.as_reported else []
            if calc.get("warning"):
                expected_warnings.append("RECEIVABLES_BASIS_130" if claim.variant=="total_receivables" else calc["warning"])
            if calc.get("inexact"):
                expected_warnings.append("SOURCE_INEXACT")
            if (calc["status"]!="AVAILABLE" or calc["sha256"]!=claim.calculation or calc["value"]!=claim.value
                    or claim.label!=target or claim.unit!="ratio" or claim.basis!=calc["inputs"][0]["basis"]
                    or claim.period not in answer.selection.periods or tuple(expected_warnings)!=outcome.warnings
                    or source_keys(calc["inputs"])!=citation_keys(claim.citations)):
                raise ContractError("VERIFIER_CALCULATION")
        elif claim:
            fact,_=fact_for(manifest,Requirement(concept=target,period=claim.period))
            reported=getattr(fact,"reporting",None)
            if (not fact or fact.value.value!=claim.value or (fact.precision.kind!="exact" and not reported) or fact.role=="memo"
                    or reported is not None and outcome.warnings!=("AS_REPORTED_PRECISION_UNKNOWN",)
                    or claim.label!=target or claim.basis!=fact.basis or claim.unit!=fact.currency or claim.variant!="reported"
                    or claim.period not in answer.selection.periods or
                    citation_keys(claim.citations)!={(fact.snapshot.sha256,fact.fact_id,fact.support)}):
                raise ContractError("VERIFIER_FACT")
        if claim and claim.sign!=sign(claim.value):
            raise ContractError("VERIFIER_SIGN")
        if relation and relation.predicate in ("INCREASED","DECREASED","UNCHANGED"):
            if relation.variant!="default" or len(relation.periods)!=2 or any(p not in answer.selection.periods for p in relation.periods):
                raise ContractError("VERIFIER_SEMANTIC_PROOF")
            evaluation=trend(manifest,self.store.profile,target,relation.periods,public_development=self.store.public_development)
            expected={"INCREASED":"INCREASE","DECREASED":"DECREASE","UNCHANGED":"FLAT"}
            if (evaluation["status"]!="AVAILABLE" or evaluation["sha256"]!=relation.proof
                    or evaluation["changes"][0]["direction"]!=expected[relation.predicate]
                    or evaluation["calculations"][0]["inputs"][0]["basis"]!=relation.basis
                    or source_keys(i for c in evaluation["calculations"] for i in c["inputs"])!=citation_keys(relation.citations)):
                raise ContractError("VERIFIER_SEMANTIC_PROOF")
        elif relation and relation.predicate=="NEGATIVE":
            facts=[f for f in manifest.facts if f.concept==target and f.period in answer.selection.periods
                   and f.precision.kind=="exact" and f.role!="memo" and f.currency=="VND" and Fraction(f.value.value)<0]
            for fact in facts:
                refs=[dict(snapshot=fact.snapshot.sha256,fact=fact.fact_id,support=fact.support,statement=fact.statement,
                           region=fact.region.model_dump(mode="json"))]
                claim_id="claim-"+fingerprint([manifest.sha256,target,refs])
                if (relation.periods==(fact.period,) and relation.basis==fact.basis and relation.variant=="reported"
                        and relation.proof==fingerprint([claim_id,"negative"]) and citation_keys(relation.citations)=={
                    (fact.snapshot.sha256,fact.fact_id,fact.support)}):
                    return
            raise ContractError("VERIFIER_SEMANTIC_PROOF")
        elif relation:
            self.verify_comparison(relation,target,answer,manifest,request)

    def verify_comparison(self,relation,target,answer,manifest,request):
        check=request.claim_to_check if request else None
        if not check or check.target!=target or relation.predicate not in ("MATCH","MISMATCH"):
            raise ContractError("VERIFIER_SEMANTIC_PROOF")
        literal=check.literal.strip()
        if check.unit=="percent" and not literal.endswith("%"):
            literal+="%"
        if check.unit=="ratio" and literal.endswith("%"):
            raise ContractError("VERIFIER_SEMANTIC_PROOF")
        normalized=normalize(literal,role="amount" if check.unit=="VND" else "ratio",
            locale=LocaleProfile(locale=check.locale),profile=self.store.profile)
        if normalized.status!="NUMERIC":
            raise ContractError("VERIFIER_SEMANTIC_PROOF")
        tested=Fraction(normalized.number.value.value)
        for period in answer.selection.periods:
            if (target,"default") in REGISTRY and check.unit!="VND":
                calc=calculate(manifest,self.store.profile,target,period,public_development=self.store.public_development)
                if calc["status"]!="AVAILABLE":
                    continue
                expected_keys=source_keys(calc["inputs"])
                refs=[dict(snapshot=i["pin"],fact=i["fact"],support=i["support"],statement=i["statement"],region=i["region"]) for i in calc["inputs"]]
                basis,variant=calc["inputs"][0]["basis"],"default"
                value=exact(calc)
            elif check.unit=="VND":
                fact,_=fact_for(manifest,Requirement(concept=target,period=period))
                if not fact or fact.currency!="VND" or fact.role=="memo" or fact.precision.kind!="exact":
                    continue
                expected_keys={(fact.snapshot.sha256,fact.fact_id,fact.support)}
                refs=[dict(snapshot=fact.snapshot.sha256,fact=fact.fact_id,support=fact.support,statement=fact.statement,
                           region=fact.region.model_dump(mode="json"))]
                basis,variant=fact.basis,"reported"
                value=Fraction(fact.value.value)
            else:
                continue
            decision="MATCH" if tested==value else "MISMATCH"
            claim_id="claim-"+fingerprint([manifest.sha256,target,refs])
            if (relation.predicate==decision and relation.periods==(period,) and relation.variant==variant and relation.basis==basis
                    and relation.proof==fingerprint([claim_id,decision,"exact-synthetic"])
                    and expected_keys==citation_keys(relation.citations)):
                return
        raise ContractError("VERIFIER_SEMANTIC_PROOF")

    def verify_and_issue(self,ctx,answer,manifest,artifact,ledger,*,request=None):
        self.store.authorize_output(ctx,"verify")
        if manifest is not None and not self.store.financial_ready():
            raise ContractError("POLICY_UNAPPROVED")
        answer=AnswerSet.model_validate(answer)
        approval=self.store.as_reported
        if approval is not None and (answer.policy!=approval.output_policy
                or manifest is not None and not isinstance(manifest,AsReportedSnapshotManifest)):
            raise ContractError("VERIFIER_REPORTED_POLICY")
        flow_policy=approval.flow_policy_evidence() if isinstance(approval,ReportedFlowApproval) else None
        ledger.check(final=True)
        if len(artifact)>262144 or artifact!=expected_output(answer):
            raise ContractError("ARTIFACT_MISMATCH")
        refs=tuple(r.snapshot for r in manifest.selected) if manifest else ()
        if (answer.manifest!=(manifest.sha256 if manifest else None) or
                manifest is not None and (manifest_hash(manifest)!=manifest.sha256 or manifest.tenant!=ctx.tenant_id.root)):
            raise ContractError("VERIFIER_MANIFEST_BINDING")
        pins={r.sha256:r for r in refs}
        by_fact={(f.snapshot.sha256,f.fact_id,f.support,f.statement,f.region) for f in manifest.facts} if manifest else set()
        for outcome in answer.outcomes:
            if outcome.verdict=="ABSTAIN" and (outcome.claim or outcome.relation):
                raise ContractError("VERIFIER_ABSTENTION_BINDING")
            if outcome.claim:
                binding=outcome.claim
                if not manifest or (binding.entity,binding.scope,binding.manifest)!=(manifest.entity,manifest.scope,manifest.sha256):
                    raise ContractError("VERIFIER_CLAIM_BINDING")
            if outcome.relation and (manifest is None or outcome.relation.subject!=outcome.target):
                raise ContractError("VERIFIER_CLAIM_BINDING")
            for citation in citation_set(outcome):
                if (citation.snapshot,citation.fact,citation.support,citation.statement,citation.region) not in by_fact:
                    raise ContractError("VERIFIER_CITATION")
                if citation.region.page.source!=pins[citation.snapshot].source:
                    raise ContractError("VERIFIER_SOURCE")
            if outcome.claim or outcome.relation:
                self.verify_claim(outcome,answer,manifest,request)
        with self.store.transaction() as db:
            grants=self.check_sources(db,ctx,refs,policy=answer.policy if flow_policy else None,flow_policy=flow_policy)
            if manifest:
                self.check_admitted_inputs(db,ctx,manifest)
            self.store.authorize_output(ctx,"verify")
            receipt="receipt-"+secrets.token_hex(24)
            binding=dict(artifact_sha256=digest(artifact),answer_sha256=fingerprint(answer.model_dump(mode="json")),
                references_sha256=fingerprint(reference_manifest(answer)),manifest=answer.manifest,
                profile=manifest.profile_sha256 if manifest else None,definitions=manifest.definitions_sha256 if manifest else None,
                calculations=[o.claim.calculation for o in answer.outcomes if o.claim and o.claim.calculation],
                policy=answer.policy,semantic_policy=ctx.semantic_policy.root,tenant=ctx.tenant_id.root,principal=ctx.principal_id.root,
                authorizer=ctx.authorizer_ref,tier=ctx.source_tier,mode=answer.mode,
                selection=selection_hash(answer.selection),refs=[r.model_dump(mode="json") for r in refs],
                request_intent=fingerprint(request.model_dump(mode="json")) if request else None,
                verified_at=datetime.now(timezone.utc).isoformat(),verifier=VERIFIER,authorization=grants)
            if self.store.policy_pin is not None:
                binding["public_development"]=self.store.policy_pin
            if self.store.as_reported is not None and manifest is not None:
                binding["reporting"]=manifest.reporting.model_dump(mode="json")
            if flow_policy is not None:
                binding["flow_policy"]=flow_policy
            ledger.check(final=True)
            db.execute("INSERT INTO agent_verified_receipts VALUES(?,?,?)",(receipt,canonical(binding),artifact))
            ledger.check(final=True)
        return receipt

    def deliver(self,ctx,receipt,selection):
        with self.store.transaction() as db:
            return self.deliver_transaction(db,ctx,receipt,selection)

    def deliver_transaction(self,db,ctx,receipt,selection,*,strict=False,expected_request=None):
        self.store.authorize_output(ctx,"deliver")
        row=db.execute("SELECT binding,artifact FROM agent_verified_receipts WHERE id=?",(receipt,)).fetchone()
        if not row:
            raise ContractError("RECEIPT_UNAVAILABLE")
        binding=json.loads(row["binding"])
        approval=self.store.as_reported
        flow=isinstance(approval,ReportedFlowApproval)
        flow_policy=binding.get("flow_policy")
        legacy_flow=flow and binding["policy"]==AS_REPORTED and flow_policy is None
        if approval is not None and ((not legacy_flow and binding["policy"]!=approval.output_policy)
                or flow and not legacy_flow and flow_policy!=approval.flow_policy_evidence()
                or binding.get("reporting")!=(approval.cells[0].reporting.model_dump(mode="json") if binding["manifest"] else None)):
            raise ContractError("RECEIPT_INVALID")
        expected=(ctx.tenant_id.root,ctx.principal_id.root,ctx.source_tier,ctx.semantic_policy.root,
                  ctx.authorizer_ref,selection_hash(selection),VERIFIER)
        actual=tuple(binding[k] for k in ("tenant","principal","tier","semantic_policy","authorizer","selection","verifier"))
        if (actual!=expected or binding.get("public_development")!=self.store.policy_pin
                or digest(row["artifact"])!=binding["artifact_sha256"] or
                strict and binding["mode"]!="Strict" or
                expected_request is not None and binding.get("request_intent")!=fingerprint(expected_request.model_dump(mode="json"))):
            raise ContractError("RECEIPT_INVALID")
        ref_type=PublicDevSnapshotRef if self.store.checkpoint_fixture is not None or self.store.as_reported is not None else SnapshotRef
        self.check_sources(db,ctx,tuple(ref_type.model_validate_json(json.dumps(r)) for r in binding["refs"]),
                           policy=binding["policy"] if flow else None,flow_policy=flow_policy)
        self.store.authorize_output(ctx,"deliver")
        return Delivery(receipt,row["artifact"])
