"""Exercise Agent evidence expansion with one offline static retrieval index."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import time

from evidence_runs import new_run, save
from finagent.agent_core import LocalAgent
from finagent.context_recovery import ScopedContextRecovery, observed_metadata
from finagent.contracts.base import ContractError
from finagent.contracts.execution import Deadline, ExecutionContext, require_current_authorization
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import bm25, fuse_ranks
from finagent.local_store import ControlledAuthorizer, atomic_write, digest, read_bounded, safe_path, strict_json
from profile_b01_cells import load_run
from profile_fpt_narrative import PIN as FPT_PIN, PROFILE as FPT_PROFILE
from profile_public_ocr import ROOT, worker_profile
from profile_semantic_retrieval import stage_bundle
from profile_static_retrieval import MODEL_PINS, REVISION, RUNTIME, WHEEL_PINS
from run_document_context import note_spans


SOURCES = {
    "FPT": ("CONG TY CO PHAN FPT", ((FPT_PROFILE, FPT_PIN),)),
    "VNM": ("CONG TY CO PHAN SUA VIET NAM", (
        ("20261207T182649Z-7bc293795f8a4ceeae9294d7db2aa4ac", "280b21417bf5d895a7bde8f016e830970aec6fb5e10e0137cf26eb45950b2997"),
        ("20261207T130449Z-d96aa9794eda437c880c32a0315dcc1b", "34990834ea0c18852e15381d55f27787532fb69a5b0199f7d1fc5a1b056821c3"),
    )),
    "VNM24": ("CONG TY CO PHAN SUA VIET NAM", (
        ("20261208T005035Z-5b9c61763be64520a16e60f13d43d8f5", "726abe02b543415d919a1301e6f746309a0eccc1b7596caa1c0c9b90d2571b6c"),
    )),
}
CASES = (
    ("FPT", "Niên độ kế toán của tập đoàn bắt đầu và kết thúc khi nào?", "VERIFIED_DOCUMENT_METADATA"),
    ("FPT", "Đơn vị tiền tệ lập báo cáo của tập đoàn là gì?", "ABSTAIN"),
    ("VNM", "Vì sao vốn đầu tư tại Angkormilk sẽ tăng?", "VERIFIED_SOURCE_STATED_CAUSE"),
    ("VNM", "Tai sao von dau tu tai Angkormilk se tang?", "VERIFIED_SOURCE_STATED_CAUSE"),
    ("VNM", "Tại sao vốn đầu tư tại Angkormilk tăng?", "ABSTAIN"),
    ("FPT", "Why did the exchange rate change?", "ABSTAIN"),
    ("VNM", "Ky ke toan nam cua tap doan keo dai tu ngay nao den ngay nao?", "VERIFIED_DOCUMENT_METADATA"),
)
COMPOUND_CASES = (
    ("FPT: Kỳ kế toán năm bắt đầu và kết thúc khi nào?; VNM: Vì sao vốn đầu tư tại Angkormilk sẽ tăng?",
     ("VERIFIED_DOCUMENT_METADATA","VERIFIED_SOURCE_STATED_CAUSE")),
    ("VNM24: Niên độ kế toán kéo dài từ ngày nào đến ngày nào?; VNM: Niên độ kế toán kéo dài từ ngày nào đến ngày nào?",
     ("VERIFIED_DOCUMENT_METADATA","VERIFIED_DOCUMENT_METADATA")),
    ("FPT: Kỳ kế toán năm từ ngày nào đến ngày nào?; VNM: Tại sao vốn đầu tư tại Angkormilk tăng?",
     ("VERIFIED_DOCUMENT_METADATA","ABSTAIN")),
)
MODES=("bm25","dense","hybrid")
REVISION_COMPARISON="Khi đối chiếu hai báo cáo, kỳ kế toán năm có đổi ngày bắt đầu hoặc kết thúc không?"


def reconcile_fiscal_cycle(parts,authorizer):
    """Require both authorized revisions before making a fiscal-cycle comparison."""
    if len(parts)!=2 or len({source.sha256 for source,_,_ in parts})!=2:
        raise ContractError("COMPOUND_SOURCE_SCOPE")
    facts=[]
    for source,ctx,result in parts:
        for operation in ("read","review"):
            require_current_authorization(ctx,source.source_id.root,operation,authorizer)
        claim=result.get("claim",{})
        if result.get("status")!="VERIFIED_DOCUMENT_METADATA" or claim.get("field")!="period":
            continue
        expected=source.model_dump(mode="json")
        if claim.get("source")!=expected or claim.get("region",{}).get("page",{}).get("source")!=expected:
            raise ContractError("COMPOUND_SOURCE_SCOPE")
        facts.append(claim)
    if len(facts)!=2:
        return dict(status="INCOMPLETE_EVIDENCE",joint_dependency_coverage=len(facts),citations=[])
    left,right=facts
    if (left["entity"],left["scope"])!=(right["entity"],right["scope"]):
        return dict(status="INCOMPATIBLE_CONTEXT",joint_dependency_coverage=2,citations=[])
    return dict(status="SAME_REPORTED_FISCAL_CYCLE" if left["value"]==right["value"] else
                "DIFFERENT_REPORTED_FISCAL_CYCLE",joint_dependency_coverage=2,
                citations=[claim["region"] for claim in facts],financial_admission=False)


def scoped_clauses(question, scope_keys):
    """A compound request must name a distinct source for every clause."""
    clauses=[]
    for chunk in question.split(";"):
        match=re.fullmatch(r"\s*([A-Z0-9]{1,12})\s*:\s*(.{1,512})",chunk)
        if match is None or match[1] not in scope_keys:
            raise ContractError("COMPOUND_SOURCE_SCOPE")
        clauses.append((match[1],match[2].strip()))
    if not 2<=len(clauses)<=4 or len({key for key,_ in clauses})!=len(clauses):
        raise ContractError("COMPOUND_SOURCE_SCOPE")
    return tuple(clauses)


def main():
    import p0_appcontainer as ac

    parser=ArgumentParser(description=__doc__)
    parser.add_argument("asset_directory")
    args=parser.parse_args()
    asset=safe_path(ROOT,args.asset_directory,must_exist=True).relative_to(ROOT)
    if len(asset.parts)!=2 or asset.parts[0]!="cache":
        raise ContractError("EMBEDDING_ASSET_SCOPE")
    active_sources={}
    corpus=[]
    auth=ControlledAuthorizer()
    for key,(issuer,pins) in SOURCES.items():
        source=SourceRef.model_validate(load_run(*pins[0])["source"])
        if source.tenant_id.root!="public-dev-vn":
            raise ContractError("CONTEXT_CHECKPOINT_SCOPE")
        ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id=f"static-rag-{key}",
            semantic_policy="public-native-development",authorizer_ref="owner-core-development-2026-12-05",source_tier="public",
            deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+45_000))
        for op in ("read","review"):
            auth.grant(ctx,source.source_id.root,op)
        active_sources[key]=(source,ctx)
        for op in ("read","review"):
            require_current_authorization(ctx,source.source_id.root,op,auth)
        scopes=[tuple(note_spans((p,),source,issuer,"consolidated",causal=True)) for p in pins]
        combined=[dict(id=s.region.region_id.root,snapshot=source.sha256,lexical=s.heading+" "+s.text,
                       span=s,source=key,scope=i) for i,spans in enumerate(scopes) for s in spans]
        def corpus_priority(row):
            span=row["span"]
            metadata=any(observed_metadata(field,span,"consolidated") is not None for field in ("period","currency","basis"))
            return not metadata,-len(span.text),row["id"]

        # Keep typed document metadata and longer note passages within the existing index cap.
        corpus.extend(sorted(combined,key=corpus_priority)[:16])
    if not corpus or len({(row["snapshot"],row["id"]) for row in corpus})!=len(corpus):
        raise ContractError("EMBEDDING_RESULT_SCOPE")
    available=[dict(path=(directory/name).as_posix(),size=size,sha256=pin)
        for directory,pins in ((asset,MODEL_PINS),(Path(RUNTIME),WHEEL_PINS)) for name,(size,pin) in pins.items()]
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    cases=list(CASES[:2])
    report=dict(model_revision=REVISION,asset_pins=available,corpus_size=len(corpus),checkpoints=SOURCES,
                candidate_limit=8,cases=[],compound=[],worker=None,admission=False)
    for question,expectations in COMPOUND_CASES:
        clauses=scoped_clauses(question,active_sources)
        first=len(cases)
        cases.extend((key,text,expectation) for (key,text),expectation in zip(clauses,expectations,strict=True))
        report["compound"].append(dict(question=question,indices=list(range(first,len(cases))),expected=expectations))
    # Both dependency hops use the same comparison question and distinct exact revisions.
    second=report["compound"][1]
    second["question"]=REVISION_COMPARISON
    for i in second["indices"]:
        key,_,expectation=cases[i]
        cases[i]=(key,REVISION_COMPARISON,expectation)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    try:
        runtime,work,catalog,models=(root/name for name in ("r","w","c","m"))
        for directory in (work,catalog,models):
            directory.mkdir()
        stage_started=time.perf_counter()
        ac.stage(runtime,native_only=True)
        dependencies=runtime/"embedding_deps"
        dependencies.mkdir()
        stage_bundle(dependencies,models,dict(files=available),ROOT)
        worker=runtime/"profile_static_retrieval.py"
        atomic_write(worker,Path(__file__).with_name(worker.name).read_bytes())
        report["stage_ms"]=(time.perf_counter()-stage_started)*1000
        payload=json.dumps(dict(documents=[row["lexical"] for row in corpus],queries=[q for _,q,_ in cases]),
                           ensure_ascii=False).encode()
        with worker_profile(root,runtime,catalog,work,run,"agentic-rag",report,models=models) as profile:
            embedding_deadline=time.monotonic_ns()//1_000_000+25_000
            for key,(source,ctx) in active_sources.items():
                current=ctx.model_copy(update={"request_id":f"rag-index-{key}","deadline":Deadline(
                    clock_id="host-monotonic",monotonic_ms=embedding_deadline)})
                for op in ("read","review"):
                    require_current_authorization(current,source.source_id.root,op,auth)
            atomic_write(work/"request.json",payload)
            began=time.perf_counter()
            report["worker"]=ac.execute(work,runtime,["-I","-B",str(worker),"--worker",str(work),str(models)],
                profile,25_000,measure_rss=True,deadline_ms=embedding_deadline)
            report["embedding_worker_wall_ms"]=(time.perf_counter()-began)*1000
        if report["worker"]["trigger"] or report["worker"]["exit_code"]!=0 or report["worker"]["active_processes"]!=0:
            raise ContractError(report["worker"]["trigger"] or "EMBEDDING_WORKER_FAILED")
        result=strict_json(read_bounded(work/"dense.json",32_000,expected_root=work),32_000)
        if result["request_sha256"]!=digest(payload) or len(result["ranking"])!=len(cases):
            raise ContractError("EMBEDDING_RESULT_SCOPE")
        report["embedding"]={k:v for k,v in result.items() if k!="ranking"}
        for number,((key,question,expected),ranking) in enumerate(zip(cases,result["ranking"],strict=True),1):
            if sorted(ranking["order"])!=list(range(len(corpus))):
                raise ContractError("EMBEDDING_RESULT_SCOPE")
            source,ctx=active_sources[key]
            issuer,pins=SOURCES[key]
            case=dict(query=question,source=source.model_dump(mode="json"),expected=expected,
                embedding_ms=ranking["query_embedding_ms"],vector_search_ms=ranking["vector_search_ms"],methods={})
            report["cases"].append(case)
            for mode in MODES:
                current=ctx.model_copy(update={"request_id":f"rag-query-{number}-{mode}","deadline":Deadline(clock_id="host-monotonic",
                    monotonic_ms=time.monotonic_ns()//1_000_000+15_000)})
                began=time.perf_counter()
                lexical=bm25(corpus,question,fold_accents=True) if mode!="dense" else []
                lexical_ms=(time.perf_counter()-began)*1000
                dense=[corpus[i] for i in ranking["order"]] if mode!="bm25" else []
                began=time.perf_counter()
                ranked=fuse_ranks(lexical,dense) if mode=="hybrid" else (dense if mode=="dense" else lexical)
                fusion_ms=(time.perf_counter()-began)*1000 if mode=="hybrid" else 0
                def retrieve(_,field):
                    return tuple(row["span"] for row in ranked if row["source"]==key and row["scope"]==0)[:8]

                def expand(_,field):
                    return tuple(row["span"] for row in ranked if row["source"]==key)[:8]

                def verify(_,field):
                    return note_spans(pins,source,issuer,"consolidated",causal=field=="cause")

                recovery=ScopedContextRecovery(source,issuer,"consolidated",auth,retrieve,expand=expand,verify_lookup=verify)
                began=time.perf_counter()
                if question==REVISION_COMPARISON:
                    typed,trace=LocalAgent.recover_context(current,recovery,("period",),entity=issuer,scope="consolidated")
                    observed=typed["period"]
                else:
                    observed,trace=LocalAgent.answer_document_metadata(current,recovery,question,entity=issuer,scope="consolidated")
                agent_ms=(time.perf_counter()-began)*1000
                claim=observed.get("claim",{})
                citation=claim.get("region",{}).get("page",{}).get("source") if claim else None
                if claim and citation!=source.model_dump(mode="json"):
                    raise ContractError("CONTEXT_RECOVERY_SCOPE")
                case["methods"][mode]=dict(result=observed,trace=trace,lexical_ms=lexical_ms,fusion_ms=fusion_ms,
                    agent_ms=agent_ms,verified_citation=citation is not None,
                    expected_verdict=observed["status"]==expected,top5=[dict(source=row["source"],id=row["id"]) for row in ranked[:5]])
        for compound in report["compound"]:
            parts=[report["cases"][i] for i in compound["indices"]]
            if len({part["source"]["sha256"] for part in parts})!=len(parts):
                raise ContractError("COMPOUND_SOURCE_SCOPE")
            compound["methods"]={}
            for mode in MODES:
                retrieved=[part["methods"][mode] for part in parts]
                citations=sum(row["verified_citation"] for row in retrieved)
                claims=[row["result"].get("claim",{}) for row in retrieved if row["verified_citation"]]
                fiscal_cycle=None
                if citations==len(parts) and all(c.get("field")=="period" for c in claims):
                    fiscal_cycle=("SAME_REPORTED_FISCAL_CYCLE" if all(c["value"]==claims[0]["value"] for c in claims)
                                  else "DIFFERENT_REPORTED_FISCAL_CYCLE")
                compound["methods"][mode]=dict(
                    status="ALL_SCOPES_VERIFIED" if citations==len(parts) else "INCOMPLETE_EVIDENCE",
                    verified_citations=citations,expected_parts=sum(row["expected_verdict"] for row in retrieved),
                    fiscal_cycle=fiscal_cycle,
                    sources=[part["source"] for part in parts if part["methods"][mode]["verified_citation"]],
                    tool_wall_ms=sum(row["agent_ms"] for row in retrieved),
                    retrieval_ms=sum(row["lexical_ms"]+row["fusion_ms"]+
                        (part["embedding_ms"]+part["vector_search_ms"] if mode!="bm25" else 0)
                        for row,part in zip(retrieved,parts,strict=True)))
                if compound["question"]==REVISION_COMPARISON:
                    current_deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+3_000)
                    revisions=[]
                    for index,row in zip(compound["indices"],retrieved,strict=True):
                        source,ctx=active_sources[cases[index][0]]
                        revisions.append((source,ctx.model_copy(update={"deadline":current_deadline}),row["result"]))
                    joint=reconcile_fiscal_cycle(revisions,auth)
                    joint["unique_verified_regions"]=len({ref["region_id"] for ref in joint["citations"]})
                    joint["joint_recall_at_5"]=bool(joint["citations"]) and all(any(
                        hit["id"]==ref["region_id"] for hit in row["top5"])
                        for ref,row in zip(joint["citations"],retrieved,strict=True))
                    compound["methods"][mode]["revision_comparison"]=joint
        for source,ctx in active_sources.values():
            auth.revoke(ctx,source.source_id.root,"read")
            auth.revoke(ctx,source.source_id.root,"review")
            try:
                require_current_authorization(ctx,source.source_id.root,"read",auth)
            except ContractError as error:
                if error.code!="AUTHORIZATION_DENIED":
                    raise
            else:
                raise ContractError("CONTEXT_REVOCATION_NOT_ENFORCED")
        report["after_revoke"]="DENIED"
    finally:
        for source,ctx in active_sources.values():
            for op in ("read","review"):
                auth.revoke(ctx,source.source_id.root,op)
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        save(run,"AGENTIC_RAG_EXECUTION.json",report)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
