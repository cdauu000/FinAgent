"""Manual small synthetic execution profile; no OCR, benchmark or real document input."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import uuid

from finagent.contracts.execution import AttemptRef,Deadline,ExecutionContext,ResourceBudget
from finagent.contracts.native import NativeLimits,WorkerRequest
from finagent.local_store import BlobStore,ControlledAuthorizer,Ingestor,JobStore,SyntheticCatalog
from finagent.native_pdf import process_pdf
from finagent.native_service import NativeService
from finagent.windows_worker import NativeWorker


def main():
    project=Path(__file__).resolve().parents[1]
    runtime=project/"cache/m1-runtime"/("profile-"+uuid.uuid4().hex)
    runtime.mkdir(parents=True)
    catalog=SyntheticCatalog(project/"tests/fixtures/native")
    auth=ControlledAuthorizer();store=BlobStore(runtime,auth,catalog)
    jobs=JobStore(runtime,auth);worker=NativeWorker(runtime/"workers",catalog)
    service=NativeService(store,jobs,worker)
    budget=ResourceBudget(ram_bytes=384_000_000,vram_bytes=0,temp_bytes=16_000_000,cache_bytes=0,cpu_slots=1,
        max_threads=1,max_inflight_pixels=8_000_000,max_batch_items=32,max_attempts=2)
    records=[]
    for index,name in enumerate(("native.pdf","native.pdf","scan.pdf","signature.pdf","mixed.pdf","rotation-270.pdf")):
        ctx=ExecutionContext(tenant_id="synthetic",principal_id="profile-runner",request_id="request-"+uuid.uuid4().hex,
            semantic_policy="m1-development-only",authorizer_ref="local-current-grants",source_tier="public",
            deadline=Deadline(clock_id="host-monotonic",monotonic_ms=int(time.monotonic()*1000)+30_000))
        auth.grant(ctx,"ingest","create")
        ingested=Ingestor(catalog.root,store).ingest(name,ctx)
        source=ingested.source
        for op in ("read","process"):auth.grant(ctx,source.source_id.root,op)
        attempt=AttemptRef(task_id="task-"+uuid.uuid4().hex,attempt_id="attempt-"+uuid.uuid4().hex,epoch=1,
            lease_id="lease-"+uuid.uuid4().hex,owner_id="local-profile",source_revision=source.revision_id)
        request=WorkerRequest(source=source,execution=ctx,attempt=attempt,budget=budget,limits=NativeLimits())
        job,result,evidence=service.process(request,"profile-"+str(index))
        records.append({"fixture":name,"mode":"fresh_single_use_worker","os_page_cache":"UNCONTROLLED",
            "ingestion":ingested.state,"job_state":job.state,"route":result.route,"source_hash":source.sha256,
            "stages":result.profile,"worker":evidence,"rasters":[p.raster.model_dump(mode="json") for p in result.pages]})
        if index==0:
            # Explicit same-process series, distinct output directories. First call
            # includes library import; later calls reuse imports, not a source cache.
            for repeat in range(2):
                warm=process_pdf(store.read(source,ctx),request,runtime/f"inprocess-{repeat}",catalog)
                records.append({"fixture":name,"mode":"same_process_first_call" if repeat==0 else "same_process_imports_reused",
                                "os_page_cache":"UNCONTROLLED","stages":warm.profile})
    usage=shutil.disk_usage(runtime)
    report={"executed_at_utc":datetime.now(timezone.utc).isoformat(),"classification":"controlled authored synthetic development",
        "python":sys.version,"uv_lock_sha256":hashlib.sha256((project/"uv.lock").read_bytes()).hexdigest(),
        "execution_source_sha256":{p.relative_to(project).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*sorted((project/"src/finagent").rglob("*.py")),Path(__file__).resolve()]},
        "budget":budget.model_dump(mode="json"),"native_limits":NativeLimits().model_dump(mode="json"),
        "cleanup_scope":"worker cleanup_ms measures input/request unlink; service additionally purges each completed attempt directory",
        "not_benchmark":True,"ocr_executed":False,"records":records,
        "runtime_root":runtime.relative_to(project).as_posix(),"under_onedrive":True,
        "disk_free_bytes_observed":usage.free,"retained_bytes":sum(p.stat().st_size for p in runtime.rglob("*") if p.is_file()),
        "untrusted_processing":"NOT_READY","reference_pdf_processing":"BLOCKED",
        "unknown_controls":["filesystem confinement","OS network denial","fully restricted identity","unsynced authorized storage","real-source rights"],
        "retention":"synthetic artifacts retained locally; worker source/request copies removed; explicit manual purge only"}
    target=project/"artifacts/native/RESOURCE_PROFILE.json"
    target.write_text(json.dumps(report,indent=2,ensure_ascii=True)+"\n",encoding="utf-8")
    print(json.dumps({"artifact":target.relative_to(project).as_posix(),"actual_runs":len(records),"real_input":"BLOCKED","ocr":False}))


if __name__=="__main__":main()
