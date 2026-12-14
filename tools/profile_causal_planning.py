"""Compare two pinned offline models with the same DEV tool and evidence menu."""
from argparse import ArgumentParser
import time

from evidence_runs import new_run, save
from finagent.agent_core import LocalAgent
from finagent.context_recovery import ScopedContextRecovery
from finagent.contracts.execution import Deadline, ExecutionContext
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import bm25
from finagent.local_store import ControlledAuthorizer, digest
from profile_agentic_rag import SOURCES
from profile_b01_cells import load_run
from profile_narrative_topics import topic_questions
from profile_public_ocr import ROOT
from run_document_context import note_spans


CASES=(
    ("VNM","Theo thuyết minh, tại sao vốn đầu tư tại Angkormilk sẽ tăng?","C"),
    ("VNM","Vì sao doanh thu thuần giảm trong FY2025?","0"),
    ("FPT","Thuyết minh cho biết niên độ kế toán kéo dài từ ngày nào?","P"),
    ("VNM","Theo báo cáo, vì sao tiền cuối kỳ tăng?","0"),
)
EXPECTED={"C":"VERIFIED_SOURCE_STATED_CAUSE","P":"VERIFIED_DOCUMENT_METADATA"}


def evaluate(model):
    run=new_run(ROOT,"m7")
    auth=ControlledAuthorizer()
    sources={}
    menus={}
    for alias,query,_ in CASES:
        if alias not in sources:
            issuer,pins=SOURCES[alias]
            source=SourceRef.model_validate(load_run(*pins[0])["source"])
            sources[alias]=source,issuer,pins
        source,issuer,pins=sources[alias]
        ctx,grants=authorize(auth,run,source)
        try:
            spans=tuple(note_spans(pins,source,issuer,"consolidated",causal=True))
            docs=[dict(id=s.region.region_id.root,snapshot=source.sha256,lexical=s.text,span=s) for s in spans]
            menus[query]=tuple(row["span"] for row in bm25(docs,query,fold_accents=True)[:2])
        finally:
            revoke(auth,ctx,grants)
    snippets={query:[s.text.replace("<|","< |").replace("|>","| >")[:380] for s in spans]
              for query,spans in menus.items()}
    calls=topic_questions(run,probe_cases=[(query,None) for _,query,_ in CASES],probe_mode="typed-cause-or-period",
        candidates=snippets,model_key=model,tool_choices=True)
    results=[]
    for (alias,query,expected),call in zip(CASES,calls,strict=True):
        source,issuer,pins=sources[alias]
        ctx,grants=authorize(auth,run,source)
        def complete(_ctx,_field):
            return tuple(note_spans(pins,source,issuer,"consolidated",causal=True))
        try:
            selected=tuple(menus[query][index-1] for index in call["selected"])
            shortlist=lambda *_:menus[query]
            bounded=ScopedContextRecovery(source,alias,"consolidated",auth,shortlist,expand=complete,verify_lookup=complete)
            requested=f"{alias}: {query}"
            fallback,trace=LocalAgent.answer_evidence_subgoals(ctx,requested,{alias:bounded})
            choice=call["selected_tool"]
            raw=None
            if choice==expected and selected:
                restricted=ScopedContextRecovery(source,alias,"consolidated",auth,lambda *_:selected,verify_lookup=complete)
                raw,_=LocalAgent.answer_evidence_subgoals(ctx,requested,{alias:restricted})
            fallback_status=fallback["subgoals"][0]["status"]
            verified=raw is not None and raw["subgoals"][0]["status"]==EXPECTED.get(expected)
            negative=choice==expected=="0" and fallback_status=="ABSTAIN"
            results.append(dict(alias=alias,query=query,expected_tool=expected,status=call["status"],selected_tool=choice,
                tool_correct=choice==expected,raw_correct=verified or negative,raw_positive_semantic_support=verified,
                raw_outcome=raw,deterministic_outcome=fallback,trace=trace,wall_ms=call["wall_ms"],
                evidence_menu_sha256=[digest(value.encode()) for value in snippets[query]],
                expanded=any(item.get("tool")=="expand_context" for item in trace)))
        finally:
            revoke(auth,ctx,grants)
    save(run,"CAUSAL_PLANNING_PROFILE.json",dict(model=model,results=results,
        all_requested_subgoals_verified=all(row["raw_positive_semantic_support"] for row in results),
        grants_revoked=not auth.grants,financial_admission=False))
    print(run.relative_to(ROOT),flush=True)


def authorize(auth,run,source):
    ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="cause-"+run.name[-12:],
        semantic_policy="public-native-development",authorizer_ref="owner-core-development-2026-12-05",source_tier="public",
        deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+15_000))
    grants=tuple((source.source_id.root,operation) for operation in ("read","review"))
    for source_id,operation in grants:
        auth.grant(ctx,source_id,operation)
    return ctx,grants


def revoke(auth,ctx,grants):
    for source_id,operation in grants:
        auth.revoke(ctx,source_id,operation)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("model",choices=("0.5b","0.6b"))
    evaluate(parser.parse_args().model)
