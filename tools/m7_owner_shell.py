"""Read-only evidence and verified local answers on the pinned authored catalog."""
import json
import sys
import time
import uuid

from pydantic import TypeAdapter, ValidationError

from finagent.agent_core import LocalAgent
from finagent.context_recovery import ContextSpan, ScopedContextRecovery
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.base import ContractError
from finagent.contracts.context import Period
from finagent.evidence_retrieval import EvidenceIndex
from finagent.local_store import digest


SOURCE_MODES = {
    "authored":{"status":"AVAILABLE","scope":"AUTHORED_DEV"},
    "historical":{"status":"UNAVAILABLE","reason":"NO_HISTORICAL_SNAPSHOT_AUTHORIZED_FOR_SHELL"},
    "actual":{"status":"UNAVAILABLE","reason":"NO_ACTUAL_EXECUTION_AUTHORIZED_FOR_SHELL"},
}


def question_context(base):
    deadline=base.deadline.model_copy(update={"monotonic_ms":time.monotonic_ns()//1_000_000+15_000})
    return base.model_copy(update={"request_id":type(base.request_id)("owner-dev-"+uuid.uuid4().hex),"deadline":deadline})


def selections(body,release):
    if body["status"] not in ("VERIFIED","PARTIAL") or body["source"]!=release.snapshot.source.model_dump(mode="json"):
        raise ContractError("CLI_AUTHORED_SNAPSHOT_UNAVAILABLE")
    facts=body["facts"]
    owners={(fact["entity"],fact["context"]["scope"]) for fact in facts}
    if len(owners)!=1:
        raise ContractError("CLI_UNAMBIGUOUS_SELECTION_REQUIRED")
    entity,scope=next(iter(owners))
    adapter=TypeAdapter(Period)
    periods={adapter.validate_json(json.dumps(fact["context"]["period"])) for fact in facts}
    flows=tuple(sorted((p for p in periods if p.kind=="flow"),key=lambda p:(p.end,p.start,p.fiscal_year)))
    stocks=tuple(sorted((p for p in periods if p.kind=="stock"),key=lambda p:(p.as_of,p.fiscal_year)))
    groups={"current":(*stocks[-1:],*flows[-1:]),"flow":flows,"stock":stocks}
    return {name:Selection(entity=entity,scope=scope,periods=values,cutoff=release.published)
            for name,values in groups.items() if values}


def answer(agent,ctx,auth,ref,selection,route,question):
    request=AgentRequest(question=question,selection=selection)
    if route=="question":
        delivery,trace=agent.answer_financial_question(ctx,request)
        verified=agent.verifier.deliver(ctx,delivery.receipt,selection,expected_request=request)
        return output(verified,trace,route,question)

    def read_notes(current,query="",limit=64):
        rows=agent.registry.index.search(current,(ref,),query=query,limit=limit,kind="NARRATIVE_OBSERVATION",
                                         filters={"entity":selection.entity,"scope":selection.scope})
        if len(rows)==64:
            raise ContractError("CONTEXT_RECOVERY_EVIDENCE")
        return tuple(ContextSpan.from_note(row) for row in rows)

    shortlist=lambda current,_:read_notes(current,query=question,limit=4)
    full=lambda current,_:read_notes(current)
    recovery=ScopedContextRecovery(ref.source,selection.entity,selection.scope,auth,shortlist,expand=full,verify_lookup=full)
    action=agent.reason_financial_change if route=="why" else agent.reason_financial_question
    observed,trace=action(ctx,question,selection,recovery)
    receipt=observed.get("receipt")
    verified=agent.verifier.deliver(ctx,receipt,selection) if receipt else None
    if route=="why" and observed.get("narrative",{}).get("claim"):
        recheck_narrative_source(agent,ctx,ref)
    return output(verified,trace,route,question,observed=observed)


def output(delivery,trace,route,question,*,observed=None):
    payload=dict(event="ANSWER",route=route,question=question,trace=trace)
    if observed is not None and route=="why":
        payload["narrative_result"]=observed
    if delivery is None:
        return payload | {"status":observed["status"],"limitation":observed.get("reason",observed.get("missing_dependency")),
                          "verification":None}
    body=json.loads(delivery.artifact)
    payload.update(status=observed["status"] if route=="why" else body["status"],
        verification=verification(delivery,(observed.get("receipt_scope") or "NUMERICAL_ARTIFACT")
                                  if route=="why" else "ANSWER_ARTIFACT"),
        answer=body)
    return payload


def verification(delivery,scope):
    return dict(receipt=delivery.receipt,artifact_sha256=digest(delivery.artifact),scope=scope)


def recheck_narrative_source(agent,ctx,ref):
    store=agent.registry.store
    with store.transaction() as db:
        store.authorize(ctx,ref.source,"review")
        agent.verifier.check_sources(db,ctx,(ref,))


def preview(result):
    body=result.get("answer",{})
    view={key:result[key] for key in ("event","status","route","question","verification")}
    view["plan"]=body.get("executed_actions",())
    view["steps"]=[{key:step[key] for key in ("tool","event","status","reason","targets","quantitative_target",
                                            "quantitative_tool","field","excluded") if key in step}
                   for step in result["trace"]]
    view["findings"]=[]
    for outcome in body.get("outcomes",()):
        item={key:outcome[key] for key in ("target","verdict","reason","missing") if key in outcome}
        if outcome.get("claim"):
            item["value"]={k:outcome["claim"][k] for k in ("value","unit","label","period")}
        if outcome.get("relation"):
            item["movement"]=outcome["relation"]["predicate"]
        view["findings"].append(item)
    sent={item["target"] for item in view["findings"]}
    view["findings"].extend({k:branch[k] for k in ("target","status","reason","missing") if k in branch}
                            for branch in body.get("branches",()) if branch["target"] not in sent)
    view["attributions"]=[{"target":branch["target"],"status":branch["status"],
                           "answer":branch["explanation"].get("answer"),"reason":branch["explanation"].get("reason")}
                          for branch in body.get("branches",()) if branch.get("explanation")]
    if narrative:=result.get("narrative_result"):
        view["narrative"]={key:narrative.get(key) for key in ("narrative_period","missing_dependency","reason")}
        view["narrative"].update({k:v for k,v in narrative.get("narrative",{}).items() if k!="claim"})
    if bridge:=body.get("financial_bridge"):
        view["financial_bridge"]={k:v for k,v in bridge.items() if k not in ("citations","periods")}
    view["limitation"]=body.get("limitation",result.get("limitation"))
    view["evidence_command"]="/evidence"
    return view


def shell(source_mode,open_authored):
    interactive=sys.stdin.isatty()
    sys.stdin.reconfigure(encoding="utf-8",errors="strict")
    sys.stdout.reconfigure(encoding="utf-8")

    def emit(record):
        print(json.dumps(record,ensure_ascii=False,indent=2 if interactive else None),flush=True)

    if source_mode!="authored":
        emit(dict(event="SESSION",mode=source_mode,**SOURCE_MODES[source_mode]))
        return 1
    store,release,base,auth,fixture=open_authored()
    ref=release.snapshot
    options=selections(store.read(base,ref),release)
    active="current"
    agent=LocalAgent(store,EvidenceIndex(store),[release])
    last=None
    last_result=None
    emit(dict(event="SESSION",fixture=fixture,snapshot=ref.sha256,source_sha256=ref.source.sha256,
              modes=SOURCE_MODES,mode="authored",**SOURCE_MODES["authored"],selected=active,
              periods={key:value.model_dump(mode="json") for key,value in options.items()},help="/help"))
    while True:
        if interactive:
            print(f"FinAgent [{active}]> ",end="",file=sys.stderr,flush=True)
        try:
            line=sys.stdin.readline(522)
        except UnicodeDecodeError:
            emit(dict(event="LIMITATION",code="CLI_INPUT_REQUIRES_UTF8"))
            return 2
        if not line:
            return 0
        if len(line)==522 and not line.endswith("\n"):
            emit(dict(event="LIMITATION",code="CLI_QUESTION_LENGTH"))
            return 2
        line=line.strip()
        if not line:
            continue
        command,_,argument=line.partition(" ")
        if line=="/quit":
            return 0
        current=question_context(base)
        try:
            if line=="/help":
                emit(dict(event="HELP",commands=["<question>","/why <one movement question>","/reason <financial comparison or bridge>",
                    "/periods","/use current|flow|stock","/evidence","/verify","/quit"]))
            elif line=="/periods":
                emit(dict(event="PERIODS",selected=active,periods={key:value.model_dump(mode="json") for key,value in options.items()}))
            elif command=="/use":
                if argument not in options:
                    raise ContractError("CLI_PERIOD_SELECTION_UNAVAILABLE")
                active=argument
                emit(dict(event="SELECTION",selected=active,selection=options[active].model_dump(mode="json")))
            elif line=="/verify":
                if last is None:
                    raise ContractError("CLI_NO_LATEST_RECEIPT")
                receipt,selection,scope=last
                reopened=agent.verifier.deliver(current,receipt,selection)
                emit(dict(event="RECEIPT_REVERIFIED",verification=verification(reopened,scope)))
            elif line=="/evidence":
                if last_result is None:
                    raise ContractError("CLI_NO_LATEST_ANSWER")
                if last is not None:
                    receipt,selection,_=last
                    agent.verifier.deliver(current,receipt,selection)
                if last_result.get("narrative_result",{}).get("narrative",{}).get("claim"):
                    recheck_narrative_source(agent,current,ref)
                emit(dict(event="EVIDENCE",response=last_result))
            elif not line.startswith("/") or command in ("/reason","/why"):
                last=None
                last_result=None
                route=command[1:] if line.startswith("/") else "question"
                result=answer(agent,current,auth,ref,options[active],route,argument.strip() if route!="question" else line)
                proof=result["verification"]
                if proof is not None:
                    last=(proof["receipt"],options[active],proof["scope"])
                last_result=result
                emit(preview(result) if interactive else result)
            else:
                raise ContractError("CLI_UNKNOWN_COMMAND")
        except ContractError as error:
            emit(dict(event="LIMITATION",code=error.code))
        except ValidationError:
            emit(dict(event="LIMITATION",code="CLI_QUESTION_INVALID"))
