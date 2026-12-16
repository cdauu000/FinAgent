"""Closed local draft, independent byte verification, and authoritative receipt."""
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import json
import secrets
from typing import NamedTuple

from .agent_tools import calculation_request,check_answer_plan,financial_change_objectives,narrative_topics,period_for,requirements
from .context_recovery import CauseObjective,ContextSpan,ScopedContextRecovery,legacy_calendar_year
from .contracts.agent import AnswerDraft, AnswerSet, DraftNode
from .contracts.analytics import AsReportedSnapshotManifest, Requirement
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import LocaleProfile
from .contracts.publication import PublicDevSnapshotRef, SnapshotRef
from .local_store import digest
from .financial_analysis import cash_flow_reconciliation,compare_b02,exact,income_statement_bridge,profit_cash_bridge,trend
from .financial_kernel import REGISTRY,calculate,fact_for
from .manifest import manifest_hash
from .native_numbers import normalize
from .public_development import AS_REPORTED, ReportedFlowApproval
from .statements import fingerprint
from .table_structure import folded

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


def claim_presentation(claim):
    if claim.unit!="ratio" or claim.variant not in ("relative_growth","percentage_point_change"):
        return {}
    with localcontext() as ctx:
        ctx.prec=len(claim.value)+2
        value=format(Decimal(claim.value).scaleb(2),"f")
    return {"display":{"value":value,"unit":"percent" if claim.variant=="relative_growth" else "percentage_point"}}


def reference_manifest(answer):
    refs={}
    for index,outcome in enumerate(answer.outcomes):
        prefix=f"outcome-{index}"
        refs[prefix]=("phrase_ref",dict(target=outcome.target,verdict=outcome.verdict,reason=outcome.reason,
            missing=[m.model_dump(mode="json") for m in outcome.missing],details=list(outcome.details)))
        if outcome.claim:
            refs[prefix+"-claim"]=("claim_ref",outcome.claim.model_dump(mode="json",exclude={"citations"}) | claim_presentation(outcome.claim))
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
            data["claim"]=claim | claim_presentation(outcome.claim)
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
    def __init__(self,store,*,initialize=True):
        self.store=store
        if initialize:
            with store.transaction() as db:
                db.execute(DDL)

    @staticmethod
    def verify_context_quotation(ctx,ledger,recovery,region,text):
        """Only emit the exact source observation independently reopened by the reader."""
        if not 0<len(text)<=4096 or region.page.source!=recovery.source:
            raise ContractError("VERIFIER_NOTE_EVIDENCE")
        current=recovery.read_spans(ctx,ledger,"quotation",recovery.verify_lookup,"retrieve_context",verify=True)
        if sum(span.text==text and span.region==region for span in current)!=1:
            raise ContractError("VERIFIER_NOTE_EVIDENCE")
        recovery.authorize(ctx,"read")
        recovery.authorize(ctx,"review")
        ledger.check(final=True)
        return dict(status="VERIFIED_SOURCE_OBSERVATION_QUOTE",quote=text,region=region.model_dump(mode="json"),
                    text_sha256=digest(text.encode()))

    def check_sources(self,db,ctx,refs,*,policy=None,flow_policy=None):
        retained=getattr(self.store,"verify_selected_source",None)
        if retained is not None:
            if policy is not None or flow_policy is not None:
                raise ContractError("VERIFIER_REPORTED_POLICY")
            return [retained(ctx,ref) for ref in refs]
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
    def verify_document_cause(ctx,ledger,recovery,objective,claim,*,verified_year=None,verified_period=None):
        state,observed=recovery.cause_round(ctx,ledger,objective,recovery.verify_lookup,"retrieve_context",verify=True,
                                            verified_year=verified_year,verified_period=verified_period)
        if state!="FOUND" or observed!=claim:
            raise ContractError("VERIFIER_CONTEXT_EVIDENCE")
        ledger.trace.append(dict(event="NARRATIVE_SOURCE_REVERIFIED",region=observed["region"]["region_id"],
                                 period_bound="fiscal_year" in observed))
        return dict(status="VERIFIED_SOURCE_STATED_CAUSE",claim=observed,
                    answer=observed.get("attributed_sentence",observed["quote"]))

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
        elif observed["field"]=="closing_cash_formula":
            target,terms,equality=value
            expression=" ".join((terms[0],*(f"{term[0]} {term[1:]}" for term in terms[1:])))
            answer=f"{target} = {expression}" if equality else f"Biểu thức in cạnh mã {target} gồm {expression}."
            return dict(status="VERIFIED_PRINTED_FORMULA",claim=observed,answer=answer,
                        evidence_type="DIRECT_ANSWER_EVIDENCE")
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
            if (note["kind"]!="NARRATIVE_OBSERVATION" or note.get("section") or not 0<len(note["text"])<=4096
                    or any(char.isnumeric() for char in note["text"])
                    or note["region"]["page"]["source"]!=ref.source.model_dump(mode="json")):
                raise ContractError("VERIFIER_NOTE_EVIDENCE")
            self.store.authorize_output(ctx,"deliver")
            self.store.authorize(ctx,ref.source,"read")
            return dict(status="VERIFIED_QUOTE",quote=note["text"],entity=entity,scope=scope,period=None,
                        citation=dict(snapshot=ref.sha256,revision=ref.revision,region=note["region"],
                                      text_sha256=digest(note["text"].encode())))

    def verify_bound_document_cause(self,ctx,ledger,ref,period,subject,objective,claim):
        self.store.authorize_output(ctx,"verify")
        with self.store.transaction() as db:
            self.check_sources(db,ctx,(ref,))
            body,_,notes=self.store.projection(db,ctx,ref,"review")
            if (ctx.tenant_id.root!="synthetic" or ref.source.model_dump(mode="json")!=claim["source"]
                    or claim["fiscal_year"]!=str(period.fiscal_year)
                    or not any((fact["entity"],fact["context"]["scope"],fact["context"]["period"])==
                               (claim["entity"],claim["scope"],period.model_dump(mode="json")) for fact in body["facts"])):
                raise ContractError("VERIFIER_NOTE_CONTEXT")
            state,observed=self.reopen_document_cause(ctx,ledger,ref,claim["entity"],claim["scope"],notes,
                objective,period)
            if state!="FOUND" or observed!=claim:
                raise ContractError("VERIFIER_NOTE_CONTEXT")
            self.store.authorize_output(ctx,"deliver")
            self.store.authorize(ctx,ref.source,"read")
            return self.narrative_binding(ref,period,subject,observed)

    def reopen_document_cause(self,ctx,ledger,ref,entity,scope,notes,objective,period):
        spans=tuple(ContextSpan.from_note(row) for row in notes)
        reader=lambda *_:spans
        port=ScopedContextRecovery(ref.source,entity,scope,self.store.native.blobs.authorizer,reader)
        state,claim=port.cause_round(ctx,ledger,objective,reader,"retrieve_context",verify=True,
                                   verified_year=legacy_calendar_year(period),verified_period=period)
        ledger.trace.append(dict(event="CANONICAL_NARRATIVE_RECHECK",snapshot=ref.sha256,state=state,
                                 period_bound=bool(claim and claim.get("fiscal_year"))))
        return state,claim

    @staticmethod
    def narrative_binding(ref,period,subject,claim):
        evidence={"period_evidence":claim["period_evidence"]} if claim.get("period_evidence") else {}
        return dict(subject=subject,period=period.model_dump(mode="json"),snapshot=ref.sha256,revision=ref.revision,
                    source_sha256=ref.source.sha256,text_sha256=claim["text_sha256"],**evidence)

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
        if relation and relation.variant in ("b02_period_comparison","synthetic_period_comparison"):
            if (claim is None or self.store.as_reported is not None or answer.selection is None
                    or relation.periods!=(period_for(target,answer.selection.periods)
                        if relation.variant=="synthetic_period_comparison" else answer.selection.periods)
                    or len(relation.periods)!=2):
                raise ContractError("VERIFIER_SEMANTIC_PROOF")
            result=compare_b02(manifest,self.store.profile,target,relation.periods,
                               joint_reported=getattr(self.store,"joint_reported",None))
            expected_definition={"b02_period_comparison":"b02-comparison-1","synthetic_period_comparison":"synthetic-comparison-1"}
            if result["status"]!="AVAILABLE" or result["definition"]!=expected_definition[relation.variant]:
                raise ContractError("VERIFIER_CALCULATION")
            proof,variant,basis = result["sha256"],result["variant"],result["inputs"][0]["basis"]
            warnings=(("AS_REPORTED_PRECISION_UNKNOWN",) if result.get("as_reported") else ()) + (
                ("SOURCE_INEXACT",) if result["inexact"] else ())
            if ((claim.id,claim.label,claim.value,claim.unit,claim.basis,claim.period,claim.variant,claim.calculation)
                    != ("claim-"+fingerprint([proof,variant]),target,result["value"],result["unit"],basis,relation.periods[-1],variant,proof)
                    or claim.sign!=sign(claim.value) or relation.id!="relation-"+proof or relation.proof!=proof
                    or relation.predicate!=result["direction"] or relation.basis!=basis or claim.citations!=relation.citations
                    or source_keys(result["inputs"])!=citation_keys(claim.citations) or outcome.warnings!=warnings
                    or outcome.details!=result.get("measures",())):
                raise ContractError("VERIFIER_CALCULATION")
            return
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
        joint=getattr(self.store,"joint_reported",None)
        if joint and (answer.policy!="vas-b02-joint-reported-v1" or manifest is None
                or not joint.accepts(manifest,self.store.profile,answer.selection.periods if answer.selection else ())):
            raise ContractError("VERIFIER_REPORTED_POLICY")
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

    def issue_financial_answer(self,ctx,request,steps,ledger,*,calculation=None,reasoning=False,explanations=None):
        """Bind original intent and source-supported reasoning to ordinary receipt storage."""
        if ctx.tenant_id.root!="synthetic" or request.purpose!="interactive" or request.claim_to_check is not None:
            raise ContractError("QUESTION_DELIVERY_SCOPE")
        wanted,unresolved,blocked,accepted=check_answer_plan(request,steps,reasoning=reasoning)
        if bool(calculation)!=bool(accepted):
            raise ContractError("QUESTION_INTERMEDIATE_RECEIPT")
        explanations=explanations or {}
        if not set(explanations)<={target for _,target in accepted} or explanations and not reasoning:
            raise ContractError("QUESTION_EXPLANATION_SCOPE")
        self.store.authorize_output(ctx,"verify")
        ledger.check(final=True)
        with self.store.transaction() as db:
            binding=dict(profile=None,definitions=None,policy="agent-synthetic-1",manifest=None,refs=[],mode=request.mode)
            numerical={"outcomes":[]}
            if calculation:
                internal=calculation_request(request,accepted.values())
                trusted=self.deliver_transaction(db,ctx,calculation,request.selection,expected_request=internal)
                numerical=json.loads(trusted.artifact)
                row=db.execute("SELECT binding FROM agent_verified_receipts WHERE id=?",(calculation,)).fetchone()
                binding=json.loads(row["binding"])
                if binding.get("delivery_kind") or any(
                        outcome["target"] not in {target for _,target in accepted} and outcome["verdict"]!="ABSTAIN"
                        for outcome in numerical["outcomes"]):
                    raise ContractError("QUESTION_CALCULATION_SCOPE")
            by_target={row["target"]:row for row in numerical["outcomes"] if row["target"] in {name for _,name in accepted}}
            objectives={target:(topic,direction) for _,target,topic,direction in
                        financial_change_objectives(request.question)} if reasoning else {}
            branches=[]
            for tool,target in wanted:
                outcome=by_target.get(target)
                branch=dict(target=target,tool=accepted.get((tool,target),(tool,target))[0],
                    required=[r.model_dump(mode="json") for r in requirements(tool,target,request.selection)],explanation=None)
                if not outcome or not (outcome.get("claim") or outcome.get("relation")):
                    branch.update(status="INSUFFICIENT_EVIDENCE",observation=None,
                                  reason=outcome["reason"] if outcome else "OBJECTIVE_NOT_EXECUTED",
                                  missing=outcome.get("missing",[]) if outcome else branch["required"])
                elif reasoning:
                    branch.update(self.reasoning_branch(db,ctx,ledger,request,outcome,objectives[target],
                                                        binding["refs"],explanations.get(target)))
                else:
                    branch.update(status="VERIFIED_OBSERVATION",observation=outcome.get("relation"))
                branches.append(branch)
            reconciliation=self.reasoning_reconciliation(db,ctx,request,by_target,binding["refs"]) if reasoning else None
            bridge=self.reasoning_bridge(db,ctx,request,by_target,binding["refs"]) if reasoning else None
            answered=sum(row["status"]!="INSUFFICIENT_EVIDENCE" for row in branches)
            partial=bool(unresolved or any(row["status"] in ("PARTIAL_EVIDENCE","INSUFFICIENT_EVIDENCE") for row in branches)
                         or reconciliation and reconciliation["status"]!="RECONCILED"
                         or bridge and bridge["status"]!="RECONCILED")
            verdict=("CLARIFICATION" if blocked else "ABSTAIN" if not answered else "VERIFIED_PARTIAL_ANSWER" if partial
                     else "VERIFIED_FULL_ANSWER")
            body=dict(encoding="financial-question-answer-1",status=verdict,question=request.question,
                selection=request.selection.model_dump(mode="json") if request.selection else None,branches=branches,
                outcomes=[by_target[name] for _,name in wanted if name in by_target],unresolved_clauses=unresolved,
                limitation=blocked or ("UNRESOLVED_OBJECTIVES" if partial else None),calculation_receipt=calculation,
                calculation_trace=numerical.get("trace"),executed_actions=tuple(accepted.values()),
                reconciliation=reconciliation,reasoning_trace=fingerprint(ledger.trace))
            if bridge is not None:
                body["financial_bridge"]=bridge
            artifact=canonical(body)
            if len(artifact)>262144:
                raise ContractError("ARTIFACT_MISMATCH")
            receipt="receipt-"+secrets.token_hex(24)
            binding.update(delivery_kind="financial-question-answer-1",artifact_sha256=digest(artifact),
                answer_sha256=fingerprint(body),objective_sha256=fingerprint(wanted),request_intent=fingerprint(request.model_dump(mode="json")),
                semantic_policy=ctx.semantic_policy.root,tenant=ctx.tenant_id.root,principal=ctx.principal_id.root,
                authorizer=ctx.authorizer_ref,tier=ctx.source_tier,selection=selection_hash(request.selection),
                verifier=VERIFIER,verified_at=datetime.now(timezone.utc).isoformat())
            ledger.check(final=True)
            db.execute("INSERT INTO agent_verified_receipts VALUES(?,?,?)",(receipt,canonical(binding),artifact))
        return self.deliver(ctx,receipt,request.selection,expected_request=request)

    def reasoning_bridge(self,db,ctx,request,results,refs):
        question=" "+folded(request.question)+" "
        if " CAU NOI " not in question and " BRIDGE " not in question:
            return None
        cash_bridge="Operating" in results
        required=(("Operating","Pretax") if "Pretax" in results else ("Operating",)) if cash_bridge else ("Revenue","NetProfit")
        if not all(results.get(name,{}).get("relation") for name in required):
            return dict(status="PARTIAL_EVIDENCE",reason="MISSING_PROFIT_CFO_BRIDGE" if cash_bridge
                        else "BRIDGE_REQUIRED_MOVEMENT_MISSING")
        movements=tuple(results[name] for name in required)
        pins={cite["snapshot"] for row in movements for cite in row["citations"]}
        exact=[SnapshotRef.model_validate_json(json.dumps(ref)) for ref in refs if ref["sha256"] in pins]
        periods=movements[0]["relation"]["periods"]
        if (len(pins)!=1 or len(exact)!=1 or len(periods)!=2
                or any(periods!=row["relation"]["periods"] for row in movements)):
            return dict(status="PARTIAL_EVIDENCE",reason="BRIDGE_CONTEXT_MISMATCH")
        ref,=exact
        body,regions,_=self.store.projection(db,ctx,ref)
        calculate_bridge=profit_cash_bridge if cash_bridge else income_statement_bridge
        bridge=calculate_bridge(body["facts"],periods,request.selection.entity,request.selection.scope)
        if bridge["status"]=="RECONCILED":
            facts={f["candidate_id"]:f for f in body["facts"]}
            if cash_bridge and {"NetProfit","OperatingProfit"}.intersection(results) and "Pretax" not in results:
                return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_ANCHOR_MISMATCH",
                            start_concept=bridge["start_concept"])
            if cash_bridge and "Pretax" in results:
                pretax_ids={cite["fact"] for cite in results["Pretax"]["citations"]}
                starts=[facts[period[bridge["start_concept"]]] for period in bridge["fact_ids"]]
                for start in starts:
                    binding=start["context"]
                    matches=[facts[key] for key in pretax_ids if facts[key]["context"]["period"]==binding["period"]
                             and Fraction(facts[key]["value"])==Fraction(start["value"])
                             and all(facts[key]["context"][field]==binding[field]
                                     for field in ("currency","unit_multiplier","basis"))
                             and facts[key]["context"]["precision"]["kind"]==binding["precision"]["kind"]]
                    if len(matches)!=1:
                        return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_ANCHOR_MISMATCH",
                                    start_concept=bridge["start_concept"])
            bridge["citations"]=[{concept:dict(fact=fact_id,region=regions[fact_id],support=facts[fact_id]["support_sha256"])
                                  for concept,fact_id in period.items()} for period in bridge.pop("fact_ids")]
            bridge["snapshot"]=ref.sha256
        return bridge

    def reasoning_reconciliation(self,db,ctx,request,results,refs):
        operating=results.get("Operating",{}).get("relation")
        profit=next((results[key]["relation"] for key in ("NetProfit","OperatingProfit","Pretax")
                     if results.get(key,{}).get("relation")),None)
        if not operating or not profit or {operating["predicate"],profit["predicate"]}!={"INCREASED","DECREASED"}:
            return None
        checked=[row for row in results.values() if row.get("relation") in (operating,profit)]
        pins={citation["snapshot"] for row in checked for citation in row["citations"]}
        exact=[SnapshotRef.model_validate_json(json.dumps(ref)) for ref in refs if ref["sha256"] in pins]
        if len(exact)!=1 or len(pins)!=1 or operating["periods"]!=profit["periods"]:
            return dict(status="INSUFFICIENT_EVIDENCE",reason="RECONCILIATION_SOURCE_OR_PERIOD_MISMATCH")
        ref,=exact
        body,regions,_=self.store.projection(db,ctx,ref)
        records=cash_flow_reconciliation(body["facts"],operating["periods"],request.selection.entity,request.selection.scope)
        facts={f["candidate_id"]:f for f in body["facts"]}
        for record in records:
            record["citations"]=[dict(concept=concept,fact=fact_id,region=regions[fact_id],
                                      support=facts[fact_id]["support_sha256"]) for concept,fact_id in record.pop("fact_ids",{}).items()]
        return dict(status="RECONCILED" if all(row["status"]=="RECONCILED" for row in records) else "PARTIAL_EVIDENCE",
                    kind="ADMITTED_SOURCE_ROWS_RECONCILED",checks_scope="WITHIN_EACH_PERIOD",
                    trigger=[profit["proof"],operating["proof"]],
                    rules=["B008.net","B008.close","C001"],proof_source=ref.model_dump(mode="json"),periods=records)

    def reasoning_branch(self,db,ctx,ledger,request,outcome,objective,refs,proposed):
        target=outcome["target"]
        topic,direction=objective
        relation=outcome.get("relation")
        if not relation:
            raise ContractError("QUESTION_CALCULATION_SCOPE")
        actual=relation["predicate"]
        expected={"TANG":"INCREASED","GIAM":"DECREASED"}.get(direction)
        data=dict(observation=relation,explanation=None,status=(
            "VERIFIED_MATHEMATICAL_CONTRIBUTION" if topic is None and target!="gross_margin" else "VERIFIED_OBSERVATION"))
        if expected and expected!=actual:
            if proposed is not None:
                raise ContractError("QUESTION_EXPLANATION_SCOPE")
            return data | {"status":"PREMISE_CONTRADICTED","expected_direction":expected}
        asked=any(word in folded(request.question) for word in ("VI SAO","TAI SAO","GIAI THICH","THUYET MINH"))
        if not asked or not topic or actual not in ("INCREASED","DECREASED"):
            if proposed is not None:
                raise ContractError("QUESTION_EXPLANATION_SCOPE")
            return data
        data.update(status="PARTIAL_EVIDENCE",explanation=dict(status="ABSTAIN",reason="NOTE_CAUSE_INSUFFICIENT"))
        pins={row["snapshot"] for row in outcome["citations"]}
        exact=[SnapshotRef.model_validate_json(json.dumps(ref)) for ref in refs if ref["sha256"] in pins]
        if len(exact)!=1 or len(pins)!=1:
            return data
        ref,=exact
        current=period_for(target,request.selection.periods)[-1]
        year=str(current.fiscal_year)
        body,_,notes=self.store.projection(db,ctx,ref,"review")
        if (current.kind!="flow"
                or not any(f["entity"]==request.selection.entity and f["context"]["scope"]==request.selection.scope
                           and f["context"]["period"]==current.model_dump(mode="json") for f in body["facts"])):
            return data
        cause=CauseObjective(topic,{"INCREASED":"TANG","DECREASED":"GIAM"}[actual],False,(year,),narrative_topics(topic))
        if any(ledger.usage[key]>=ledger.profile[key] for key in ("physical","total")):
            return data | {"explanation":dict(status="ABSTAIN",reason="AGENT_BUDGET_EXHAUSTED")}
        state,claim=self.reopen_document_cause(ctx,ledger,ref,request.selection.entity,request.selection.scope,notes,cause,current)
        if state in ("CONFLICTING","AMBIGUOUS"):
            return data | {"explanation":dict(status="ABSTAIN",reason="NOTE_CAUSE_"+state)}
        if not claim or proposed is None:
            return data
        if proposed.get("claim")!=claim or not claim.get("fiscal_year"):
            raise ContractError("VERIFIER_NOTE_CONTEXT")
        return data | dict(status="VERIFIED_SOURCE_STATED_EXPLANATION",
            explanation=dict(status="VERIFIED_SOURCE_STATED_CAUSE",claim=claim,answer=claim.get("attributed_sentence",claim["quote"]),
                financial_binding=self.narrative_binding(ref,current,target,claim)))

    def deliver(self,ctx,receipt,selection,*,expected_request=None):
        with self.store.transaction() as db:
            return self.deliver_transaction(db,ctx,receipt,selection,expected_request=expected_request)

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
        ref_type=PublicDevSnapshotRef if (self.store.checkpoint_fixture is not None or self.store.as_reported is not None
            or getattr(self.store,"joint_reported",None)) else SnapshotRef
        self.check_sources(db,ctx,tuple(ref_type.model_validate_json(json.dumps(r)) for r in binding["refs"]),
                           policy=binding["policy"] if flow else None,flow_policy=flow_policy)
        self.store.authorize_output(ctx,"deliver")
        return Delivery(receipt,row["artifact"])
