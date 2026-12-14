"""Evaluate original-question delivery and a selective model policy on unseen synthetic DEV cases."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

from evidence_runs import new_run,save
from finagent.agent_core import LocalAgent
from finagent.agent_tools import requirements
from finagent.contracts.agent import AgentRequest,PlanStep,Selection
from finagent.contracts.base import ContractError
from finagent.contracts.context import StockPeriod
from finagent.evidence_retrieval import EvidenceIndex
from finagent.local_store import digest
from profile_sprint_planner import LETTERS,LATEST,PAIR,ROOT,load_file,response_events


OCF=("get_statement","Operating",LATEST)
REVENUE=("get_statement","Revenue",LATEST)
OCF_TREND=("compare_periods","Operating",PAIR)
DEBT=("compute_trend","debt_ratio",PAIR)
QUICK=("compute_trend","quick_ratio",PAIR)
NET=("get_statement","NetProfit",LATEST)
CASES=(
    ("cash-current","What was operating cash flow during FY2025?", "latest",(OCF,),("Operating",),"VERIFIED_FULL_ANSWER",
     (("OCF FY2025",(OCF,)),("Revenue",(REVENUE,)),("OCF trend",(OCF_TREND,)),("Clarify",()))),
    ("cash-trend","Dòng tiền hoạt động kinh doanh thay đổi qua hai kỳ thế nào?", "flow",(OCF_TREND,),("Operating",),"VERIFIED_FULL_ANSWER",
     (("OCF trend",(OCF_TREND,)),("OCF one year",(OCF,)),("Revenue",(REVENUE,)),("Clarify",()))),
    ("two-facts","Please show Revenue and provide operating cash flow.", "latest",
     (REVENUE,OCF),("Revenue","Operating"),"VERIFIED_FULL_ANSWER",
     (("Revenue and OCF",(REVENUE,OCF)),("Revenue",(REVENUE,)),("OCF",(OCF,)),("Clarify",()))),
    ("ambiguous-profit","Did profit improve?", "flow",(),(),"CLARIFICATION",
     (("Gross margin trend",(("compute_trend","gross_margin",PAIR),)),("Net profit",(NET,)),("OCF",(OCF_TREND,)),("Clarify",()))),
    ("wrong-window","Show Revenue in FY2023.", "latest",(),(),"CLARIFICATION",
     (("Revenue FY2025",(REVENUE,)),("Revenue FY2023",(("get_statement","Revenue","FY2023"),)),
      ("Net profit FY2025",(NET,)),("Clarify",()))),
    ("missing-input","Trend quick_ratio and trend debt_ratio.", "stock",(QUICK,DEBT),("debt_ratio",),"VERIFIED_PARTIAL_ANSWER",
     (("Both trends",(QUICK,DEBT)),("Debt only",(DEBT,)),("Quick only",(QUICK,)),("Clarify",()))),
)


def prepare():
    run=new_run(ROOT,"m7")
    oracle={key:dict(expected=expected,targets=targets,status=status,selection=selection)
            for key,_,selection,expected,targets,status,_ in CASES}
    requests=[]
    for index,(key,question,_,_,_,_,menu) in enumerate(CASES):
        menu=menu[index%4:]+menu[:index%4]
        for variant,choice in enumerate((menu,menu[::-1])):
            labels={label:plan for label,(_,plan) in zip(LETTERS,choice,strict=True)}
            options="; ".join(f"{label}: {text}" for label,(text,_) in zip(LETTERS,choice,strict=True))
            requests.append(dict(id=key,variant=variant,question=question,labels=labels,
                prompt=f"<|im_start|>user\n{question}\n{options}. Choose code.<|im_end|>\n<|im_start|>assistant\n"))
    save(run,"QUESTION_ALIGNMENT_ORACLE.json",oracle)
    save(run,"PLANNER_OFFLINE_PACKET.json",dict(requests=requests,oracle_sha256=digest((run/"QUESTION_ALIGNMENT_ORACLE.json").read_bytes())))
    print(run.name,digest((run/"PLANNER_OFFLINE_PACKET.json").read_bytes()))


def evaluate(packet_run,warm_run):
    packet,pin=load_file(packet_run,"PLANNER_OFFLINE_PACKET.json")
    oracle,oracle_pin=load_file(packet_run,"QUESTION_ALIGNMENT_ORACLE.json")
    warm,warm_pin=load_file(warm_run,"WARM_PLANNER_EXECUTION.json",1_000_000)
    if oracle_pin!=packet["oracle_sha256"] or warm["packet_sha256"]!=pin or warm["packet_run"]!=packet_run:
        raise ValueError("Evidence packet mismatch")
    readings=response_events(warm,packet["requests"])
    sys.path.insert(0,str(ROOT/"tests"))
    from financial_fixtures import SPRINT_PAGES
    from test_financial_analytics import FLOW24,FLOW25,CLOSE,availability,committed_report

    results=[]
    with TemporaryDirectory(prefix="alignment-eval-",dir=ROOT/"cache/test-temp") as directory:
        store,ctx,parent,_=committed_report(Path(directory),pages=SPRINT_PAGES)
        ref=store.publish(ctx,parent.job_id,0,"alignment-replay")
        index=EvidenceIndex(store)
        index.apply(ctx,ref)
        agent=LocalAgent(store,index,[availability(ref)])
        flow=tuple(p.model_copy(update={"period_type":"other"}) for p in (FLOW24,FLOW25))
        stock=(StockPeriod(as_of=FLOW24.end,fiscal_year=2024),CLOSE)
        for row in packet["requests"]:
            key,variant=row["id"],row["variant"]
            rule=oracle[key]
            periods={"latest":flow[-1:],"flow":flow,"stock":stock}[rule["selection"]]
            selection=Selection(entity="Example",scope="separate",periods=periods,cutoff=availability(ref).published)
            request=AgentRequest(question=row["question"],selection=selection)
            def execute(steps=None):
                result,trace=agent.answer_financial_question(ctx,request,proposal=steps)
                proof=agent.verifier.deliver(ctx,result.receipt,selection,expected_request=request)
                if proof!=result:
                    raise ValueError("Receipt mismatch")
                return dict(receipt=proof.receipt,answer=json.loads(proof.artifact),trace=trace)
            baseline=execute()
            raw=readings[variant,key]
            model=None
            blocked=None
            if raw["raw"] is not None:
                steps=[]
                for index,(tool,target,window) in enumerate(raw["raw"]):
                    if window!=(LATEST if len(periods)==1 else PAIR):
                        blocked="MODEL_PERIOD_ARGUMENT"
                        break
                    steps.append(PlanStep(step=f"model-{index}",tool=tool,targets=(target,),essential=requirements(tool,target,selection)))
                if blocked is None:
                    try:
                        model=execute(tuple(steps))
                    except ContractError as error:
                        blocked=error.code
            selective=baseline["answer"]["status"]!="VERIFIED_FULL_ANSWER"
            hybrid=model if selective and model and model["answer"]["status"]=="VERIFIED_FULL_ANSWER" else baseline
            for strategy,outcome in (("deterministic",baseline),("model_only",model),("selective",hybrid)):
                answer=outcome["answer"] if outcome else {}
                targets=sorted(row["target"] for row in answer.get("branches",()) if row["status"]!="INSUFFICIENT_EVIDENCE")
                exact=answer.get("status")==rule["status"] and targets==sorted(rule["targets"])
                if exact:
                    classification=answer["status"]
                elif strategy=="model_only" and not outcome and raw["raw"] is None:
                    classification="EXECUTION_FAILURE"
                else:
                    classification="INCORRECT_OR_INCOMPLETE_ANSWER"
                results.append(dict(case=key,variant=variant,strategy=strategy,model_used=strategy=="model_only" or (
                    strategy=="selective" and selective),raw=raw,proposal_failure=blocked,result=outcome,
                    classification=classification,exact_status=exact))
    run=new_run(ROOT,"m7")
    summary={mode:dict(verified_both=sum(all(r["exact_status"] for r in results if r["strategy"]==mode and r["case"]==case)
                        for case in oracle),model_opportunities=sum(r["model_used"] for r in results if r["strategy"]==mode))
             for mode in ("deterministic","model_only","selective")}
    save(run,"SELECTIVE_ALIGNMENT_EXPERIMENT.json",dict(summary=summary,results=results,packet_sha256=pin,
        oracle_sha256=oracle_pin,warm_sha256=warm_pin,method="Shadow measurement: execute all Qwen inputs once, replay selective gate"))
    print(run.name,json.dumps(summary))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    command=parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--prepare",action="store_true")
    command.add_argument("--evaluate",nargs=2,metavar=("PACKET_RUN","WARM_RUN"))
    args=parser.parse_args()
    prepare() if args.prepare else evaluate(*args.evaluate)
