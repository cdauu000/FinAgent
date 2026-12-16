"""Offline M5 run loop. All user-facing financial bytes use verified delivery."""
from fractions import Fraction
from decimal import Context, localcontext
import json
import re
import time

from .agent_output import OutputVerifier, compose, reference_manifest, render, sign, validate
from .agent_recovery import RecoveryResult, ScopedDualOcrRecovery, ScopedNativeRecovery
from .agent_tools import (MULTIPART_ACTIONS, TOOLS, ToolRegistry, b02_comparison_intent, causal_financial_dependencies,
                          answer_objectives,calculation_request,check_answer_plan,
                          clause_objectives, complete_grounded_clauses,financial_change_objectives,
                          explicit_multipart_actions, explicit_single_action, intent,
                          intent_clauses, local_intent_actions, narrative_topics, period_for, requirements, uncovered_clauses)
from .context_recovery import (CAUSE_YEAR, QUERIES, CauseObjective, ScopedContextRecovery, cause_objective,
                               legacy_calendar_year, required_context_evidence)
from .contracts.agent import AgentRequest, AnswerSet, Citation, ClaimOutcome, NumericClaim, PlanStep, SemanticClaim
from .contracts.base import ContractError
from .contracts.execution import AttemptRef, require_current_authorization
from .contracts.identity import AttemptId, LeaseId, SourceRef, TaskId
from .contracts.native import LocaleProfile
from .evidence_retrieval import tokens
from .financial_analysis import exact
from .financial_kernel import REGISTRY, fact_for
from .html_observation import HtmlObservationRequest, HtmlToolStep, financial_candidate, objective, source_index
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
    if tool=="compare_periods" and row.get("definition") in ("b02-comparison-1","synthetic-comparison-1"):
        if row["status"]!="AVAILABLE":
            return empty(row["reason"])
        refs = [dict(snapshot=r["pin"],statement=r["statement"],fact=r["fact"],support=r["support"],
                     region=r["region"]) for r in row["inputs"]]
        citations = tuple(dict.fromkeys(citation(ref) for ref in refs))
        periods = period_for(target,selection.periods)
        proof,variant,basis = row["sha256"],row["variant"],row["inputs"][0]["basis"]
        value = row["value"]
        warnings = (("AS_REPORTED_PRECISION_UNKNOWN",) if row.get("as_reported") else ()) + (
            ("SOURCE_INEXACT",) if row["inexact"] else ())
        claim = NumericClaim(id="claim-"+fingerprint([proof,variant]),label=target,value=value,
            sign=sign(value),unit=row["unit"],entity=manifest.entity,scope=manifest.scope,period=periods[-1],
            basis=basis,variant=variant,manifest=manifest.sha256,calculation=proof,citations=citations)
        relation = SemanticClaim(id="relation-"+proof,predicate=row["direction"],subject=target,proof=proof,
            basis=basis,periods=periods,variant="synthetic_period_comparison" if row["definition"]=="synthetic-comparison-1"
            else "b02_period_comparison",citations=citations)
        return ClaimOutcome(target=target,verdict="CAVEATS" if warnings else "ANSWER",reason="COMPARABLE_PERIODS",
                            claim=claim,relation=relation,warnings=warnings,details=row.get("measures",()))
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
    def __init__(self,store,index,catalog,*,composer=compose,renderer=render,recovery=None,gateway=None,local_planner=None,
                 html_observer=None,html_authorizer=None):
        self.registry=ToolRegistry(store,index,html_observer=html_observer,html_authorizer=html_authorizer)
        self.verifier=OutputVerifier(store)
        self.catalog=tuple(catalog)
        self.composer=composer
        self.renderer=renderer
        self.recovery=recovery
        if recovery is not None and recovery.store is not store:
            raise ContractError("RECOVERY_SCOPE")
        self.gateway=gateway
        self.local_planner=local_planner

    def inspect_html(self,ctx,source,questions,*,cancel=lambda:False):
        """Plan an observation only for answerable document intents. This port cannot issue receipts."""
        source=SourceRef.model_validate(source)
        if (not isinstance(questions,(list,tuple)) or not 0<len(questions)<=32
                or any(type(q) is not str or not 0<len(q)<=500 for q in questions)
                or ctx.source_tier!="public" or source.tenant_id!=ctx.tenant_id):
            raise ContractError("HTML_OBSERVATION_SCOPE")
        goals=tuple(objective(question) for question in questions)
        needs_source=tuple(len(scopes)==1 and bool(concepts) for scopes,concepts,_ in goals)
        budget=RunBudget(ctx,cancel)
        try:
            budget.check()
            rows=()
            status="NOT_REQUIRED"
            if any(needs_source):
                step=HtmlToolStep((source.sha256,))
                attempt_key=fingerprint([ctx.request_id.root,source.model_dump(mode="json"),time.monotonic_ns()])
                lease=LeaseId("html-lease-"+attempt_key)
                attempt=AttemptRef(task_id=TaskId("html-task-"+attempt_key),attempt_id=AttemptId("html-attempt-"+attempt_key),
                                   epoch=1,lease_id=lease,owner_id=ctx.principal_id.root,source_revision=source.revision_id)
                deadline=ctx.deadline.model_copy(update={"monotonic_ms":budget.deadline-budget.profile["reserve_ms"]})
                request=HtmlObservationRequest(source=source,attempt=attempt,deadline=deadline)
                budget.trace.append(dict(event="HTML_OBSERVATION_PLAN",source_sha256=source.sha256,
                    source_revision=source.revision_id.root,attempt=attempt.attempt_id.root,
                    objectives=[dict(scopes=scopes,concepts=concepts) for scopes,concepts,_ in goals]))
                outcome=budget.call(step,None,lambda:self.registry.observe_html(ctx,request,cancel=budget.is_set))
                status=outcome.status
                if outcome.observation is not None:
                    rows=source_index(outcome.observation.regions,source.sha256)
            with localcontext(Context(prec=24)):
                answers=[]
                for question,required,goal in zip(questions,needs_source,goals,strict=True):
                    budget.check()
                    if required and status!="OK":
                        answers.append(dict(question=question,status="TYPED_ABSTAIN",reason=status,
                            scope=goal[0][0],concepts=goal[1],financial_receipt=False))
                    else:
                        answers.append(financial_candidate(rows,question))
            if status=="OK":
                self.registry.authorize_html(ctx,source)
            budget.check(final=True)
            return dict(source=source.model_dump(mode="json"),status=status,answers=answers,
                        financial_admission=False,financial_receipt=False),tuple(budget.trace)
        finally:
            budget.terminal=True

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
    def seek_document_cause(ctx,ledger,recovery,objective,*,quantitative_status=None,verified_year=None,
                            verified_period=None,verify=True):
        tool,target,concepts=causal_financial_dependencies(objective.topic)
        years=objective.years
        ledger.trace.append(dict(event="CAUSE_OBJECTIVE",topic=objective.topic,periods=objective.years,
            direction=objective.change,prospective=objective.prospective,
            quantitative_tool=tool,quantitative_target=target,quantitative_dependencies=concepts,
            period_dependency="ALIGNED_PRIOR_AND_CURRENT" if len(years)<2 else "EXACT_INTERVALS_AND_REPORTING_VARIANT",
            narrative_dependencies=("explicit_explanation","opposing_evidence"),
            quantitative_status=quantitative_status or ("NO_AUTHORIZED_FINANCIAL_SNAPSHOT" if concepts else "UNMAPPED_CONCEPT"),
            verified_year=verified_year))
        denial="NOTE_CAUSE_INSUFFICIENT"
        provisional=None
        verification_calls=2 if verify and (verified_year or verified_period) else 1
        for tool,reader in (("retrieve_context",recovery.lookup),("expand_context",recovery.expand),
                            ("extract_context_native",recovery.native)):
            if reader is None:
                continue
            # Leave budget for the independent reread when the search finds a candidate.
            if any(ledger.usage[key]+1+verification_calls>ledger.profile[key] for key in ("physical","total")):
                if provisional is None:
                    denial="AGENT_BUDGET_EXHAUSTED"
                break
            try:
                state,claim=recovery.cause_round(ctx,ledger,objective,reader,tool,verified_year=verified_year,
                                                verified_period=verified_period)
            except ContractError as error:
                if error.code not in ("CONTEXT_RECOVERY_EVIDENCE","TOOL_UNAVAILABLE"):
                    raise
                ledger.trace.append(dict(tool=tool,field="cause",status=error.code))
                if error.code=="TOOL_UNAVAILABLE":
                    denial=error.code
                    continue
                provisional=None
                denial=error.code
                break
            if state=="MISSING":
                continue
            if state in ("CONFLICTING","AMBIGUOUS"):
                provisional=None
                denial="NOTE_CAUSE_"+state
                break
            provisional=claim
            if verified_year is None and verified_period is None or claim.get("fiscal_year"):
                break
            ledger.trace.append(dict(event="NARRATIVE_CONTEXT_REQUIRED",reason="FISCAL_PERIOD_UNBOUND"))
        if provisional is not None:
            if not verify:
                return dict(status="SOURCE_CAUSE_CANDIDATE",claim=provisional)
            try:
                return OutputVerifier.verify_document_cause(ctx,ledger,recovery,objective,provisional,
                    verified_year=verified_year,verified_period=verified_period)
            except ContractError as error:
                if error.code not in ("VERIFIER_CONTEXT_EVIDENCE","CONTEXT_RECOVERY_EVIDENCE"):
                    raise
                denial=error.code
        recovery.authorize(ctx,"read")
        recovery.authorize(ctx,"review")
        ledger.check(final=True)
        return dict(status="ABSTAIN",claim_type="INSUFFICIENT_EVIDENCE",reason=denial)

    @staticmethod
    def answer_document_metadata(ctx,recovery,question,*,entity,scope):
        text=folded(question) if type(question) is str and len(question)<=512 else ""
        if not text:
            return dict(status="ABSTAIN",reason="METADATA_INTENT_UNSUPPORTED"),()
        if ";" not in text and (objective:=cause_objective(text,source_labels=(folded(entity),))) is not None:
            if not isinstance(recovery,ScopedContextRecovery) or (entity,scope)!=(recovery.entity,recovery.scope):
                raise ContractError("CONTEXT_RECOVERY_SCOPE")
            ledger=RunBudget(ctx,lambda:False)
            try:
                result=LocalAgent.seek_document_cause(ctx,ledger,recovery,objective)
                return result,tuple(ledger.trace)
            finally:
                ledger.terminal=True
        if len(intent_clauses(question))!=1 or any(char.isdecimal() for char in text):
            return dict(status="ABSTAIN",reason="METADATA_INTENT_UNSUPPORTED"),()
        vocabulary={"period":("NIEN DO","KY KE TOAN","NAM TAI CHINH","FISCAL YEAR"),
                    "currency":("DON VI TIEN TE","REPORTING CURRENCY"),
                    "basis":("CO SO LAP","ACCOUNTING STANDARD")}
        fields=tuple(field for field,terms in vocabulary.items() if any(term in text for term in terms))
        if (len(fields)!=1 or any(term in text for term in ("VI SAO","TAI SAO","WHY","CAUSE","NGUYEN NHAN","THAY DOI"))):
            return dict(status="ABSTAIN",reason="METADATA_INTENT_UNSUPPORTED"),()
        results,trace=LocalAgent.recover_context(ctx,recovery,fields,entity=entity,scope=scope)
        return results[fields[0]],trace

    @staticmethod
    def answer_evidence_subgoals(ctx,question,readers,*,cancel=lambda:False):
        """Resolve each requested evidence type through the source-bound readers."""
        if type(question) is not str or not 0<len(question)<=512:
            raise ContractError("CONTEXT_RECOVERY_SCOPE")
        question=re.sub(r"(?i)(\b(?:theo thuyết minh|theo thuyet minh|theo báo cáo|theo bao cao|according to the notes)),"
                        r"(?=\s+(?:tại sao|tai sao|vì sao|vi sao|why|nguyên nhân|nguyen nhan|điều gì|dieu gi)\b)",r"\1",question)
        clauses=[clause for part in question.split(";") for clause in intent_clauses(part)]
        if not 1<=len(clauses)<=4 or not 1<=len(readers)<=16:
            raise ContractError("CONTEXT_RECOVERY_SCOPE")
        ledger=RunBudget(ctx,cancel)
        outcomes=[]
        used=set()
        try:
            for clause in clauses:
                label=folded(clause).removeprefix("CON ")
                alias,separator,body=label.partition(":")
                matched={reader for name,reader in readers.items() if folded(name) and
                         (folded(name)==alias.strip() if separator else re.search(
                             rf"(?<!\w){re.escape(folded(name))}(?!\w)",label))}
                if not matched and not separator and len(readers)==1:
                    matched=set(readers.values())
                source_labels=tuple(folded(name) for name,reader in readers.items() if reader in matched)
                objective=cause_objective(body.strip() if separator else label,source_labels=source_labels)
                field=required_context_evidence(clause)
                if len(matched)!=1 or (field is None and objective is None):
                    outcomes.append(dict(clause=clause,status="ABSTAIN",reason="SUBGOAL_UNRESOLVED"))
                    continue
                reader,=matched
                if objective is not None:
                    answer=LocalAgent.seek_document_cause(ctx,ledger,reader,objective)
                    outcomes.append(dict(clause=clause,required_evidence="cause",**answer))
                else:
                    answers,_=LocalAgent.recover_context(ctx,reader,(field,),entity=reader.entity,scope=reader.scope,ledger=ledger)
                    outcomes.append(dict(clause=clause,required_evidence=field,**answers[field]))
                used.add(reader)
            for reader in used:
                reader.authorize(ctx,"read")
                reader.authorize(ctx,"review")
            ledger.check(final=True)
            complete=all(item["status"] in ("VERIFIED_DOCUMENT_METADATA","VERIFIED_PRINTED_FORMULA",
                                            "VERIFIED_SOURCE_STATED_CAUSE") for item in outcomes)
            return dict(status="VERIFIED_COMPLETE" if complete else "INSUFFICIENT_EVIDENCE",subgoals=outcomes),tuple(ledger.trace)
        finally:
            ledger.terminal=True

    def quote_note(self,ctx,ref,*,terms,entity,scope,period=None):
        self.registry.store.authorize_output(ctx,"execute")
        wanted=set(tokens(folded(terms))) if type(terms) is str and len(terms)<=512 else set()
        if period is not None or not wanted:
            return dict(status="ABSTAIN",reason="NOTE_CONTEXT_UNRESOLVED")
        passages=self.registry.index.search(ctx,(ref,),query=terms,limit=64,
            kind="NARRATIVE_OBSERVATION",filters={"entity":entity,"scope":scope})
        matching=[note for note in passages if not note.get("section") and wanted<=set(tokens(folded(note["text"])))]
        if len(passages)==64 or len(matching)!=1:
            return dict(status="ABSTAIN",reason="NOTE_EVIDENCE_UNRESOLVED")
        return self.verifier.verify_note_quote(ctx,ref,matching[0],entity=entity,scope=scope)

    def reason_financial_change(self,ctx,question,selection,recovery,*,cancel=lambda:False):
        """Return a reverified movement receipt and a separately grounded narrative result."""
        if (not isinstance(recovery,ScopedContextRecovery) or selection is None
                or (selection.entity,selection.scope)!=(recovery.entity,recovery.scope)
                or type(question) is not str or not 0<len(question)<=512):
            raise ContractError("CONTEXT_RECOVERY_SCOPE")
        objective=cause_objective(folded(question),source_labels=(folded(recovery.entity),))
        if objective is None:
            return dict(status="ABSTAIN",reason="CAUSAL_INTENT_UNSUPPORTED"),()
        objective=objective._replace(aliases=narrative_topics(objective.topic))
        ledger=RunBudget(ctx,cancel)
        bounded=ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":ledger.deadline})})
        recovery.authorize(bounded,"read")
        recovery.authorize(bounded,"review")
        tool,target,dependencies=causal_financial_dependencies(objective.topic)
        periods=period_for(target,selection.periods) if target else ()
        years=tuple(str(period.fiscal_year) for period in periods)
        problem=None
        delivery=relation=None
        trace=()
        if not dependencies:
            problem="UNMAPPED_CONCEPT"
        elif objective.prospective:
            problem="PROSPECTIVE_NOT_OBSERVED"
        elif len(periods)!=2 or len(selection.periods)!=2 or (
                objective.years and (not set(objective.years)<=set(years) or len(objective.years)==1
                                     and objective.years[0]!=years[-1])):
            problem="EXACT_COMPARATIVE_PERIODS_REQUIRED"
        elif tool=="get_statement":
            problem="MOVEMENT_TOOL_UNAVAILABLE"
        else:
            request_question=f"compare {target}" if tool=="compare_periods" else f"trend {target}"
            delivery,trace=self.execute(bounded,AgentRequest(question=request_question,selection=selection),cancel=cancel,
                budget_profile=dict(physical=6,total=8,pins=1,retries=0,ocr=0))
            ledger.usage.update(physical=6,total=8,pins=1)
            outcome=next((row for row in json.loads(delivery.artifact)["outcomes"] if row["target"]==target),None)
            if outcome is None or not outcome.get("relation"):
                problem=outcome["reason"] if outcome else "MOVEMENT_UNAVAILABLE"
            else:
                relation=outcome["relation"]
                if not outcome["citations"] or any(
                        item["region"]["page"]["source"]!=recovery.source.model_dump(mode="json")
                        for item in outcome["citations"]):
                    raise ContractError("CAUSAL_MOVEMENT_SOURCE_MISMATCH")
        expected={"TANG":"INCREASED","GIAM":"DECREASED","INCREASED":"INCREASED","DECREASED":"DECREASED"}.get(objective.change)
        disagrees=relation is not None and (relation["predicate"]!=expected if expected else relation["predicate"]=="UNCHANGED")
        if disagrees:
            narrative=dict(status="ABSTAIN",reason="ASKED_MOVEMENT_CONTRADICTED")
        else:
            current=periods[-1] if relation and periods[-1].kind=="flow" else None
            narrative=LocalAgent.seek_document_cause(bounded,ledger,recovery,objective,
                quantitative_status="VERIFIED_MOVEMENT" if relation else problem,
                verified_year=legacy_calendar_year(current),verified_period=current)
            if narrative.get("claim",{}).get("fiscal_year"):
                narrative=self.bind_financial_explanation(bounded,ledger,outcome,periods[-1],target,objective,narrative)
        recovery.authorize(bounded,"read")
        recovery.authorize(bounded,"review")
        if delivery is not None and self.verifier.deliver(bounded,delivery.receipt,selection)!=delivery:
            raise ContractError("CAUSAL_MOVEMENT_RECEIPT")
        ledger.check(final=True)
        supplied=narrative["status"]=="VERIFIED_SOURCE_STATED_CAUSE"
        linked=bool(narrative.get("financial_binding"))
        status=("ASKED_MOVEMENT_CONTRADICTED" if disagrees else "VERIFIED_MOVEMENT_WITH_REPORTED_EXPLANATION"
                if relation and linked else "PARTIAL_EVIDENCE" if relation or supplied else "ABSTAIN")
        return dict(status=status,movement=relation,receipt=delivery.receipt if delivery is not None else None,
                    missing_dependency=problem,required_concepts=dependencies,narrative=narrative,
                    narrative_period="LINKED" if linked else "UNBOUND" if supplied else None,
                    receipt_scope="FINANCIAL_MOVEMENT" if relation else None),(*trace,*ledger.trace)

    def bind_financial_explanation(self,ctx,ledger,outcome,period,target,objective,result):
        pins={citation["snapshot"] for citation in outcome["citations"]}
        refs={release.snapshot for release in self.catalog if release.snapshot.sha256 in pins}
        if len(refs)==len(pins)==1:
            ref,=refs
            try:
                proof=self.verifier.verify_bound_document_cause(ctx,ledger,ref,period,target,objective,result["claim"])
                return result | {"financial_binding":proof}
            except ContractError as error:
                if error.code!="VERIFIER_NOTE_CONTEXT":
                    raise
        return dict(status="ABSTAIN",reason="VERIFIER_NOTE_CONTEXT")

    def reason_financial_question(self,ctx,question,selection,recovery,*,cancel=lambda:False):
        """Run one bounded premise plan, then seek attributed explanations for supported premises."""
        if (ctx.tenant_id.root!="synthetic" or not isinstance(recovery,ScopedContextRecovery)
                or (selection.entity,selection.scope)!=(recovery.entity,recovery.scope) or not 0<len(question)<=512):
            raise ContractError("FINANCIAL_REASONING_SCOPE")
        objectives=financial_change_objectives(question)
        years=set(CAUSE_YEAR.findall(folded(question)))
        ledger=RunBudget(ctx,cancel)
        bounded=ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":ledger.deadline})})
        recovery.authorize(bounded,"read")
        recovery.authorize(bounded,"review")
        request=AgentRequest(question=question,selection=selection)
        wanted,_,blocked=answer_objectives(request,reasoning=True)
        steps=tuple(PlanStep(step=f"objective-{i}",tool=tool,targets=(target,),essential=needed)
                    for i,(tool,target) in enumerate(wanted) if not blocked and (needed:=requirements(tool,target,selection)))
        delivery,trace,outcomes=None,(),{}
        if steps:
            internal=calculation_request(request,((step.tool,step.targets[0]) for step in steps))
            delivery,trace=self.execute(bounded,internal,cancel=cancel,
                budget_profile=dict(physical=6,total=8,pins=1,retries=0,ocr=0))
            ledger.usage.update(physical=6,total=8,pins=1)
            outcomes={row["target"]:row for row in json.loads(delivery.artifact)["outcomes"]}
        asks_explanation=bool(re.search(r"\b(?:VI SAO|TAI SAO|GIAI THICH|THUYET MINH)\b",folded(question)))
        explanations={}
        for tool,target,topic,direction in objectives:
            outcome=outcomes.get(target,{})
            relation=outcome.get("relation")
            if relation:
                if not outcome["citations"] or any(row["region"]["page"]["source"]!=recovery.source.model_dump(mode="json")
                                                    for row in outcome["citations"]):
                    raise ContractError("CAUSAL_MOVEMENT_SOURCE_MISMATCH")
                actual=relation["predicate"]
                expected={"TANG":"INCREASED","GIAM":"DECREASED"}.get(direction)
                if (not expected or actual==expected) and asks_explanation and topic and actual in ("INCREASED","DECREASED"):
                    current=period_for(target,selection.periods)[-1]
                    ledger.trace.append(dict(event="EXPLANATION_DEPENDENCY_FROM_VERIFIED_MOVEMENT",
                        target=target,period=current.model_dump(mode="json"),predicate=actual,proof=relation["proof"]))
                    objective=CauseObjective(topic,{"INCREASED":"TANG","DECREASED":"GIAM"}[actual],False,
                                             tuple(sorted(years)),narrative_topics(topic))
                    try:
                        result=self.seek_document_cause(bounded,ledger,recovery,objective,quantitative_status="VERIFIED_MOVEMENT",
                            verified_year=legacy_calendar_year(current),
                            verified_period=current if current.kind=="flow" else None,verify=False)
                    except ContractError as error:
                        if error.code!="AGENT_BUDGET_EXHAUSTED":
                            raise
                        result=dict(status="ABSTAIN",reason=error.code)
                    if result.get("claim",{}).get("fiscal_year"):
                        explanations[target]=result
        recovery.authorize(bounded,"read")
        recovery.authorize(bounded,"review")
        verified=self.verifier.issue_financial_answer(bounded,request,steps,ledger,
            calculation=delivery.receipt if delivery else None,reasoning=True,explanations=explanations)
        artifact=json.loads(verified.artifact)
        status={"VERIFIED_FULL_ANSWER":"VERIFIED","VERIFIED_PARTIAL_ANSWER":"PARTIAL_EVIDENCE"}.get(artifact["status"],artifact["status"])
        return dict(status=status,delivery_status=artifact["status"],receipt=verified.receipt,branches=artifact["branches"],
                    interpretation="OBSERVATIONS_AND_ATTRIBUTED_EXPLANATIONS"),(*trace,*ledger.trace)

    def answer_financial_question(self,ctx,request,*,proposal=None,cancel=lambda:False):
        """Answer the original question within the scoped financial plan contract."""
        request=AgentRequest.model_validate(request)
        if ctx.tenant_id.root!="synthetic" or request.purpose!="interactive" or request.claim_to_check is not None:
            raise ContractError("QUESTION_DELIVERY_SCOPE")
        ledger=RunBudget(ctx,cancel)
        bounded=ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":ledger.deadline})})
        if proposal is None:
            wanted,_,blocked=answer_objectives(request)
            steps=tuple(PlanStep(step=f"objective-{i}",tool=tool,targets=(target,),essential=needed)
                        for i,(tool,target) in enumerate(wanted) if not blocked
                        and (needed:=requirements(tool,target,request.selection)))
        else:
            steps=tuple(proposal)
        _,_,_,accepted=check_answer_plan(request,steps)
        intermediate,trace=(None,())
        if accepted:
            intermediate,trace=self.execute(bounded,calculation_request(request,accepted.values()),cancel=cancel)
        ledger.trace.append(dict(event="QUESTION_PLAN_BOUND",actions=tuple(accepted.values())))
        result=self.verifier.issue_financial_answer(bounded,request,steps,ledger,
            calculation=intermediate.receipt if intermediate else None)
        return result,(*trace,*ledger.trace)

    def execute(self,ctx,request,*,initial=None,cancel=lambda:False,budget_profile=None):
        request=AgentRequest.model_validate(request)
        store=self.registry.store
        policy=require_profile(store.public_development,ctx)
        reported=store.as_reported
        joint=getattr(store,"joint_reported",None)
        if joint:
            store.authorize_output(ctx,"execute")
            if (self.gateway or self.local_planner or self.recovery or request.purpose!="interactive"
                    or request.claim_to_check or request.selection is None or request.selection.entity!=joint.entity
                    or request.selection.scope!="consolidated" or request.selection.policy!="explicit-original"
                    or request.selection.periods!=joint.periods):
                raise ContractError("VAS_B02_JOINT_AGENT_SCOPE")
        elif reported is not None:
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
        if reported is None and selection is not None and len(selection.periods)==2 and all(
                p.kind=="flow" for p in selection.periods):
            comparisons,years = b02_comparison_intent(request.question)
            if comparisons and (years and years!=tuple(p.fiscal_year for p in selection.periods)):
                raise ContractError("COMPARISON_QUESTION_PERIOD_MISMATCH")
            if comparisons:
                compared={target for _,target in comparisons}
                tasks=tuple(dict.fromkeys((*comparisons,*(task for task in tasks if task[0]!="unsupported" and
                    (task[0] not in ("compare_periods","compute_trend") or task[1] not in compared)))))
        if joint and (not tasks or any(tool!="compare_periods" or target not in ("Revenue","Gross","Cost","gross_margin")
                                       for tool,target in tasks)):
            raise ContractError("VAS_B02_JOINT_AGENT_SCOPE")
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
            selection=selection,policy=(self.registry.store.as_reported.output_policy if self.registry.store.as_reported
                else "vas-b02-joint-reported-v1" if getattr(self.registry.store,"joint_reported",None) else POLICY_VERSION),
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
