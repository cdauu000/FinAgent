"""Lock and replay a synthetic-only, 12-question planner comparison."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
import json
import re
import sys

from evidence_runs import new_run,save
from finagent.agent_core import LocalAgent
from finagent.agent_tools import TOOLS,financial_change_objectives,intent,period_for,requirements
from finagent.contracts.agent import AgentRequest,Selection
from finagent.contracts.base import ContractError
from finagent.contracts.context import StockPeriod
from finagent.contracts.execution import require_current_authorization
from finagent.evidence_retrieval import EvidenceIndex
from finagent.gateway import LocalIntentPlanner,LocalIntentReply
from finagent.local_store import digest,read_bounded,safe_path,strict_json
from finagent.table_structure import folded
from sprint_planner_cases import ALTERNATIVES,CASES,CONCEPTS,LATEST,PAIR

ROOT=Path(__file__).resolve().parents[1]
RUNS=ROOT/"artifacts/m7/runs"
LETTERS="ABCD"
COMMANDS=dict(compare_periods="compare",compute_trend="trend",compute_ratios="ratio",get_statement="fact")
GROUNDED={
    "Operating":r"\b(?:DONG TIEN HOAT DONG|TIEN TU VAN HANH)\b",
    "Revenue":r"\bDOANH THU\b","Pretax":r"\b(?:LAI |LOI NHUAN )?TRUOC THUE\b",
    "NetProfit":r"\bSAU THUE\b","net_margin":r"\bBIEN (?:LOI NHUAN RONG|SAU THUE)\b",
    "gross_margin":r"\bBIEN (?:GOP|LOI NHUAN GOP)\b","current_ratio":r"\b(?:THANH TOAN HIEN HANH|TY SO HIEN HANH)\b",
    "debt_ratio":r"\bTY LE NO\b",
}


def load_file(run,name,limit=220_000):
    path=safe_path(RUNS,run+"/"+name,must_exist=True)
    raw=read_bounded(path,limit,expected_root=RUNS)
    return json.loads(raw),digest(raw)


def prepare():
    run=new_run(ROOT,"m7")
    oracle={}
    requests=[]
    for number,(key,question,descriptions,expected) in enumerate(CASES):
        oracle[key]=expected
        options=[(descriptions[0],expected),*zip(descriptions[1:],ALTERNATIVES[key],strict=False)]
        if not expected:
            options=[(description,plan) for description,plan in zip(descriptions,ALTERNATIVES[key],strict=True)]
        options.append(("Hỏi lại",()))
        if len(options)!=4 or len({plan for _,plan in options})!=4:
            raise ValueError("Unique closed candidates required")
        options=options[number%4:]+options[:number%4]
        for variant,menu in enumerate((options,options[::-1])):
            labels={label:plan for label,(_,plan) in zip(LETTERS,menu,strict=True)}
            codes="; ".join(f"{label}: {words}" for label,(words,_) in zip(LETTERS,menu,strict=True))
            prompt=f"<|im_start|>user\n{question}\n{codes}. Chọn mã.<|im_end|>\n<|im_start|>assistant\n"
            # Same schema and typed candidate plans for both prospective comparators.
            remote=dict(question=question,scope="authored synthetic planning exercise",candidates=labels,
                response_schema=dict(type="object",properties={"plan":{"type":"string","enum":list(LETTERS)}},
                                     required=["plan"],additionalProperties=False))
            if len(json.dumps(remote,ensure_ascii=False).encode())>1640:
                raise ValueError("Unexpected payload bytes")
            requests.append(dict(id=key,variant=variant,question=question,labels=labels,prompt=prompt,remote=remote))
    save(run,"PLANNER_DEV_ORACLE.json",dict(development_only=True,questions=oracle,requirements=CONCEPTS))
    oracle_bytes=(run/"PLANNER_DEV_ORACLE.json").read_bytes()
    save(run,"PLANNER_OFFLINE_PACKET.json",dict(oracle_sha256=digest(oracle_bytes),requests=requests,
        max_requests=24,max_input_tokens=512,max_output_tokens=256,retry=0,provider_api_called=False))
    print(run.name,digest((run/"PLANNER_OFFLINE_PACKET.json").read_bytes()))


def actions(value):
    return None if value is None else tuple(tuple(step) for step in value)


def decode_choice(raw,labels):
    payload=strict_json(raw,1024)
    if not isinstance(payload,dict) or set(payload)!={"plan"} or type(payload["plan"]) is not str or payload["plan"] not in labels:
        raise ValueError("Invalid closed planner response")
    return actions(labels[payload["plan"]])


def prepare_providers(packet_run):
    packet,pin=load_file(packet_run,"PLANNER_OFFLINE_PACKET.json")
    local={key:(question,(expected,*ALTERNATIVES[key],())) for key,question,_,expected in CASES}
    packets={"groq":[],"gemini":[]}
    controls=Counter()
    if len(packet["requests"])!=24 or len({(row["id"],row["variant"]) for row in packet["requests"]})!=24:
        raise ValueError("Wrong request population")
    for row in packet["requests"]:
        question,allowed=local[row["id"]]
        labels=row["labels"]
        scope=row["remote"]
        if (row["question"]!=question or set(labels)!=set(LETTERS) or
                {actions(plan) for plan in labels.values()}!=set(allowed) or row["variant"] not in (0,1)):
            raise ValueError("Unexpected content in synthetic-only packet")
        schema=scope["response_schema"]
        expected_schema=dict(type="object",properties={"plan":{"type":"string","enum":list(LETTERS)}},
                             required=["plan"],additionalProperties=False)
        if schema!=expected_schema:
            raise ValueError("Unapproved provider response schema")
        text=json.dumps(dict(task="Choose a plan or clarification for this synthetic exercise",
            question=question,plans=labels),ensure_ascii=False,separators=(",",":"))
        if len(text.encode())>512:
            raise ValueError("Synthetic prompt byte limit")
        groq=dict(model="openai/gpt-oss-20b",messages=[dict(role="user",content=text)],max_completion_tokens=256,
            stream=False,response_format=dict(type="json_schema",json_schema=dict(name="financial_plan",strict=True,schema=schema)))
        gemini=dict(contents=[dict(role="user",parts=[dict(text=text)])],generationConfig=dict(
            maxOutputTokens=256,responseMimeType="application/json",responseJsonSchema=schema))
        packets["groq"].append(dict(case=row["id"],variant=row["variant"],body=groq))
        packets["gemini"].append(dict(case=row["id"],variant=row["variant"],body=gemini))
        for label in LETTERS:
            assert decode_choice(json.dumps({"plan":label}).encode(),labels)==actions(labels[label])
            controls["valid_choice"]+=1
        for invalid in (b'{"plan":"Z"}',b'{"plan":"A","amount":"100"}',b'{"plan":"A","plan":"B"}',b'{"plan":3}'):
            try:
                decode_choice(invalid,labels)
            except (ValueError,ContractError):
                controls["invalid_choice_rejected"]+=1
            else:
                raise ValueError("Unbounded model response accepted")
    run=new_run(ROOT,"m7")
    endpoints=dict(groq="https://api.groq.com/openai/v1/chat/completions",
        gemini="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
    for name,requests in packets.items():
        save(run,name.upper()+"_OFFLINE_PACKET.json",dict(endpoint=endpoints[name],requests=requests,parent_sha256=pin,
            parent_oracle_sha256=packet["oracle_sha256"],max_input_tokens_for_activation=512,retries=0,
            credentials_loaded=False,http_requests=0,status="EXACT_OWNER_AUTHORIZATION_REQUIRED"))
    save(run,"OFFLINE_PROVIDER_CHECKS.json",dict(controls=controls,count_per_alternative=24,synthetic_only=True,
        endpoints=endpoints,http_requests=0,provider_token_counts_measured=False,provider_data_controls_verified=False))
    print(run.name,json.dumps(controls))


def deterministic(question):
    text=folded(question)
    if "CHUA CHON KY" in text or "CHUA RO CHI TIEU" in text:
        return ()
    known=[(tool,target) for tool,target in intent(question) if tool in COMMANDS]
    if not known:
        known=[(tool,target) for tool,target,_,_ in financial_change_objectives(question)]
    return tuple((tool,target,LATEST if tool=="get_statement" else PAIR) for tool,target in known)


def response_events(report,requests):
    expected={(row["variant"],row["id"]):row for row in requests}
    output={}
    if not report["attempt_removed"] or not report["profile_storage_removed"]:
        raise ValueError("Worker cleanup unverified")
    for session in report["sessions"]:
        proof=session["proof"]
        if proof["active_processes"] or not proof["identity"]["appcontainer"]:
            raise ValueError("Worker boundary unverified")
        committed={}
        emitted={}
        closed=False
        prefill=set()
        for event in session["events"]:
            key=event.get("id")
            if event["kind"]=="prefill_start":
                prefill.add(key)
            elif event["kind"]=="result":
                row=expected[session["order"],key]
                if event["tool"]!=row["labels"][event["label"]] or event["kv_after_clear"]!=-1:
                    raise ValueError("Unbound model result")
                emitted[key]=event
            elif event["kind"]=="committed":
                value=emitted[key]
                if event["label"]!=value["label"]:
                    raise ValueError("Unbound request commit")
                committed[key]=value
            elif event["kind"]=="closed":
                closed=event["grants_revoked"] and event["kv"]==-1
        timed=proof["trigger"]=="TIMED_OUT"
        for key in session["expected"]:
            event=committed.get(key)
            stage=("TIMEOUT_SHUTDOWN" if timed and closed else "COMMITTED_BEFORE_TIMEOUT" if timed and event else
                   "TIMEOUT_INFERENCE" if timed and key in prefill else "TIMEOUT_BEFORE_INFERENCE" if timed else
                   "COMMITTED" if event and proof["exit_code"]==0 else "WORKER_FAILED")
            output[session["order"],key]=dict(raw=actions(event["tool"]) if event else None,status=stage,
                inference_ms=event["prefill_and_choice_ms"] if event else None,
                emitted_uncommitted=key in emitted and key not in committed)
    return output


def hybrid(ctx,auth,question,base,model):
    if model is None or model==base:
        return base,"DETERMINISTIC" if model is None else "AGREES"
    require_current_authorization(ctx,LocalIntentPlanner.RESOURCE,"plan",auth)
    label=folded(question)
    # Independent local grounding. Proposed tools have no authority to add claims
    # for unmentioned concepts or widen the period supplied by the question.
    if "CHUA CHON KY" in label or "CHUA RO CHI TIEU" in label:
        return (),"PERIOD_OR_CONCEPT_MISSING"
    grounded={target for target,pattern in GROUNDED.items() if re.search(pattern,label)}
    if "net_margin" in grounded:
        grounded.discard("NetProfit")
    if "THANH PHAN TOAN HOC" in label and "gross_margin" in grounded:
        grounded.update(("gross_margin_numerator_effect","gross_margin_denominator_effect"))
    window=LATEST if "CHI MOT KY" in label else PAIR
    expected_tool=({"get_statement"} if window==LATEST else {"compare_periods","compute_trend"})
    candidate=set(model)
    if ({target for _,target,_ in candidate}!=grounded or not grounded
            or any(tool not in expected_tool or period!=window or tool not in TOOLS or not TOOLS[tool].enabled
                   for tool,_,period in candidate) or len(candidate)!=len(model)
            or any(tool!="compute_trend" for tool,target,_ in candidate if target in {"net_margin","current_ratio","debt_ratio"})
            or any(tool!="compare_periods" for tool,target,_ in candidate
                   if window==PAIR and target in {"Pretax","NetProfit","Operating","Revenue"})):
        return base,"PROPOSAL_NOT_GROUNDED"
    LocalIntentReply.model_validate({"actions":tuple(dict(tool=tool,target=target) for tool,target,_ in model)})
    require_current_authorization(ctx,LocalIntentPlanner.RESOURCE,"plan",auth)
    return model,"GROUNDED_MODEL_REPAIR"


def classify(proposal,expected):
    actual=set(proposal or ())
    required=set(expected)
    missing=required-actual
    extra=actual-required
    return dict(exact=proposal is not None and actual==required,
        semantic=proposal is not None and {a[1] for a in actual}=={a[1] for a in required},
        missing=sorted(missing),unnecessary=sorted(extra),
        wrong_tool=sorted(a for a in extra if any(a[1]==b[1] and a[0]!=b[0] for b in missing)),
        wrong_argument=sorted(a for a in extra if any(a[1]==b[1] and a[2]!=b[2] for b in missing)))


def compare(packet_run,warm_run):
    packet,packet_sha=load_file(packet_run,"PLANNER_OFFLINE_PACKET.json")
    oracle,oracle_sha=load_file(packet_run,"PLANNER_DEV_ORACLE.json")
    if oracle_sha!=packet["oracle_sha256"] or len(oracle["questions"])!=12:
        raise ValueError("Unpinned oracle")
    warm,warm_sha=load_file(warm_run,"WARM_PLANNER_EXECUTION.json",1_000_000)
    if warm["packet_sha256"]!=packet_sha or warm["packet_run"]!=packet_run:
        raise ValueError("Unbound warm execution")
    observed=response_events(warm,packet["requests"])
    sys.path.insert(0,str(ROOT/"tests"))
    from financial_fixtures import SPRINT_NOTE,SPRINT_PAGES
    from test_financial_analytics import CLOSE,FLOW24,FLOW25,availability,committed_report

    run=new_run(ROOT,"m7")
    results=[]
    deliveries={}
    with TemporaryDirectory(prefix="sprint-planner-",dir=ROOT/"cache/test-temp") as directory:
        store,ctx,parent,auth=committed_report(Path(directory),pages=SPRINT_PAGES,note=SPRINT_NOTE)
        ref=store.publish(ctx,parent.job_id,0,"sprint-planner")
        index=EvidenceIndex(store)
        index.apply(ctx,ref)
        agent=LocalAgent(store,index,[availability(ref)])
        auth.grant(ctx,LocalIntentPlanner.RESOURCE,"plan")
        flow=tuple(p.model_copy(update={"period_type":"other"}) for p in (FLOW24,FLOW25))
        stock=(StockPeriod(as_of=FLOW24.end,fiscal_year=2024),CLOSE)
        selections={key:Selection(entity="Example",scope="separate",cutoff=availability(ref).published,
            periods=periods[-1:] if key[1]==LATEST else periods) for key,periods in
            ((("flow",PAIR),flow),(("stock",PAIR),stock),(("flow",LATEST),flow),(("stock",LATEST),stock))}

        def interval(period):
            return (period.kind,period.fiscal_year,period.as_of.isoformat()) if period.kind=="stock" else (
                period.kind,period.fiscal_year,period.start.isoformat(),period.end.isoformat(),period.period_type)

        def execute(plan):
            if plan in deliveries:
                return deliveries[plan]
            began=perf_counter()
            if not plan:
                selected=selections["flow",PAIR].model_copy(update={"periods":()})
                delivery,trace=agent.execute(ctx,AgentRequest(question="periods",selection=selected))
                deps=set()
            else:
                types={(("flow" if period_for(target,flow) else "stock"),window) for _,target,window in plan}
                if len(types)!=1:
                    raise ContractError("PLANNER_MIXED_WINDOWS")
                selected=selections[next(iter(types))]
                deps={(req.concept,interval(req.period)) for tool,target,_ in plan
                      for req in requirements(tool,target,selected)}
                question=", ".join(f"{COMMANDS[tool]} {target}" for tool,target,_ in plan)
                delivery,trace=agent.execute(ctx,AgentRequest(question=question,selection=selected))
            if agent.verifier.deliver(ctx,delivery.receipt,selected)!=delivery:
                raise ValueError("Receipt mismatch")
            answer=json.loads(delivery.artifact)
            verified={row["target"] for row in answer["outcomes"] if row["verdict"]!="ABSTAIN"}
            record=dict(receipt=delivery.receipt,answer=answer,trace=trace,verified_targets=sorted(verified),
                dependencies=sorted(deps),execution_ms=1000*(perf_counter()-began))
            deliveries[plan]=record
            return record

        for row in packet["requests"]:
            key,order,question=row["id"],row["variant"],row["question"]
            expected=actions(oracle["questions"][key])
            required={(concept,interval(period)) for _,target,window in expected
                      for concept in oracle["requirements"][target]
                      for period in selections["stock" if target in ("current_ratio","debt_ratio") else "flow",window].periods}
            started=perf_counter()
            base=deterministic(question)
            base_ms=1000*(perf_counter()-started)
            model=observed[order,key]
            mixed,decision=hybrid(ctx,auth,question,base,model["raw"])
            for mode,plan in (("deterministic",base),("llm_only",model["raw"]),("hybrid",mixed)):
                compiled=None if plan is None else execute(plan)
                fields=classify(plan,expected)
                objective_targets={target for _,target,_ in expected}
                supplied=set(compiled["verified_targets"]) if compiled else set()
                verified=bool(compiled and fields["exact"] and supplied==objective_targets and
                    (supplied or compiled["answer"]["status"]=="CLARIFICATION"))
                results.append(dict(case=key,variant=order,mode=mode,plan=plan,
                    **fields,exact_dependencies=compiled is not None and {tuple(r) for r in compiled["dependencies"]}==required,
                    unsupported_for_question=sorted(supplied-objective_targets),verified_delivery=verified,
                    planner_ms=base_ms if mode=="deterministic" else model["inference_ms"],
                    recovery="MODEL_REPAIRED" if mode=="hybrid" and decision=="GROUNDED_MODEL_REPAIR" and
                        not classify(base,expected)["exact"] and verified else decision if mode=="hybrid" else None,
                    model_status=model["status"],result=compiled))
        auth.revoke(ctx,LocalIntentPlanner.RESOURCE,"plan")
    summary={}
    for mode in ("deterministic","llm_only","hybrid"):
        selected=[row for row in results if row["mode"]==mode]
        pairs=[[row for row in selected if row["case"]==key] for key in oracle["questions"]]
        times=[row["planner_ms"] for row in selected if row["planner_ms"] is not None]
        summary[mode]=dict(questions=len(pairs),both_variants_exact=sum(all(row["exact"] for row in pair) for pair in pairs),
            semantic_variants=sum(row["semantic"] for row in selected),exact_plan_variants=sum(row["exact"] for row in selected),
            exact_dependency_variants=sum(row["exact_dependencies"] for row in selected),
            both_variants_verified=sum(all(row["verified_delivery"] for row in pair) for pair in pairs),
            model_repaired=sorted({row["case"] for row in selected if row["recovery"]=="MODEL_REPAIRED"}),
            missing_tools=sum(len(row["missing"]) for row in selected),unnecessary_tools=sum(len(row["unnecessary"]) for row in selected),
            wrong_tools=sum(len(row["wrong_tool"]) for row in selected),wrong_arguments=sum(len(row["wrong_argument"]) for row in selected),
            unsupported_for_question=sum(len(row["unsupported_for_question"]) for row in selected),
            median_planner_ms=median(times) if times else None)
    save(run,"PLANNER_SPRINT_COMPARISON.json",dict(packet_sha256=packet_sha,oracle_sha256=oracle_sha,warm_sha256=warm_sha,
        runtime_status=Counter(row["status"] for row in observed.values()),
        peak_tree_rss=max(s["proof"]["sampled_peak_tree_rss_bytes"] or 0 for s in warm["sessions"]),
        peak_job_commit=max(s["proof"]["peak_job_committed_bytes"] for s in warm["sessions"]),
        summary=summary,raw_decisions={f"{variant}-{key}":row for (variant,key),row in observed.items()},results=results,
        benchmark="12 authored questions under two representations; verified tool executions cached by exact plan"))
    print(run.name,json.dumps(summary,ensure_ascii=True))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--prepare",action="store_true")
    parser.add_argument("--compare",nargs=2,metavar=("PACKET_RUN","WARM_RUN"))
    parser.add_argument("--providers",metavar="PACKET_RUN")
    args=parser.parse_args()
    if sum(map(bool,(args.prepare,args.compare,args.providers)))!=1:
        parser.error("choose one mode")
    if args.prepare:
        prepare()
    elif args.compare:
        compare(*args.compare)
    else:
        prepare_providers(args.providers)
