"""Evaluate deterministic, warm model and hybrid routing against one admitted DEV fixture."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import sys
from time import perf_counter
from tempfile import TemporaryDirectory

from evidence_runs import new_run,save
from finagent.agent_core import LocalAgent
from finagent.context_recovery import ContextSpan,ScopedContextRecovery
from finagent.contracts.agent import AgentRequest,Selection
from finagent.contracts.geometry import RegionRef
from finagent.evidence_retrieval import EvidenceIndex
from finagent.local_store import digest,read_bounded,safe_path
from finagent.table_structure import folded
from profile_warm_planner import CASES


TOOLS={"movement":frozenset({"movement"}),"explanation":frozenset({"explanation"}),
       "both":frozenset({"movement","explanation"}),"abstain":frozenset()}


def deterministic(question):
    label=folded(question)
    narrative=bool(re.search(r"\b(?:THUYET MINH|LY DO|GIAI TRINH)\b",label))
    explicit_periods=len(set(re.findall(r"\bFY(20\d{2})\b",label)))>=2
    if explicit_periods:
        return "both" if narrative else "movement"
    return "explanation" if narrative else "abstain"


def compare(repo,warm_path):
    sys.path.insert(0,str(repo/"tests"))
    from test_financial_analytics import FLOW24,FLOW25,availability,committed_report

    warm_raw=read_bounded(warm_path,200_000,expected_root=repo/"artifacts/m7/runs")
    warm=json.loads(warm_raw)
    if warm["oracle"]!={key:route for key,_,route in CASES} or not warm["attempt_removed"]:
        raise ValueError("Unexpected warm comparison input")
    by_order={order:{} for order in (0,1)}
    for session in warm["sessions"]:
        for event in session["events"]:
            if event["kind"]=="result" and session["proof"]["exit_code"]==0 and session["proof"]["active_processes"]==0:
                by_order[session["order"]][event["id"]]=event
    run=new_run(repo,"m7")
    rows=[]
    cache=repo/"cache/test-temp"
    with TemporaryDirectory(prefix="reasoning-eval-",dir=cache) as directory:
        note="Cost increased because of freight contracts."
        store,ctx,parent,auth=committed_report(Path(directory),note=note)
        ref=store.publish(ctx,parent.job_id,0,"planner-comparison")
        index=EvidenceIndex(store)
        index.apply(ctx,ref)
        agent=LocalAgent(store,index,[availability(ref)])
        selection=Selection(entity="Example",scope="separate",cutoff=availability(ref).published,
            periods=tuple(p.model_copy(update={"period_type":"other"}) for p in (FLOW24,FLOW25)))

        def full_note(current,_objective):
            notes=index.search(current,(ref,),kind="NARRATIVE_OBSERVATION")
            return tuple(ContextSpan(n["text"].removeprefix("Narrative "),RegionRef.model_validate(n["region"]),"document")
                         for n in notes)

        reader=ScopedContextRecovery(ref.source,"Example","separate",auth,lambda *_:(),expand=full_note,verify_lookup=full_note)
        for order,results in by_order.items():
            for key,question,expected in CASES:
                started=perf_counter()
                lexical=deterministic(question)
                deterministic_ms=(perf_counter()-started)*1000
                model=results.get(key)
                proposed=model["tool"] if model else None
                hybrid=proposed if proposed==lexical else lexical
                for mode,route in (("deterministic",lexical),("llm_only",proposed),("hybrid",hybrid)):
                    started=perf_counter()
                    actions=TOOLS.get(route,frozenset())
                    performed=[]
                    outcome=dict(movement=None,narrative=None)
                    if "movement" in actions and len(set(re.findall(r"\bFY(20\d{2})\b",question)))==2:
                        metric="biến động biên lợi nhuận gộp" if "BIEN GOP" in folded(question) else "tăng trưởng doanh thu"
                        delivery,trace=agent.execute(ctx,AgentRequest(question=metric,selection=selection))
                        check=agent.verifier.deliver(ctx,delivery.receipt,selection)
                        if check!=delivery:
                            raise ValueError("Receipt mismatch")
                        row,=json.loads(delivery.artifact)["outcomes"]
                        outcome["movement"]=dict(receipt=delivery.receipt,status=row["verdict"],relation=row.get("relation"),trace=trace)
                        if row.get("relation"):
                            performed.append("movement")
                    if "explanation" in actions:
                        topic="Why cost increased?" if "GIA VON" in folded(question) else "Vì sao biên lợi nhuận gộp thay đổi?"
                        result,trace=LocalAgent.answer_evidence_subgoals(ctx,topic,{"Example":reader})
                        outcome["narrative"]=dict(result=result,trace=trace)
                        if result["status"]=="VERIFIED_COMPLETE":
                            performed.append("explanation")
                    rows.append(dict(order=order,case=key,mode=mode,question=question,route=route,
                        oracle=expected,semantic_correct=route==expected,raw_model=proposed,
                        repaired=mode=="hybrid" and proposed!=lexical,
                        planned_dependencies=sorted(actions),verified_dependencies=sorted(performed),
                        dependency_plan_complete=route is not None and TOOLS[expected]<=actions,
                        supported_delivery=route==expected and set(performed)==TOOLS[expected],
                        correct_abstention=route==expected=="abstain",
                        planner_ms=(deterministic_ms if mode=="deterministic" else
                            model["prefill_and_choice_ms"]+(deterministic_ms if mode=="hybrid" else 0) if model else
                            deterministic_ms if mode=="hybrid" else None),
                        tool_ms=(perf_counter()-started)*1000,outcome=outcome))
    save(run,"PLANNER_AB_COMPARISON.json",dict(warm_sha256=digest(warm_raw),fixture="existing authored format and F.6 closure",
        limitation="Finite plan selection; hybrid only accepts agreement, with no automatic authority for disagreement.",cases=rows))
    print(run.relative_to(repo))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("profile")
    args=parser.parse_args()
    repo=Path(__file__).resolve().parents[1]
    path=safe_path(repo/"artifacts/m7/runs",args.profile+"/WARM_PLANNER_EXECUTION.json",must_exist=True)
    compare(repo,path)
