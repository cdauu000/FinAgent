"""Manual actual synthetic handoff/worker profile. Never installs or executes OCR SDKs.

Missing installation path and bounded fault probes are intentional. This tool is
not a model qualification harness, accuracy benchmark or real-document gateway.
"""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
import uuid

from finagent.contracts.execution import AttemptRef,Deadline,ExecutionContext,ResourceBudget
from finagent.contracts.native import NativeLimits,WorkerRequest
from finagent.local_store import BlobStore,ControlledAuthorizer,Ingestor,JobStore,SyntheticCatalog
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_resources import LocalOcrResources
from finagent.ocr_worker import OcrWorker
from finagent.registry import load_registry_json
from finagent.windows_worker import NativeWorker


def main():
    project=Path(__file__).resolve().parents[1]
    runtime=project/'cache/m2-runtime'/('profile-'+uuid.uuid4().hex);runtime.mkdir(parents=True)
    catalog=SyntheticCatalog(project/'tests/fixtures/native');auth=ControlledAuthorizer()
    store=BlobStore(runtime,auth,catalog);jobs=JobStore(runtime,auth)
    native=NativeService(store,jobs,NativeWorker(runtime/'native-workers',catalog))
    registry=load_registry_json((project/'config/ocr.candidates.json').read_bytes()).bundle
    budget=ResourceBudget(ram_bytes=384_000_000,vram_bytes=0,temp_bytes=16_000_000,cache_bytes=0,
        cpu_slots=1,max_threads=1,max_inflight_pixels=8_000_000,max_batch_items=32,max_attempts=2)
    worker=OcrWorker(runtime/'ocr-workers',catalog,registry,runtime/'installations')
    resources=LocalOcrResources(runtime/'ledger',budget);c=OcrCoordinator(native,registry,resources,worker)
    records=[]
    for index,(name,mode) in enumerate([('native.pdf','native_bypass'),('signature.pdf','two_unavailable_engines'),
        ('scan.pdf','two_unavailable_engines'),('scan.pdf','timeout'),('scan.pdf','cancel'),('scan.pdf','allocation')]):
        ctx=ExecutionContext(tenant_id='synthetic',principal_id='profile-runner',request_id='req-'+uuid.uuid4().hex,
            semantic_policy='m2-development-only',authorizer_ref='local-current-grants',source_tier='public',
            deadline=Deadline(clock_id='host-monotonic',monotonic_ms=int(time.monotonic()*1000)+30_000))
        auth.grant(ctx,'ingest','create');source=Ingestor(catalog.root,store).ingest(name,ctx).source
        for op in ('read','process'):auth.grant(ctx,source.source_id.root,op)
        attempt=AttemptRef(task_id='task-'+uuid.uuid4().hex,attempt_id='attempt-'+uuid.uuid4().hex,epoch=1,
            lease_id='lease-'+uuid.uuid4().hex,owner_id='local-profile',source_revision=source.revision_id)
        parent,result,native_profile=native.process(WorkerRequest(source=source,execution=ctx,attempt=attempt,
            budget=budget,limits=NativeLimits()),'profile-'+str(index))
        record={'fixture':name,'mode':mode,'inventory':c.inventory(parent.job_id,ctx),'native_worker':native_profile,'ocr_runs':[]}
        if mode=='native_bypass':
            assert not result.ocr_requirements
        elif mode=='two_unavailable_engines':
            for engine in ('paddle-mobile','tesseract-vie-eng'):
                d,blobs=c.prepare(parent.job_id,result.ocr_requirements[0],ctx,engine)
                job,response,evidence=c.execute(d,blobs)
                assert response.status=='UNAVAILABLE' and not response.inference_executed and response.result is None
                record['ocr_runs'].append({'engine':engine,'state':job.state,'status':response.status,'error':response.error_code,
                    'batch_items':len(d.task.items),'pixels':sum(i.input_raster.width*i.input_raster.height for i in d.task.items),
                    'worker':evidence,'cleanup_attempt_directory_absent':not list(worker.root.iterdir())})
        else:
            d,blobs=c.prepare(parent.job_id,result.ocr_requirements[0],ctx,'paddle-mobile');original=d.lease
            if mode=='timeout':
                short=ctx.model_copy(update={'deadline':Deadline(clock_id='host-monotonic',monotonic_ms=int(time.monotonic()*1000)+1000)})
                d=d.model_copy(update={'execution':short,'task':d.task.model_copy(update={'deadline':short.deadline})})
            if mode=='allocation':d=d.model_copy(update={'lease':d.lease.model_copy(update={'budget':budget.model_copy(update={'ram_bytes':64_000_000})})})
            event=threading.Event()
            if mode=='cancel':event.set()
            resources.started(original)
            run=worker.run(d,blobs,cancel=event,fault_probe='startup_stall' if mode=='timeout' else 'allocation' if mode=='allocation' else None)
            resources.finish(original,'CANCELLED' if mode=='cancel' else 'TRANSIENT_FAILURE' if mode=='timeout' else 'FAILED',active_processes=run.evidence['active_processes'])
            worker.purge_attempt(run.directory)
            record['ocr_runs'].append({'state':run.state,'error':run.response.error_code if run.response else None,
                'worker':run.evidence,'fault_classification':'actual bounded OS process test; no SDK/model inference',
                'direct_worker_test_narrows_child_budget':mode in ('timeout','allocation'),'cleanup_attempt_directory_absent':not run.directory.exists()})
        records.append(record)
    report={'executed_at_utc':datetime.now(timezone.utc).isoformat(),'python':sys.version,'records':records,
        'source_sha256':{p.relative_to(project).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [*sorted((project/'src/finagent').rglob('*.py')),Path(__file__).resolve(),project/'config/ocr.candidates.json']},
        'uv_lock_sha256':hashlib.sha256((project/'uv.lock').read_bytes()).hexdigest(),'budget':budget.model_dump(mode='json'),
        'cold_definition':'fresh single-use worker; OS file/page cache uncontrolled','warm_model_profile':'NOT_RUN',
        'model_load_inference_profile':'BLOCKED: owner authorized acquisition only; no approved installation/execution',
        'rss_definition':'maximum observed sum of process working sets, polled about every 10ms; not continuous peak',
        'coordinator_memory_aggregate_calibration':'NOT_RUN; worker cap is not a whole-application RSS cap',
        'queue':{'capacity':0,'behavior':'one reserved active worker; busy rejects; no queued work'},
        'vram':'NOT_USED','accuracy_benchmark':'NOT_RUN','real_input':'BLOCKED','financial_admission':False,
        'ledger':resources.state,'runtime_root':runtime.relative_to(project).as_posix()}
    target=project/'artifacts/ocr/RESOURCE_PROFILE.json';target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'samples':len(records),'ocr_worker_runs':sum(len(r['ocr_runs']) for r in records),'sdk_inference':False,'artifact':str(target.relative_to(project))}))


if __name__=='__main__':main()
