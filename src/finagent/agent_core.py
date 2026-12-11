"""Offline M5 run loop. All user-facing financial bytes use verified delivery."""
from fractions import Fraction
import json
import time

from .agent_output import OutputVerifier, compose, reference_manifest, render, sign, validate
from .agent_recovery import RecoveryResult, ScopedDualOcrRecovery, ScopedNativeRecovery
from .agent_tools import (MULTIPART_ACTIONS, TOOLS, ToolRegistry, clause_objectives, complete_grounded_clauses,
                          explicit_multipart_actions, explicit_single_action, intent,
                          intent_clauses, local_intent_actions, period_for, requirements, uncovered_clauses)
from .context_recovery import QUERIES, ScopedContextRecovery, cause_objective
from .contracts.agent import AgentRequest, AnswerSet, Citation, ClaimOutcome, NumericClaim, PlanStep, SemanticClaim
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import LocaleProfile
from .evidence_retrieval import tokens
from .financial_analysis import exact
from .financial_kernel import REGISTRY, fact_for
from .native_numbers import normalize
from .public_development import ReportedFlowApproval, require_profile
from .statements import POLICY, fingerprint
from .table_structure import folded

POLICY_VERSION="agent-synthetic-1"
DEFAULT_BUDGET=dict(version="synthetic-1.0.0",logical=8,per_tool=2,physical=12,pins=2,total=18,retries=2,ocr=0,polls=2,
                    compose=3,recompose=1,wall_ms=15000,reserve_ms=1500)
DUAL_OCR_BUDGET=DEFAULT_BUDGET|dict(version="dual-b02-1.1.0",ocr=1,wall_ms=40000,reserve_ms=3000,retries=0)
REPORTED_OCR_BUDGET=DUAL_OCR_BUDGET|dict(version="reported-ocr-1.0.0",wall_ms=60000)
AS_REPORTED_RECOVERY_BLOCKS=frozenset({"AS_REPORTED_DEPENDENCY_INCOMPLETE","AS_REPORTED_B003_UNBALANCED",
    "AS_REPORTED_CHECKPOINT_SCOPE","AS_REPORTED_INDEPENDENCE_MISSING","AS_REPORTED_LITERAL_CONFLICT",
    "OCR_CHECKPOINT_HASH_MISMATCH","OCR_SHARED_DEADLINE_INSUFFICIENT","OCR_WORKER_TIMED_OUT",
    "OCR_LAYOUT_SCOPE","OCR_PERMIT_NOT_CURRENT","OCR_WORKER_FAILURE","OCR_ENGINE_FAILURE"})


class RunBudget:
    def __init__(self,ctx,cancel,profile=None,*,recovery=False,dual=False,reported_ocr=False):
        allowed=REPORTED_OCR_BUDGET if reported_ocr else DUAL_OCR_BUDGET if dual else DEFAULT_BUDGET|({"version":"m6-synthetic-ocr-1.0.0","ocr":1} if recovery else {})
        self.profile=allowed|dict(profile or {})
        if (set(self.profile)!=set(allowed) or self.profile["version"]!=allowed["version"]
                or any(type(self.profile[k]) is not int or not 0<=self.profile[k]<=bound
                       for k,bound in allowed.items() if type(bound) is int)
                or self.profile["reserve_ms"]>=self.profile["wall_ms"]):
            raise ContractError("INVALID_AGENT_BUDGET")
        start=self.now()
        if ctx.deadline.clock_id!="host-monotonic":
            raise ContractError("INVALID_AGENT_CLOCK")
        self.deadline=min(ctx.deadline.monotonic_ms,start+self.profile["wall_ms"])
        self.cancel=cancel
        self.terminal=False
        self.usage=dict(logical=0,physical=0,pins=0,total=0,retries=0,ocr=0,polls=0,compose=0,recompose=0)
        self.per_tool={}
        self.seen=set()
        self.trace=[]

    @staticmethod
    def now():
        return int(time.monotonic()*1000)

    def check(self,*,final=False):
        if self.terminal or self.cancel():
            raise ContractError("RUN_CANCELLED_OR_TERMINAL")
        if self.now()>=self.deadline-(0 if final else self.profile["reserve_ms"]):
            raise ContractError("AGENT_DEADLINE")

    def is_set(self):
        """Cancellation interface consumed by the synchronous OCR coordinator."""
        return self.terminal or self.cancel()

    def debit(self,key):
        if self.usage[key]>=self.profile[key]:
            raise ContractError("AGENT_BUDGET_EXHAUSTED")
        self.usage[key]+=1

    def call(self,step,manifest,perform):
        self.check()
        token=fingerprint([step.tool,step.targets,manifest.sha256 if manifest else None])
        if token in self.seen:
            raise ContractError("REPEATED_TOOL_FINGERPRINT")
        if self.per_tool.get(step.tool,0)>=self.profile["per_tool"]:
            raise ContractError("TOOL_BUDGET_EXHAUSTED")
        self.seen.add(token)
        self.debit("logical")
        if step.tool=="get_document_status":
            self.debit("polls")
        self.per_tool[step.tool]=self.per_tool.get(step.tool,0)+1
        retry=False
        while True:
            self.check()
            self.debit("physical")
            self.debit("total")
            began=self.now()
            result=perform()
            self.trace.append(dict(tool=step.tool,targets=step.targets,fingerprint=token,status=result.status,
                                   retry=retry,wall_ms=self.now()-began))
            self.check()
            if result.status!="TRANSIENT":
                return result
            self.debit("retries")
            retry=True

    def pin(self,prepare):
        self.check()
        self.debit("pins")
        self.debit("total")
        began=self.now()
        pinned=prepare()
        if self.profile["version"]==DUAL_OCR_BUDGET["version"]:
            self.trace.append(dict(event="OCR_PIN",snapshot=pinned.sha256,wall_ms=self.now()-began))
        self.check()
        return pinned

    def recover(self,ctx,port,manifest,registry=None):
        self.check()
        native=isinstance(port,ScopedNativeRecovery)
        dual=isinstance(port,ScopedDualOcrRecovery)
        tool="native-recover" if native else "ocr-recover"
        if self.per_tool.get(tool,0)>=self.profile["per_tool"]:
            raise ContractError("TOOL_BUDGET_EXHAUSTED")
        scope=port.parent.result_sha256 if native else port.requirement.region.model_dump(mode="json")
        token=fingerprint([tool,manifest.sha256,port.parent.job_id,scope])
        if token in self.seen:
            raise ContractError("REPEATED_TOOL_FINGERPRINT")
        self.seen.add(token)
        charges=("logical","total","ocr") if dual else ("logical","physical","total") if native else ("logical","physical","total","ocr")
        for key in charges:
            self.debit(key)
        self.per_tool[tool]=self.per_tool.get(tool,0)+1
        plan=dict(event="RECOVERY_PLAN",tool_name=tool,fingerprint=token,snapshot=manifest.sha256)
        if native:
            if port.acquire is not None:
                self.debit("ocr")
            event="OCR_CHECKPOINT_RECOVERY" if port.checkpoint_jobs or port.acquire is not None else "NATIVE_RECOVERY"
            self.trace.append(dict(plan,missing=[r.model_dump(mode="json") for r,_ in manifest.unresolved]))
            try:
                release=registry.recover_native(ctx,port,manifest,self)
            except ContractError as error:
                expected={"AUTHORIZATION_DENIED","STALE_FINANCIAL_REVISION","STALE_PROJECTION_EVENT",
                          "STALE_NATIVE_PARENT","SOURCE_TOMBSTONED"}
                if port.checkpoint_jobs:
                    expected.update(("OCR_RECOVERY_EVIDENCE_INCOMPLETE","OCR_RECOVERY_DEPENDENCY_INCOMPLETE",
                                     "OCR_INFERENCE_AUTHORIZATION_DENIED","OCR_PERMIT_NOT_CURRENT"))
                if port.store.as_reported is not None:
                    expected.update(AS_REPORTED_RECOVERY_BLOCKS)
                if error.code not in expected:
                    raise
                self.trace.append(dict(event=event,reason=error.code))
                return None
            self.trace.append(dict(event=event,reason="F6_PUBLICATION" if release else "NO_MATCHING_CANDIDATES",
                                   pin=release.snapshot.sha256 if release else None,usage=self.usage.copy()))
            return release
        self.trace.append(dict(plan,items=[item.item_id.root for item in port.items] if not dual else [],
                               targets=[r.model_dump(mode="json") for r,_ in manifest.unresolved]))
        if dual:
            release=None
            try:
                result,release=port.execute(ctx,self,manifest,registry.index)
            except ContractError as error:
                if (not error.code.startswith(("OCR_","PARENT_")) and error.code not in
                        {"NO_PROGRESS","OS_RECLAIM_NOT_CONFIRMED","RESOURCE_BUSY","AUTHORIZATION_DENIED","STALE_NATIVE_PARENT"}):
                    raise
                result=RecoveryResult("UNRESOLVED",error.code)
            self.trace.append(dict(event="OCR_RECOVERY",status=result.status,reason=result.reason,
                                   observations=result.observations,fingerprint=token))
            return release
        try:
            result=port.execute(ctx,self)
        except ContractError as error:
            if error.code!="OCR_RECOVERY_AUTHORIZATION_DENIED":
                raise
            self.trace.append(dict(event="OCR_RECOVERY",fingerprint=token,status="UNRESOLVED",reason=error.code))
        else:
            self.trace.append(dict(event="OCR_RECOVERY",fingerprint=token,status=result.status,reason=result.reason,
                                   checkpoint=result.checkpoint,observations=result.observations,profile=self.profile["version"]))


def citation(ref):
    return Citation.model_validate_json(json.dumps(dict(ref,id="cite-"+fingerprint(ref))))


def from_fact(fact):
    return dict(snapshot=fact.snapshot.sha256,statement=fact.statement,fact=fact.fact_id,support=fact.support,
                region=fact.region.model_dump(mode="json"))


def from_calculation(row):
    return [dict(snapshot=i["pin"],statement=i["statement"],fact=i["fact"],support=i["support"],region=i["region"])
            for i in row["inputs"]]


def comparison(claim,request,profile,calculation):
    check=request.claim_to_check
    if not check or check.target!=claim.label:
        return "AMBIGUOUS"
    if (claim.unit=="VND")!=(check.unit=="VND"):
        return "AMBIGUOUS"
    literal=check.literal.strip()
    if check.unit=="percent" and not literal.endswith("%"):
        literal+="%"
    if check.unit=="ratio" and literal.endswith("%"):
        return "AMBIGUOUS"
    token=normalize(literal,role="amount" if check.unit=="VND" else "ratio",locale=LocaleProfile(locale=check.locale),profile=profile)
    if token.status!="NUMERIC":
        return "AMBIGUOUS"
    trusted=exact(calculation) if calculation else Fraction(claim.value)
    return "MATCH" if Fraction(token.number.value.value)==trusted else "MISMATCH"


def gate(task,tool,row,manifest,selection,request,profile,required):
    command,target=task
    empty=lambda reason: ClaimOutcome(target=target,verdict="ABSTAIN",reason=reason,
        missing=tuple(r for r in required if manifest and not any(f.concept==r.concept and f.period==r.period for f in manifest.facts)))
    if row is None:
        return empty("TOOL_UNAVAILABLE")
    if tool=="assess_health":
        return empty("POLICY_UNAPPROVED")
    if tool=="compute_piotroski":
        return empty("FULL_SCORE_UNAVAILABLE").model_copy(update={"details":tuple(
            c["item"]+"-"+c["status"] for c in row["components"])})
    if tool in ("compute_trend","compare_periods"):
        if row["status"]!="AVAILABLE" or len(row["changes"])!=1:
            details=(row["reason"],) if "reason" in row else ()
            reason=row.get("reason","COMPARISON_UNAVAILABLE") if target=="Revenue" else "COMPARISON_UNAVAILABLE"
            return empty(reason).model_copy(update={"details":details})
        change=row["changes"][0]
        predicate={"INCREASE":"INCREASED","DECREASE":"DECREASED","FLAT":"UNCHANGED"}[change["direction"]]
        refs=[citation(r) for c in row["calculations"] for r in from_calculation(c)]
        citations=tuple(dict.fromkeys(refs))
        periods=period_for(target,selection.periods)
        basis=row["calculations"][0]["inputs"][0]["basis"]
        claim=None
        if target=="Revenue" and change["relative"] is not None:
            value=change["relative"]["value"]["value"]
            claim=NumericClaim(id="claim-"+fingerprint([row["sha256"],"relative_growth"]),label=target,
                value=value,sign=sign(value),unit="ratio",entity=manifest.entity,scope=manifest.scope,
                period=periods[-1],basis=basis,variant="relative_growth",manifest=manifest.sha256,
                calculation=row["sha256"],citations=citations)
        return ClaimOutcome(target=target,verdict="ANSWER",reason="COMPARABLE_PERIODS",
            claim=claim,
            relation=SemanticClaim(id="relation-"+row["sha256"],predicate=predicate,subject=target,proof=row["sha256"],
                basis=basis,periods=periods,variant="default",citations=citations))
    if tool=="explain_ratio":
        return ClaimOutcome(target=target,verdict="ANSWER",reason="SYNTHETIC_DEFINITION",
                            details=tuple("numerator-"+t.replace("-","minus-").replace("@","-") for t in row["numerator"])+
                                    tuple("denominator-"+t.replace("@","-") for t in row["denominator"]))
    if tool in ("list_periods","list_documents","get_document_status","get_validation_report"):
        if tool=="list_periods":
            details=tuple("period-"+(r["period"].get("as_of") or r["period"]["start"]+"_"+r["period"]["end"])
                          for r in row["records"] if "period" in r)
        elif tool=="get_validation_report":
            details=tuple(r["rule"]+"-"+r["outcome"] for r in row["records"])
        else:
            details=tuple(r["document"]+"-"+r["status"] for r in row["records"])
        return ClaimOutcome(target=target,verdict="ANSWER",reason="AUTHORIZED_METADATA",
                            details=tuple(dict.fromkeys(details))[:48])
    is_ratio=tool=="compute_ratios"
    if tool=="search_evidence":
        fact,status=fact_for(manifest,required[0])
        if not fact or not any(h["id"]==fact.fact_id and h["snapshot"]==fact.snapshot.sha256 and
                              h["grade"] in ("A","B") and h["support"]==fact.support for h in row["hits"]):
            return empty("MISSING")
        row={"status":"AVAILABLE","fact":fact}
    if row["status"]!="AVAILABLE":
        return empty("UNAVAILABLE" if command=="verify" else row["status"])
    if is_ratio:
        if row["manifest"]!=manifest.sha256 or row["grade"] not in ("A","B"):
            return empty("BLOCKED")
        refs=from_calculation(row)
        period=period_for(target,selection.periods)[0]
        basis=row["inputs"][0]["basis"]
        value=row["value"]
    else:
        fact=row["fact"]
        if (fact.grade not in ("A","B") or fact.currency!="VND" or fact.role=="memo"
                or fact.precision.kind!="exact" and getattr(fact,"reporting",None) is None):
            return empty("BLOCKED")
        refs=[from_fact(fact)]
        period,basis,value=fact.period,fact.basis,fact.value.value
    claim=NumericClaim(id="claim-"+fingerprint([manifest.sha256,target,refs]),label=target,value=value,sign=sign(value),unit="ratio" if is_ratio else "VND",
        entity=manifest.entity,scope=manifest.scope,period=period,basis=basis,variant="default" if is_ratio else "reported",
        manifest=manifest.sha256,calculation=row["sha256"] if is_ratio else None,citations=tuple(citation(r) for r in refs))
    if command=="verify":
        verdict=comparison(claim,request,profile,row if is_ratio else None)
        if verdict=="AMBIGUOUS":
            return empty(verdict)
        return ClaimOutcome(target=target,verdict="ANSWER",reason=verdict,relation=SemanticClaim(
            id="relation-"+fingerprint([claim.id,verdict]),predicate=verdict,subject=target,
            basis=claim.basis,periods=(claim.period,),variant=claim.variant,
            proof=fingerprint([claim.id,verdict,"exact-synthetic"]),citations=claim.citations))
    if command=="negative":
        if sign(claim.value)!="negative":
            return empty("PREDICATE_UNPROVEN")
        proof=fingerprint([claim.id,"negative"])
        return ClaimOutcome(target=target,verdict="ANSWER",reason="EXACT_NEGATIVE",
            relation=SemanticClaim(id="relation-"+proof,predicate="NEGATIVE",subject=target,basis=claim.basis,
                periods=(claim.period,),variant=claim.variant,proof=proof,citations=claim.citations))
    warnings=["AS_REPORTED_PRECISION_UNKNOWN"] if getattr(manifest,"reporting",None) is not None else []
    if is_ratio:
        if row.get("warning"):
            warnings.append("RECEIVABLES_BASIS_130" if row["variant"]=="total_receivables" else row["warning"])
        if row.get("inexact"):
            warnings.append("SOURCE_INEXACT")
    return ClaimOutcome(target=target,verdict="CAVEATS" if warnings else "ANSWER",reason="VERIFIED",
                        claim=claim,warnings=tuple(warnings))


class LocalAgent:
    def __init__(self,store,index,catalog,*,composer=compose,renderer=render,recovery=None,gateway=None,local_planner=None):
        self.registry=ToolRegistry(store,index)
        self.verifier=OutputVerifier(store)
        self.catalog=tuple(catalog)
        self.composer=composer
        self.renderer=renderer
        self.recovery=recovery
        if recovery is not None and recovery.store is not store:
            raise ContractError("RECOVERY_SCOPE")
        self.gateway=gateway
        self.local_planner=local_planner

    @staticmethod
    def recover_context(ctx,recovery,fields,*,entity,scope,cancel=lambda:False,ledger=None):
        if (not isinstance(recovery,ScopedContextRecovery) or (entity,scope)!=(recovery.entity,recovery.scope)
                or not entity or scope not in ("separate","consolidated") or not 0<len(fields)<=4
                or len(set(fields))!=len(fields) or set(fields)-QUERIES.keys()):
            raise ContractError("CONTEXT_RECOVERY_SCOPE")
        own_ledger=ledger is None
        if own_ledger:
            ledger=RunBudget(ctx,cancel,recovery=recovery.ocr is not None)
        elif not isinstance(ledger,RunBudget) or ledger.deadline>ctx.deadline.monotonic_ms:
            raise ContractError("CONTEXT_RECOVERY_SCOPE")
        results={}
        try:
            for field in fields:
                state,claim=recovery.recover(ctx,ledger,field)
                if state!="FOUND":
                    results[field]=dict(status="ABSTAIN",reason="CONTEXT_"+state)
                    continue
                try:
                    results[field]=OutputVerifier.verify_document_metadata(ctx,ledger,recovery,claim)
                except ContractError as error:
                    if error.code!="VERIFIER_CONTEXT_EVIDENCE":
                        raise
                    results[field]=dict(status="ABSTAIN",reason=error.code)
            recovery.authorize(ctx,"read")
            recovery.authorize(ctx,"review")
            ledger.check(final=True)
            return results,tuple(ledger.trace)
        finally:
            if own_ledger:
                ledger.terminal=True

    @staticmethod
    def answer_document_metadata(ctx,recovery,question,*,entity,scope):
        text=folded(question) if type(question) is str and len(question)<=512 else ""
        if not text or len(intent_clauses(question))!=1 or any(char.isdecimal() for char in text):
            return dict(status="ABSTAIN",reason="METADATA_INTENT_UNSUPPORTED"),()
        if (objective:=cause_objective(text)) is not None:
            if not isinstance(recovery,ScopedContextRecovery) or (entity,scope)!=(recovery.entity,recovery.scope):
                raise ContractError("CONTEXT_RECOVERY_SCOPE")
            ledger=RunBudget(ctx,lambda:False)
            try:
                denial="NOTE_CAUSE_INSUFFICIENT"
                for tool,reader in (("retrieve_context",recovery.lookup),("expand_context",recovery.expand)):
                    if reader is None:
                        continue
                    state,claim=recovery.cause_round(ctx,ledger,objective,reader,tool)
                    if state=="MISSING":
                        continue
                    if state=="FOUND":
                        try:
                            result=OutputVerifier.verify_document_cause(ctx,ledger,recovery,objective,claim)
                            return result,tuple(ledger.trace)
                        except ContractError as error:
                            if error.code!="VERIFIER_CONTEXT_EVIDENCE":
                                raise
                            denial=error.code
                    else:
                        denial="NOTE_CAUSE_CONFLICTING"
                    break
                recovery.authorize(ctx,"read")
                recovery.authorize(ctx,"review")
                ledger.check(final=True)
                return dict(status="ABSTAIN",claim_type="INSUFFICIENT_EVIDENCE",reason=denial),tuple(ledger.trace)
            finally:
                ledger.terminal=True
        vocabulary={"period":("NIEN DO","KY KE TOAN NAM","NAM TAI CHINH","FISCAL YEAR"),
                    "currency":("DON VI TIEN TE","REPORTING CURRENCY"),
                    "basis":("CO SO LAP","ACCOUNTING STANDARD")}
        fields=tuple(field for field,terms in vocabulary.items() if any(term in text for term in terms))
        if (len(fields)!=1 or any(term in text for term in ("VI SAO","TAI SAO","WHY","CAUSE","NGUYEN NHAN","THAY DOI"))):
            return dict(status="ABSTAIN",reason="METADATA_INTENT_UNSUPPORTED"),()
        results,trace=LocalAgent.recover_context(ctx,recovery,fields,entity=entity,scope=scope)
        return results[fields[0]],trace

    def quote_note(self,ctx,ref,*,terms,entity,scope,period=None):
        self.registry.store.authorize_output(ctx,"execute")
        wanted=set(tokens(folded(terms))) if type(terms) is str and len(terms)<=512 else set()
        if period is not None or not wanted:
            return dict(status="ABSTAIN",reason="NOTE_CONTEXT_UNRESOLVED")
        passages=self.registry.index.search(ctx,(ref,),query=terms,limit=64,
            kind="NARRATIVE_OBSERVATION",filters={"entity":entity,"scope":scope})
        matching=[note for note in passages if wanted<=set(tokens(folded(note["text"])))]
        if len(passages)==64 or len(matching)!=1:
            return dict(status="ABSTAIN",reason="NOTE_EVIDENCE_UNRESOLVED")
        return self.verifier.verify_note_quote(ctx,ref,matching[0],entity=entity,scope=scope)

    def execute(self,ctx,request,*,initial=None,cancel=lambda:False,budget_profile=None):
        request=AgentRequest.model_validate(request)
        store=self.registry.store
        policy=require_profile(store.public_development,ctx)
        reported=store.as_reported
        if reported is not None:
            store.authorize_output(ctx,"execute")
            if (self.gateway is not None
                    or self.recovery is not None and not isinstance(self.recovery,ScopedNativeRecovery)
                    or request.purpose!="interactive" or request.claim_to_check is not None):
                raise ContractError("AS_REPORTED_AGENT_SCOPE")
        elif policy is not None:
            store.authorize_output(ctx,"execute")
            if (self.gateway is not None or self.local_planner is not None or self.recovery is not None
                    or request.purpose!="interactive"):
                raise ContractError("PUBLIC_DEVELOPMENT_PATH_DISABLED")
        elif ctx.tenant_id.root!="synthetic" or ctx.semantic_policy.root!=POLICY:
            raise ContractError("AGENT_SCOPE")
        ledger=RunBudget(ctx,cancel,budget_profile,recovery=self.recovery is not None and not isinstance(self.recovery,ScopedNativeRecovery),
                         dual=isinstance(self.recovery,ScopedDualOcrRecovery),
                         reported_ocr=isinstance(self.recovery,ScopedNativeRecovery) and self.recovery.acquire is not None)
        if isinstance(self.recovery,ScopedDualOcrRecovery):
            ledger.deadline=min(ledger.deadline,self.recovery.authority.expires_ms)
        selection=request.selection
        tasks=tuple(intent(request.question))
        if reported is not None and any(tool not in ("get_statement","search_evidence","unsupported")
                and (tool,target)!=("compute_ratios",reported.ratio) for tool,target in tasks):
            raise ContractError("AS_REPORTED_AGENT_SCOPE")
        if isinstance(reported,ReportedFlowApproval):
            concepts={cell.context.concept for cell in reported.cells}
            if (selection is None or selection.entity!=reported.entity or selection.scope!="consolidated"
                    or selection.periods!=(reported.period,)
                    or any(tool in ("get_statement","search_evidence") and target not in concepts for tool,target in tasks)):
                raise ContractError("VAS_B02_AGENT_SCOPE")
        mode="Strict" if request.purpose=="official" or any(t[0]=="assess_health" for t in tasks) else request.mode
        manifest=None
        intent_failure=None
        try:
            ledger.check()
            if (self.local_planner is not None and request.purpose=="interactive" and request.claim_to_check is None
                    and any(tool=="unsupported" for tool,_ in tasks)
                    and all(tool in MULTIPART_ACTIONS or tool=="unsupported" for tool,_ in tasks)):
                actions=local_intent_actions(request.question)
                known=tuple(task for task in tasks if task[0]!="unsupported")
                if reported is not None:
                    concepts={cell.context.concept for cell in reported.cells}
                    actions={tool:tuple(target for target in targets
                        if (tool=="compute_ratios" and target==reported.ratio)
                        or (tool in ("get_statement","search_evidence") and target in concepts))
                        for tool,targets in actions.items()}
                if known:
                    actions={tool:tuple(target for target in targets if (tool,target) not in known)
                             for tool,targets in actions.items()}
                possible=tuple((tool,target) for tool,targets in actions.items() for target in targets)
                explore=reported is None and not known and not possible and 2<=len(tasks)<=4
                if (len(tasks)==1 and len(possible)==1 and possible[0][0]=="compute_trend"
                        and selection is not None and selection.entity and selection.scope and selection.cutoff
                        and not requirements(*possible[0],selection)):
                    target=possible[0][1]
                    ledger.trace.append(dict(event="CLARIFY_REQUIRED_PERIOD",tool="compute_trend",target=target))
                    outcome=ClaimOutcome(target=target,verdict="ABSTAIN",reason="CLARIFY_PERIOD")
                    result=self.finish(ctx,ledger,selection,mode,"CLARIFICATION",(outcome,),None,
                        ("SELECT_EXACT_PERIOD",),request=request)
                    return result,tuple(ledger.trace)
                if possible or explore:
                    grounded=explicit_multipart_actions(request.question) if possible and len(tasks)>1 else ()
                    allowed=set(known)|set(possible)
                    if reported is not None and not set(grounded)<=allowed:
                        grounded=()
                    try:
                        objectives=clause_objectives(request.question)
                        proposed,intent_failure=self.local_planner.plan(ctx,ledger,request.question,
                            MULTIPART_ACTIONS if explore else actions,store.native.blobs.authorizer,
                            minimum=len(tasks) if explore else None,
                            required=possible,
                            clauses=objectives if len(tasks)>1 and possible else ())
                        grounded_actions={action for _,choices in objectives for action in choices}
                        if not explore and not set(proposed)<=set(possible)&grounded_actions:
                            raise ContractError("LOCAL_MODEL_ACTION_DENIED")
                        if intent_failure:
                            require_current_authorization(ctx,self.local_planner.RESOURCE,"plan",store.native.blobs.authorizer)
                            ledger.trace.append(dict(event="LOCAL_MODEL_FALLBACK",reason=intent_failure))
                        ledger.trace.append(dict(event="LOCAL_MODEL_PLAN",actions=proposed))
                        if explore and proposed:
                            # An ungrounded plan needs confirmation before it can select a financial claim.
                            outcomes=tuple(ClaimOutcome(target=target,verdict="ABSTAIN",reason="CONFIRM_MODEL_INTENT",
                                                        details=(tool,)) for tool,target in proposed)
                            result=self.finish(ctx,ledger,selection,mode,"CLARIFICATION",outcomes,None,
                                ("SELECT_FINANCIAL_INTENT",),request=request)
                            return result,tuple(ledger.trace)
                        if proposed:
                            combined=tuple(dict.fromkeys((*known,*proposed)))
                            if not intent_failure and not explore:
                                augmented=complete_grounded_clauses(request.question,combined)
                                if reported is not None:
                                    augmented=tuple(task for task in augmented if task in allowed)
                                if augmented!=combined:
                                    ledger.check()
                                    require_current_authorization(ctx,self.local_planner.RESOURCE,"plan",store.native.blobs.authorizer)
                                    ledger.trace.append(dict(event="LOCAL_GROUNDED_FALLBACK",actions=augmented))
                                    combined=augmented
                            missing=bool(uncovered_clauses(request.question,combined))
                            if missing and grounded:
                                ledger.trace.append(dict(event="LOCAL_GROUNDED_FALLBACK",actions=grounded))
                                tasks=grounded
                            else:
                                tasks=(*combined,("unsupported","unsupported")) if missing else combined
                        elif grounded:
                            ledger.trace.append(dict(event="LOCAL_GROUNDED_FALLBACK",actions=grounded))
                            tasks=grounded
                        elif len(tasks)==1 and (fallback:=explicit_single_action(request.question,actions)):
                            ledger.trace.append(dict(event="LOCAL_GROUNDED_FALLBACK",actions=fallback))
                            tasks=fallback
                    except ContractError as error:
                        if error.code not in {"LOCAL_MODEL_TIMEOUT","LOCAL_MODEL_UNAVAILABLE",
                                              "LOCAL_MODEL_REPLY_SCHEMA","LOCAL_MODEL_ACTION_DENIED"}:
                            raise
                        ledger.trace.append(dict(event="LOCAL_MODEL_FALLBACK",reason=error.code))
                        if error.code in {"LOCAL_MODEL_TIMEOUT","LOCAL_MODEL_UNAVAILABLE"}:
                            intent_failure=error.code
                            fallback=grounded or (explicit_single_action(request.question,actions) if len(tasks)==1 else ())
                            if fallback and ledger.now()<ledger.deadline-ledger.profile["reserve_ms"]:
                                require_current_authorization(ctx,self.local_planner.RESOURCE,"plan",store.native.blobs.authorizer)
                                ledger.trace.append(dict(event="LOCAL_GROUNDED_FALLBACK",actions=fallback))
                                tasks=fallback
                    if intent_failure and ledger.now()>=ledger.deadline-ledger.profile["reserve_ms"]:
                        outcome=ClaimOutcome(target="unsupported",verdict="ABSTAIN",reason=intent_failure)
                        result=self.finish(ctx,ledger,selection,mode,"ABSTAIN",(outcome,),None,(),request=request)
                        return result,tuple(ledger.trace)
            if (len(intent_clauses(request.question))>1 or self.local_planner is not None) and (
                    uncovered:=uncovered_clauses(request.question,tasks)) and any(t[0]!="unsupported" for t in tasks):
                ledger.trace.append(dict(event="TASK_PLAN_INCOMPLETE",clauses=uncovered))
                if ("unsupported","unsupported") not in tasks:
                    tasks=(*tasks,("unsupported","unsupported"))
            if (policy is not None or reported is not None) and not store.financial_ready():
                result=self.finish(ctx,ledger,selection,mode,"ABSTAIN",(),None,("POLICY_UNAPPROVED",),request=request)
                return result,tuple(ledger.trace)
            needs_selection=any(t not in ("explain_ratio","unsupported") for t,_ in tasks)
            if needs_selection and (selection is None or not (selection.entity and selection.scope and selection.periods and selection.cutoff)):
                result=self.finish(ctx,ledger,selection,mode,"CLARIFICATION",(),None,("SELECT_ENTITY_SCOPE_PERIOD_CUTOFF",),request=request)
            else:
                try:
                    manifest,outcomes=self.plan(ctx,request,tasks,ledger,initial)
                    recovery_block=next((entry["reason"] for entry in reversed(ledger.trace)
                        if entry.get("event")=="OCR_CHECKPOINT_RECOVERY"
                        and entry.get("reason") in AS_REPORTED_RECOVERY_BLOCKS),None) if reported is not None else None
                    if recovery_block:
                        outcomes=tuple(outcome.model_copy(update={"reason":recovery_block})
                            if outcome.verdict=="ABSTAIN" and outcome.missing else outcome for outcome in outcomes)
                    if intent_failure:
                        outcomes=tuple(outcome.model_copy(update={"reason":intent_failure})
                            if outcome.reason=="UNSUPPORTED_INTENT" else outcome for outcome in outcomes)
                except ContractError as error:
                    if error.code not in {"AGENT_BUDGET_EXHAUSTED","TOOL_BUDGET_EXHAUSTED","REPEATED_TOOL_FINGERPRINT"}:
                        raise
                    ledger.trace.append(dict(event="STOP",reason=error.code))
                    result=self.finish(ctx,ledger,selection,mode,"ABSTAIN",(),None,(error.code,),request=request)
                    return result,tuple(ledger.trace)
                answers=[o for o in outcomes if o.verdict!="ABSTAIN"]
                status="ABSTAIN" if not answers else "ANSWER" if all(o.verdict=="ANSWER" for o in outcomes) else "CAVEATS"
                actions=("PROVIDE_MISSING_EVIDENCE",) if any(o.missing for o in outcomes) else ()
                if answers and any(step.get("event")=="TASK_PLAN_INCOMPLETE" for step in ledger.trace):
                    actions=(*actions,"CLARIFY_UNRESOLVED_TASKS")
                if not answers and any(o.reason=="CLARIFY_PERIOD" for o in outcomes):
                    status="CLARIFICATION"
                    actions=("SELECT_EXACT_PERIOD",)
                result=self.finish(ctx,ledger,selection,mode,status,outcomes,manifest,actions,request=request)
            return result,tuple(ledger.trace)
        finally:
            ledger.terminal=True

    def plan(self,ctx,request,tasks,ledger,initial):
        selection=request.selection
        releases=self.catalog if initial is None else tuple(a for a in self.catalog if a.snapshot.sha256 in initial)
        grouped={}
        needs={}
        for task in tasks:
            command,target=task
            if command=="unsupported":
                continue
            tool=("compute_ratios" if (target,"default") in REGISTRY else "get_statement") if command in ("verify","negative") else command
            needed=requirements(command,target,selection)
            needs[task]=(tool,needed)
            if command in ("verify","negative","get_statement","search_evidence","compute_ratios","compare_periods","compute_trend","compute_piotroski") and not needed:
                continue
            grouped.setdefault(tool,[]).append(task)
        required=tuple(dict.fromkeys(r for _,rs in needs.values() for r in rs))
        if all(t in ("explain_ratio","unsupported") for t,_ in tasks):
            manifest=None
        else:
            manifest=ledger.pin(lambda:self.registry.pin(ctx,selection,releases,required))

        def execute_steps(pin,catalog=self.catalog):
            data={}
            for number,(tool,group) in enumerate(grouped.items()):
                targets=tuple(t for _,t in group if tool in ("get_statement","search_evidence","compute_ratios","compare_periods","compute_trend","explain_ratio"))
                step=PlanStep(step=f"step-{number}",tool=tool,targets=targets,
                              essential=tuple(dict.fromkeys(r for task in group for r in needs[task][1])))
                result=ledger.call(step,pin,lambda:self.registry.call(ctx,step,selection,pin,catalog,request.purpose))
                for index,task in enumerate(group):
                    if tool in ("list_periods","get_validation_report","get_document_status","list_documents") and result.status=="OK":
                        data[task]=dict(records=result.rows)
                        continue
                    slot=index if targets else 0
                    if result.status=="OK" and len(result.rows)>slot:
                        data[task]=result.rows[slot]
            return data

        defer_missing=(manifest is not None and required and grouped and not self.catalog
            and self.registry.store.as_reported is not None and isinstance(self.recovery,ScopedNativeRecovery)
            and self.recovery.applies(manifest) and len(required)==len(manifest.unresolved)
            and all(reason=="MISSING" for _,reason in manifest.unresolved)
            and all(essential for _,essential in needs.values()))
        data={} if defer_missing else execute_steps(manifest)
        if defer_missing:
            ledger.trace.append(dict(event="DEFER_MISSING_TO_RECOVERY",tools=tuple(grouped),snapshot=manifest.sha256))
        if manifest is not None and required and manifest.unresolved and grouped:
            missing=tuple(r for r,issue in manifest.unresolved if issue=="MISSING")
            ledger.trace.append(dict(event="RECOVERY_ISSUES",snapshot=manifest.sha256,
                                     issues=[dict(requirement=r.model_dump(mode="json"),status=issue)
                                             for r,issue in manifest.unresolved]))
            if not missing:
                ledger.trace.append(dict(event="STOP",reason="EVIDENCE_BLOCKED_OR_CONFLICTING"))
            else:
                rows=()
                discovery_ok=True
                if not defer_missing:
                    step=PlanStep(step="recovery-periods",tool="list_periods",depends_on=("step-0",),essential=missing)
                    feedback=ledger.call(step,manifest,lambda:self.registry.call(ctx,step,selection,manifest,self.catalog,request.purpose))
                    rows,discovery_ok=feedback.rows,feedback.status=="OK"
                possible={r["snapshot"] for r in rows if "period" in r}
                if any(r.get("status")=="OCR_CONTEXT_UNRESOLVED" for r in rows):
                    ledger.trace.append(dict(event="RECOVERY_UNAVAILABLE",reason="OCR_CONTEXT_UNRESOLVED",
                                             authority="NO_OCR_CHILD_ATTEMPTS"))
                discovered=self.catalog
                release=None
                if (isinstance(self.recovery,ScopedNativeRecovery) and not rows and discovery_ok
                        and self.recovery.applies(manifest)):
                    release=ledger.recover(ctx,self.recovery,manifest,self.registry)
                    if release is not None:
                        discovered=(*discovered,release)
                        possible.add(release.snapshot.sha256)
                if possible-{a.snapshot.sha256 for a in manifest.selected}:
                    updated=ledger.pin(lambda:self.registry.pin(ctx,selection,discovered,required))
                    saved={(f.concept,f.period) for f in manifest.facts}
                    next_facts={(f.concept,f.period) for f in updated.facts}
                    blocked={(r,issue) for r,issue in manifest.unresolved if issue!="MISSING"}
                    newly_blocked={(r,issue) for r,issue in updated.unresolved if issue!="MISSING"}-blocked
                    if next_facts>saved and not newly_blocked:
                        gained=[dict(concept=f.concept,period=f.period.model_dump(mode="json"))
                                for f in updated.facts if (f.concept,f.period) not in saved]
                        ledger.trace.append(dict(event="REPinned",old=manifest.sha256,new=updated.sha256,
                                                 gained=gained,reason="AUTHORIZED_COMPATIBLE_EVIDENCE",invalidated=True))
                        manifest=updated
                        data=execute_steps(manifest,discovered)
                    elif newly_blocked or release is not None:
                        ledger.trace.append(dict(event="REPinned",old=manifest.sha256,new=updated.sha256,
                                                 reason="REVALIDATE_DISCOVERED_EVIDENCE",invalidated=True))
                        manifest=updated
                        data=execute_steps(manifest,discovered)
                    else:
                        ledger.trace.append(dict(event="DISCOVERY",reason="NO_NEW_ELIGIBLE_EVIDENCE"))
                elif not rows:
                    ledger.trace.append(dict(event="DISCOVERY",reason="NO_NEW_ELIGIBLE_EVIDENCE"))
                if (self.recovery is not None and not isinstance(self.recovery,ScopedNativeRecovery)
                        and ledger.profile["ocr"] and manifest.unresolved and
                        all(issue=="MISSING" for _,issue in manifest.unresolved) and self.recovery.applies(manifest)):
                    release=ledger.recover(ctx,self.recovery,manifest,self.registry)
                    if release is not None:
                        discovered=tuple(a for a in discovered if a.snapshot.source!=release.snapshot.source)+(release,)
                        manifest=ledger.pin(lambda:self.registry.pin(ctx,selection,discovered,required))
                        data=execute_steps(manifest,discovered)
        outcomes=[]
        for task in tasks:
            if task not in needs:
                outcomes.append(ClaimOutcome(target="unsupported",verdict="ABSTAIN",reason="UNSUPPORTED_INTENT"))
                continue
            tool,needed=needs[task]
            if tool in ("get_statement","search_evidence","compute_ratios","compare_periods","compute_trend","compute_piotroski") and not needed:
                outcomes.append(ClaimOutcome(target=task[1],verdict="ABSTAIN",reason="CLARIFY_PERIOD"))
            elif defer_missing and task not in data and all((r,"MISSING") in manifest.unresolved for r in needed):
                outcomes.append(ClaimOutcome(target=task[1],verdict="ABSTAIN",reason="MISSING",missing=needed))
            else:
                outcomes.append(gate(task,tool,data.get(task),manifest,selection,request,self.registry.store.profile,needed))
        return manifest,tuple(outcomes)

    def finish(self,ctx,ledger,selection,mode,status,outcomes,manifest,actions,*,request=None):
        outcomes=tuple(dict.fromkeys(outcomes))
        answer=AnswerSet(status=status,mode=mode,tier=ctx.source_tier,manifest=manifest.sha256 if manifest else None,
            selection=selection,policy=(self.registry.store.as_reported.output_policy
                                        if self.registry.store.as_reported else POLICY_VERSION),
            trace=fingerprint([ledger.profile,ledger.trace]),outcomes=outcomes,next_actions=actions)
        refs=reference_manifest(answer)
        view={name:kind for name,(kind,_) in refs.items()}
        for attempt in range(3):
            try:
                ledger.check(final=True)
                ledger.debit("compose")
                ledger.debit("total")
                if attempt==1:
                    ledger.debit("recompose")
                composer=self.composer if attempt<2 else compose
                if attempt==0 and self.gateway is not None:
                    try:
                        intent_code={"CLARIFICATION":"clarification","ABSTAIN":"status"}.get(status,"financial_answer")
                        draft=validate(self.gateway.draft(ctx,ledger,view,intent_code),refs)
                        ledger.trace.append(dict(event="GATEWAY_MOCK_VALIDATED"))
                    except ContractError as error:
                        ledger.trace.append(dict(event="GATEWAY_LOCAL_FALLBACK",reason=error.code))
                        draft=validate(composer(view.copy()),refs)
                else:
                    draft=validate(composer(view.copy()),refs)
                traced_recovery=any(t.get("event")=="RECOVERY_PLAN" for t in ledger.trace)
                if traced_recovery:
                    ledger.trace.append(dict(event="RECOVERY_USAGE",counts=ledger.usage.copy(),limits=ledger.profile.copy()))
                if self.gateway is not None or traced_recovery:
                    answer=answer.model_copy(update={"trace":fingerprint([ledger.profile,ledger.trace])})
                artifact=self.renderer(draft,answer,refs)
                receipt=self.verifier.verify_and_issue(ctx,answer,manifest,artifact,ledger,request=request)
                result=self.verifier.deliver(ctx,receipt,selection)
                ledger.check(final=True)
                return result
            except ContractError as error:
                if error.code=="VERIFIER_STALE_SELECTION" and manifest is not None and status=="ABSTAIN":
                    ledger.trace.append(dict(event="STOP",reason=error.code))
                    stale=ClaimOutcome(target="selection",verdict="ABSTAIN",reason=error.code)
                    return self.finish(ctx,ledger,selection,mode,"ABSTAIN",(stale,),None,("SELECT_CURRENT_REVISION",),request=request)
                if error.code in {"AUTHORIZATION_DENIED","FINANCIAL_AUTH_SCOPE","AGENT_DEADLINE","RUN_CANCELLED_OR_TERMINAL",
                                  "VERIFIER_STALE_SELECTION","SNAPSHOT_UNAVAILABLE","BLOB_INTEGRITY_ERROR"}:
                    raise
        # Built-in status-only envelope is still validated and independently verified.
        safe=answer.model_copy(update={"status":"ABSTAIN","manifest":None,"outcomes":(),"next_actions":("OUTPUT_UNVERIFIED",)})
        ledger.debit("total")
        refs=reference_manifest(safe)
        draft=validate(compose({name:kind for name,(kind,_) in refs.items()}),refs)
        receipt=self.verifier.verify_and_issue(ctx,safe,None,render(draft,safe,refs),ledger,request=request)
        return self.verifier.deliver(ctx,receipt,selection)
