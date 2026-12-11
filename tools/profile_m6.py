"""Profile the existing local synthetic path, with immutable reports."""
from datetime import date
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import sys
import time
import uuid

from evidence_runs import check_baseline,m6_baseline,new_run,save
from finagent.agent_core import LocalAgent
from finagent.contracts.agent import AgentRequest,Selection
from finagent.contracts.analytics import Availability
from finagent.contracts.context import FlowPeriod,StockPeriod
from finagent.contracts.execution import AttemptRef,Deadline,ExecutionContext,ResourceBudget
from finagent.contracts.native import NativeLimits,WorkerRequest
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_store import FinancialStore
from finagent.local_store import BlobStore,ControlledAuthorizer,Ingestor,JobStore,SyntheticCatalog,digest,safe_path,workspace_bytes
from finagent.native_service import NativeService
from finagent.registry import load_registry_json
from finagent.statements import POLICY
from finagent.windows_worker import NativeWorker

ROOT=Path(__file__).resolve().parents[1]
BUDGET=ResourceBudget(ram_bytes=384000000,vram_bytes=0,temp_bytes=16000000,cache_bytes=0,cpu_slots=1,max_threads=1,
                      max_inflight_pixels=8000000,max_batch_items=32,max_attempts=2)


def context(auth,source=None,ms=45000):
    ctx=ExecutionContext(tenant_id="synthetic",principal_id="m6-profiler",request_id="req-"+uuid.uuid4().hex,
        semantic_policy=POLICY,authorizer_ref="local",source_tier="public",
        deadline=Deadline(clock_id="host-monotonic",monotonic_ms=int(time.monotonic()*1000)+ms))
    auth.grant(ctx,"ingest","create")
    if source:
        for op in ("read","process","publish","consume"):
            auth.grant(ctx,source.source_id.root,op)
    return ctx


def native_setup(runtime,catalog,name,budget=BUDGET,*,deadline_ms=45_000):
    auth=ControlledAuthorizer()
    blobs=BlobStore(runtime,auth,catalog)
    native=NativeService(blobs,JobStore(blobs.root,auth),NativeWorker(runtime/"native-workers",catalog))
    source=Ingestor(catalog.root,blobs).ingest(name,context(auth)).source
    ctx=context(auth,source,ms=deadline_ms)
    attempt=AttemptRef(task_id="native-"+uuid.uuid4().hex,attempt_id="attempt-"+uuid.uuid4().hex,epoch=1,
                       lease_id="lease-"+uuid.uuid4().hex,owner_id="m6-native",source_revision=source.revision_id)
    req=WorkerRequest(source=source,execution=ctx,attempt=attempt,budget=budget,limits=NativeLimits())
    return native,auth,ctx,req


def timed(fn):
    begin,cpu=time.perf_counter_ns(),time.process_time_ns()
    result=fn()
    return result,dict(wall_ms=(time.perf_counter_ns()-begin)/1e6,coordinator_cpu_ms=(time.process_time_ns()-cpu)/1e6)


def stage(agent,name,container):
    method=getattr(agent,name)
    def measure(*args,**kwargs):
        value,measurement=timed(lambda:method(*args,**kwargs))
        if name=="call":
            measurement["tool"]=args[1].tool
        container.setdefault(name,[]).append(measurement)
        return value
    setattr(agent,name,measure)


def native_profile(phase):
    sys.path.insert(0,str(ROOT/"tests"))
    from financial_fixtures import write
    runtime=safe_path(ROOT,"cache/test-temp/m6-"+uuid.uuid4().hex[:12])
    runtime.mkdir()
    fixture=runtime/"fixtures"
    write(fixture,note="Cash movements discussed separately")
    catalog=SyntheticCatalog(fixture)
    profile=load_registry_json((ROOT/"config/foundation.synthetic.json").read_bytes()).bundle.numeric_profiles[0]
    cutoff=date(2026,3,1)
    scope=Selection(entity="Example",scope="separate",cutoff=cutoff,periods=(
        StockPeriod(as_of=date(2025,12,31),fiscal_year=2025),
        FlowPeriod(start=date(2025,1,1),end=date(2025,12,31),period_type="other",fiscal_year=2025)))
    samples=[]
    for i in range(3):
        start=time.perf_counter_ns()
        directory=runtime/f"trial-{i}"
        (native,auth,ctx,req),ingest=timed(lambda:native_setup(directory,catalog,"statements.pdf"))
        (parent,result,worker),native_time=timed(lambda:native.process(req,"m6-native"))
        assert result and worker["active_processes"]==0 and not tuple(native.worker.root.glob("attempt-*"))
        assert not result.ocr_requirements
        store=FinancialStore(directory,native,profile)
        (ref,publication)=timed(lambda:store.publish(ctx,parent.job_id,0,"profile"))
        ref_body=store.read(ctx,ref)
        assert len(ref_body["facts"])==40
        index=EvidenceIndex(store)
        _,projection=timed(lambda:index.apply(ctx,ref))
        (found,retrieval)=timed(lambda:index.search(ctx,[ref],filters={"concept":"Revenue"}))
        assert len(found)==2
        release=Availability(snapshot=ref,published=date(2026,1,2),ingested=date(2026,1,2),effective=date(2025,12,31),evidence="m6-synthetic")
        agent=LocalAgent(store,index,[release])
        planned={}
        for component,method in ((agent,"plan"),(agent,"finish"),(agent.registry,"pin"),(agent.registry,"call"),
                                 (agent.verifier,"verify_and_issue"),(agent.verifier,"deliver")):
            stage(component,method,planned)
        query=AgentRequest(question="gross margin, debt ratio, current ratio",selection=scope)
        queries=[]
        for repeat in range(4):
            planned.clear()
            (delivery,trace),timing=timed(lambda:agent.execute(context(auth,req.source),query))
            output=json.loads(delivery.artifact)
            oracle=[("gross_margin","0.400000"),("debt_ratio","0.700000"),("current_ratio",None)]
            reasons=[(o["target"],o.get("claim",{}).get("value")) for o in output["outcomes"]]
            assert reasons==oracle and output["outcomes"][2]["reason"]=="MISSING"
            queries.append(dict(mode="first_query" if repeat==0 else "repeated_same_process",**timing,
                                stages=dict(planned),artifact_bytes=len(delivery.artifact),oracle=reasons,
                                trace=trace))
            if repeat==0:
                first_e2e=(time.perf_counter_ns()-start)/1e6
        samples.append(dict(ingest=ingest,native_supervised=native_time,native_worker=worker,native_stages=result.profile,
                            publication=publication,index_projection=projection,queries=queries,first_e2e_ms=first_e2e,
                            m4_structured_retrieval=retrieval,native_route=result.route,ocr_attempts=0,
                            status=ref_body["status"],facts=len(ref_body["facts"]),source_sha256=req.source.sha256,
                            retained_bytes=workspace_bytes(directory),sqlite_bytes=store.path.stat().st_size))
    return dict(phase=phase,samples=samples,runtime=runtime.relative_to(ROOT).as_posix(),sample_count=3,
        first_e2e_median_ms=median(s["first_e2e_ms"] for s in samples),
        publication_median_ms=median(s["publication"]["wall_ms"] for s in samples),
        repeat_agent_median_ms=median(q["wall_ms"] for s in samples for q in s["queries"][1:]),
        modes="fresh native job each trial; same-process repeated Agent without result cache; OS cache uncontrolled")


def ablation():
    sys.path.insert(0,str(ROOT/"tests"))
    from financial_fixtures import write
    from finagent.statements import fingerprint

    runtime=safe_path(ROOT,"cache/test-temp/m6-ab-"+uuid.uuid4().hex[:8])
    runtime.mkdir()
    write(runtime/"fixtures",note="Cash movements discussed separately")
    native,auth,ctx,req=native_setup(runtime/"native",SyntheticCatalog(runtime/"fixtures"),"statements.pdf")
    parent,result,_=native.process(req,"ablation-parent")
    profile=load_registry_json((ROOT/"config/foundation.synthetic.json").read_bytes()).bundle.numeric_profiles[0]
    b4=native.read_rasters
    read=native._read_committed_result
    records=[]
    for round_id in range(7):
        expected=None
        for arm in (("B3","B4") if round_id%2==0 else ("B4","B3")):
            reads=[]
            def counted(*args):
                reads.append(1)
                return read(*args)
            native._read_committed_result=counted
            def legacy(execution,pin):
                typed=native.read_result(execution,pin.job_id)
                return typed,[native.read_raster(execution,pin.job_id,i) for i in range(len(typed.pages))]
            native.read_rasters=legacy if arm=="B3" else b4
            destination=runtime/f"db-{round_id}-{arm}"
            destination.mkdir()
            store=FinancialStore(destination,native,profile)
            actor=context(auth,req.source)
            ref,measurement=timed(lambda:store.publish(actor,parent.job_id,0,"ablation"))
            snapshot=store.read(actor,ref)
            proof=fingerprint([snapshot["facts"],snapshot["blocked"],snapshot["unavailable_outputs"],snapshot["evidence_sha256"]])
            assert len(snapshot["facts"])==40 and snapshot["status"]=="PARTIAL"
            assert proof==(expected or proof)
            expected=proof
            records.append(dict(round=round_id,arm=arm,**measurement,manifest_reads=len(reads),
                                status=snapshot["status"],admitted=len(snapshot["facts"]),proof=proof))
    medians={arm:median(r["wall_ms"] for r in records if r["arm"]==arm) for arm in ("B3","B4")}
    return dict(phase="ablation",sample_count_per_arm=7,comparability="same native parent, rasters, source, SQLite settings and financial policy",
        scope="B3/B4 controlled on native-eligible document only; per-raster versus bounded bulk verification",
        source=req.source.sha256,pages=len(result.pages),records=records,publication_wall_medians_ms=medians,
        improvement_percent=100*(medians["B3"]-medians["B4"])/medians["B3"])


def main():
    if sys.argv[1:] not in (["baseline"],["after"],["ablation"]):
        raise SystemExit("usage: profile_m6.py baseline|after|ablation")
    run=new_run(ROOT,"m6")
    history=m6_baseline(ROOT)
    mismatch=check_baseline(ROOT,history)
    report=dict(command=[sys.executable,*sys.argv],baseline_hashes_checked=len(history),python=sys.version,
        platform=platform.platform(),cpu=os.environ.get("PROCESSOR_IDENTIFIER"),logical_cpu=os.cpu_count(),
        free_disk_bytes=shutil.disk_usage(ROOT).free,budget=BUDGET.model_dump(mode="json"))
    if not mismatch:
        try:
            report.update(ablation() if sys.argv[1]=="ablation" else native_profile(sys.argv[1]),exit_code=0)
        except Exception as error:
            report.update(error=type(error).__name__+":"+str(error),exit_code=1)
        mismatch=check_baseline(ROOT,history)
    if mismatch:
        report.update(mismatches=mismatch,exit_code=2)
    save(run,"NATIVE_AGENT_PROFILE.json",report)
    print(run.relative_to(ROOT),report.get("exit_code"),report.get("error",""),
          report.get("publication_wall_medians_ms",report.get("publication_median_ms")))
    return report["exit_code"]


if __name__=="__main__":
    raise SystemExit(main())
