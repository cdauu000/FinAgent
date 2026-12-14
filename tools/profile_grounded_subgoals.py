"""Run typed evidence subgoals on bounded, previously approved DEV OCR checkpoints."""
import argparse
from pathlib import Path
import time

from check_b01_checkpoint import replay
from evidence_runs import new_run, save
from finagent.agent_core import LocalAgent
from finagent.agent_tools import intent_clauses
from finagent.context_recovery import ContextSpan, QUERIES, ScopedContextRecovery, required_context_evidence
from finagent.contracts.base import ContractError
from finagent.contracts.execution import Deadline, ExecutionContext
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import bm25
from finagent.local_store import ControlledAuthorizer, source_for
from finagent.table_structure import folded, line_region
from profile_b01_cells import load_run
from profile_public_ocr import ROOT, load_source


def build_reader(alias, run_id, pin, auth):
    report=load_run(run_id,pin)
    source=SourceRef.model_validate(report["source"])
    if (source.tenant_id.root!="public-dev-vn" or not report["attempt_removed"] or not report["source_grants_revoked"]
            or source_for(load_source(report["source_path"],source.sha256,8_000_000),source.tenant_id)!=source):
        raise ContractError("CONTEXT_CHECKPOINT_SCOPE")

    def full_scan(_ctx,objective):
        for page in (report,*report["related_pages"]):
            item,(lines,_,_)=replay(page,Path(report["local_checkpoint_packet"]),source)
            texts=[" ".join(word[0] for word in line) for line in lines]
            heading=next((line for line in texts[:12] if "BAO CAO LUU CHUYEN TIEN TE HOP NHAT" in folded(line)),None)
            if objective=="closing_cash_formula" and heading is None:
                continue
            if objective=="period" and "THUYET MINH BAO CAO TAI CHINH HOP NHAT" not in folded(" ".join(texts[:12])):
                continue
            for index,(line,text) in enumerate(zip(lines,texts,strict=True)):
                if line and text.strip():
                    yield ContextSpan(text,line_region(item.region,[w[1] for w in line],f"subgoal-line-{index}"),
                        "statement" if heading else "document",heading=heading or "")

    def shortlist(ctx,objective):
        documents=[dict(id=span.region.region_id.root,snapshot=source.sha256,lexical=span.text,span=span)
                   for span in full_scan(ctx,objective)]
        return [row["span"] for row in bm25(documents,QUERIES[objective],fold_accents=True)[:3]]

    return ScopedContextRecovery(source,alias,"consolidated",auth,shortlist,expand=full_scan,verify_lookup=full_scan)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",nargs=3,action="append",required=True,metavar=("ALIAS","RUN","SHA256"))
    parser.add_argument("--question",action="append",required=True)
    parser.add_argument("--model",action="store_true")
    args=parser.parse_args()
    if not 1<=len(args.source)<=3 or not 1<=len(args.question)<=6 or len({row[0] for row in args.source})!=len(args.source):
        parser.error("bounded public DEV run")
    run=new_run(ROOT,"m7")
    auth=ControlledAuthorizer()
    readers={alias:build_reader(alias,identifier,pin,auth) for alias,identifier,pin in args.source}
    cases=[]
    probes={}
    for i,question in enumerate(args.question):
        ctx=ExecutionContext(tenant_id="public-dev-vn",principal_id="owner-dev-operator",
            request_id=f"dev-subgoal-{run.name[-12:]}-{i}",semantic_policy="public-native-development",
            authorizer_ref="owner-core-development-2026-12-05",source_tier="public",
            deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+30_000))
        grants={(reader.source.source_id.root,operation) for reader in readers.values() for operation in ("read","review")}
        for source,operation in grants:
            auth.grant(ctx,source,operation)
        started=time.perf_counter()
        try:
            outcome,trace=LocalAgent.answer_evidence_subgoals(ctx,question,readers)
            if args.model:
                for clause in intent_clauses(question):
                    query=" "+folded(clause)+" "
                    matches=[reader for alias,reader in readers.items() if " "+folded(alias)+" " in query]
                    if len(matches)==1:
                        reader=matches[0]
                        field=required_context_evidence(clause)
                        reader.authorize(ctx,"read")
                        reader.authorize(ctx,"review")
                        menu=tuple(reader.lookup(ctx,field)) if field else ()
                        probes[clause]=(reader,field,menu)
        finally:
            for source,operation in grants:
                auth.revoke(ctx,source,operation)
        cases.append(dict(question=question,outcome=outcome,trace=trace,wall_ms=(time.perf_counter()-started)*1000))
    model=[]
    if probes:
        from profile_narrative_topics import topic_questions

        calls=topic_questions(run,probe_cases=[(query,None) for query in probes],probe_mode="typed-subgoal-passages",
            candidates={query:[span.text.replace("<|","< |").replace("|>","| >")[:180] for span in menu]
                        for query,(_,_,menu) in probes.items()})
        ctx=ctx.model_copy(update={"request_id":"candidate-review-"+run.name[-12:],
            "deadline":Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+15_000)})
        for call in calls:
            reader,field,menu=probes[call["query"]]
            selected=tuple(menu[i-1] for i in call["selected"])
            supported=False
            if field and selected:
                source=reader.source.source_id.root
                for op in ("read","review"):
                    auth.grant(ctx,source,op)
                try:
                    restricted=ScopedContextRecovery(reader.source,reader.entity,reader.scope,auth,
                        lambda _ctx,_field:selected,verify_lookup=reader.verify_lookup)
                    result,_=LocalAgent.recover_context(ctx,restricted,(field,),entity=reader.entity,scope=reader.scope)
                    supported=result[field]["status"] in ("VERIFIED_DOCUMENT_METADATA","VERIFIED_PRINTED_FORMULA")
                finally:
                    for op in ("read","review"):
                        auth.revoke(ctx,source,op)
            model.append(dict(query=call["query"],status=call["status"],selected=call["selected"],
                semantic_support=supported,menu_size=len(menu),tool_selection="NOT_RUN"))
    save(run,"GROUNDED_SUBGOAL_REPLAY.json",dict(source_profiles=args.source,cases=cases,
        profile="BOUNDED_DETERMINISTIC_RETRIEVAL_AND_VERIFICATION",raw_model_calls=len(model),model=model,
        financial_admission=False,grants_revoked=not auth.grants))
    print(run.relative_to(ROOT))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
