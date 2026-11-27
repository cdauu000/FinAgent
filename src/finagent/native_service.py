"""Actual M1 ingestion/job/worker consumer; one coordinator, controlled fixtures only."""
from pathlib import Path
import threading
import time

from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import NativeResult, WorkerRequest
from .local_store import BlobStore, JobStore, atomic_write, digest, read_bounded, safe_path
from .windows_worker import NativeWorker


def intent_hash(request: WorkerRequest) -> str:
    """Idempotency binds work/policy/budget, while physical attempts may change."""
    payload=request.model_dump(mode="json")
    payload.pop("attempt")
    payload["execution"].pop("request_id")
    payload["execution"].pop("deadline")
    import json
    return digest(json.dumps(payload,sort_keys=True,separators=(",",":")).encode())


class NativeService:
    def __init__(self,blobs: BlobStore,jobs: JobStore,worker: NativeWorker):
        self.blobs=blobs;self.jobs=jobs;self.worker=worker
    def process(self,request: WorkerRequest,idempotency_key: str,*,cancel: threading.Event | None=None):
        ctx=request.execution
        data=self.blobs.read(request.source,ctx)
        job=self.jobs.create(ctx,request.source,idempotency_key,intent_hash(request))
        if job.state in ("COMPLETED","PARTIAL"):return job,self.read_result(ctx,job.job_id),None
        if job.state=="CANCELLED":return job,None,None
        if job.state=="RUNNING":
            if job.attempt!=request.attempt:raise ContractError("JOB_ALREADY_RUNNING")
            return job,None,None
        if request.attempt.epoch>request.budget.max_attempts:raise ContractError("ATTEMPT_LIMIT")
        running=self.jobs.transition(ctx,job.job_id,job.revision,"RUNNING",request.attempt)
        run=None
        try:
            run=self.worker.run(data,request,cancel=cancel)
            if run.state!="COMPLETED":
                state="CANCELLED" if run.state=="CANCELLED" else "FAILED"
                code=run.response.error_code if run.response else "WORKER_"+run.state
                with self.jobs.lock:
                    current=self.jobs.get(ctx,job.job_id)
                    if current.state=="CANCELLED":final=current
                    else:
                        self.jobs.require_current(ctx,job.job_id,request.attempt)
                        final=self.jobs.transition(ctx,job.job_id,current.revision,state,request.attempt,error_code=code)
                return final,None,run.evidence
            final=self.publish(request,job.job_id,run.response.result,run.directory/"output")
            return final,run.response.result,run.evidence
        except Exception:
            with self.jobs.lock:
                current=self.jobs.get(ctx,job.job_id)
                if current.state=="RUNNING" and current.attempt==request.attempt:
                    self.jobs.transition(ctx,job.job_id,current.revision,"FAILED",request.attempt,error_code="COORDINATOR_FAILURE")
            raise
        finally:
            if run is not None and run.directory.exists():self.worker.purge_attempt(run.directory)
    def cancel(self,ctx,job_id,event: threading.Event):
        # Fence persisted state before requesting process-tree termination.
        with self.jobs.lock:
            job=self.jobs.get(ctx,job_id)
            cancelled=self.jobs.transition(ctx,job_id,job.revision,"CANCELLED",job.attempt)
            event.set();return cancelled
    def publish(self,request: WorkerRequest,job_id: str,result: NativeResult,output: Path):
        ctx=request.execution
        if result.source!=request.source:raise ContractError("RESULT_SOURCE_MISMATCH")
        if ctx.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:raise ContractError("DEADLINE_EXCEEDED")
        with self.jobs.lock:
            job=self.jobs.require_current(ctx,job_id,request.attempt)
            require_current_authorization(ctx,request.source.source_id.root,"process",self.blobs.authorizer)
            # Every derivative is checked before publishing the manifest. A crash
            # before the final job transition leaves an uncommitted attempt, never
            # a readable completed job. No multi-file transaction claim is made.
            files=[]
            for index,page in enumerate(result.pages):
                p=safe_path(output,f"page-{index}.png",must_exist=True)
                data=read_bounded(p,request.budget.temp_bytes)
                if digest(data)!=page.raster.sha256:raise ContractError("RASTER_INTEGRITY_ERROR")
                files.append((index,data))
            for index,data in files:
                p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job_id}/{request.attempt.attempt_id.root}/page-{index}.png")
                if not atomic_write(p,data) and read_bounded(p,len(data))!=data:raise ContractError("RESULT_CONFLICT")
            p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job_id}/{request.attempt.attempt_id.root}/result.json")
            encoded=result.model_dump_json().encode()
            if not atomic_write(p,encoded) and read_bounded(p,len(encoded))!=encoded:raise ContractError("RESULT_CONFLICT")
            return self.jobs.transition(ctx,job_id,job.revision,"PARTIAL" if result.ocr_requirements or result.route in ("AMBIGUOUS","UNSUPPORTED") else "COMPLETED",request.attempt,result_sha256=digest(encoded))
    def read_result(self,ctx,job_id):
        job=self.jobs.get(ctx,job_id)
        if job.state not in ("COMPLETED","PARTIAL"):raise ContractError("RESULT_NOT_COMMITTED")
        p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job_id}/{job.attempt.attempt_id.root}/result.json",must_exist=True)
        data=read_bounded(p,12_000_000)
        if digest(data)!=job.result_sha256:raise ContractError("RESULT_INTEGRITY_ERROR")
        result=NativeResult.model_validate_json(data)
        if result.source!=job.source:raise ContractError("RESULT_SOURCE_MISMATCH")
        return result

    def read_raster(self,ctx,job_id,page_index: int):
        result=self.read_result(ctx,job_id);job=self.jobs.get(ctx,job_id)
        if type(page_index) is not int or not 0<=page_index<len(result.pages):raise ContractError("INVALID_PAGE_INDEX")
        p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job_id}/{job.attempt.attempt_id.root}/page-{page_index}.png",must_exist=True)
        data=read_bounded(p,16_000_000)
        if digest(data)!=result.pages[page_index].raster.sha256:raise ContractError("RASTER_INTEGRITY_ERROR")
        return data
