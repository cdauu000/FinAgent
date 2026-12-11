"""Actual M1 ingestion/job/worker consumer; one coordinator, controlled fixtures only."""
from pathlib import Path
import threading
import time

from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import NativeResult, NativeWindowRequest, NativeWindowResult, WorkerRequest
from .local_store import BlobStore, ControlledAuthorizer, JobStore, atomic_write, digest, read_bounded, safe_path
from .public_development import AS_REPORTED, require_profile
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
        policy=blobs.catalog.public_development
        if policy is not None:
            policy.require_root(jobs.root)
            if worker.catalog is not blobs.catalog or worker.authorizer is not blobs.authorizer or jobs.auth is not blobs.authorizer:
                raise ContractError("PUBLIC_DEVELOPMENT_COMPOSITION")

    def authorize_window(self,ctx,source,window,operation):
        auth=self.blobs.authorizer
        if (ctx.semantic_policy.root!=AS_REPORTED or ctx.source_tier!="public"
                or self.blobs.catalog.native_scope!="as_reported_admission" or self.jobs.auth is not auth
                or source.tenant_id!=ctx.tenant_id
                or source.tenant_id.root!="synthetic" and isinstance(auth,ControlledAuthorizer)):
            raise ContractError("NATIVE_WINDOW_SCOPE")
        if ctx.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:
            raise ContractError("DEADLINE_EXCEEDED")
        require_current_authorization(ctx,source.source_id.root,operation,auth)
        require_current_authorization(ctx,window.resource(source),operation,auth)

    def process(self,request: WorkerRequest,idempotency_key: str,*,cancel: threading.Event | None=None):
        ctx=request.execution
        policy=require_profile(self.blobs.catalog.public_development,ctx)
        if policy is not None:
            policy.native_request(request,self.worker.root)
            policy.require_root(self.jobs.root)
        run_worker=self.worker.run
        if self.blobs.catalog.native_scope=="as_reported_admission" and not isinstance(request,NativeWindowRequest):
            raise ContractError("NATIVE_WINDOW_SCOPE")
        if isinstance(request,NativeWindowRequest):
            self.authorize_window(ctx,request.source,request.window,"process")
            run_worker=getattr(self.worker,"run_window",None)
            if not callable(run_worker) or self.worker.catalog is not self.blobs.catalog:
                raise ContractError("NATIVE_WINDOW_ISOLATED_WORKER_REQUIRED")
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
            run=run_worker(data,request,cancel=cancel)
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
        policy=require_profile(self.blobs.catalog.public_development,ctx)
        if policy is not None:
            policy.require(ctx,"process",request.source)
            policy.require_root(output)
            policy.require_root(self.jobs.root)
        if result.source!=request.source:raise ContractError("RESULT_SOURCE_MISMATCH")
        window=isinstance(request,NativeWindowRequest)
        if window!=isinstance(result,NativeWindowResult) or window and result.window!=request.window:
            raise ContractError("NATIVE_WINDOW_RESULT_SCOPE")
        if window and any(h.attempt!=request.attempt or h.execution!=ctx or h.budget!=request.budget
                          for h in result.ocr_requirements):
            raise ContractError("NATIVE_WINDOW_RESULT_SCOPE")
        if ctx.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:raise ContractError("DEADLINE_EXCEEDED")
        with self.jobs.lock:
            job=self.jobs.require_current(ctx,job_id,request.attempt)
            if window:
                self.authorize_window(ctx,request.source,request.window,"process")
                if job.request_hash!=intent_hash(request):
                    raise ContractError("NATIVE_WINDOW_RESULT_SCOPE")
            require_current_authorization(ctx,request.source.source_id.root,"process",self.blobs.authorizer)
            # Every derivative is checked before publishing the manifest. A crash
            # before the final job transition leaves an uncommitted attempt, never
            # a readable completed job. No multi-file transaction claim is made.
            files=[]
            for index,page in enumerate(result.pages,result.first_page_index):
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
            if window:
                self.authorize_window(ctx,request.source,request.window,"process")
            return self.jobs.transition(ctx,job_id,job.revision,"PARTIAL" if result.ocr_requirements or result.route in ("AMBIGUOUS","UNSUPPORTED") else "COMPLETED",request.attempt,result_sha256=digest(encoded))
    def read_result(self,ctx,job_id):
        job=self.jobs.get(ctx,job_id)
        return self._read_committed_result(ctx,job)

    def _read_committed_result(self,ctx,job):
        policy=require_profile(self.blobs.catalog.public_development,ctx)
        if policy is not None:
            policy.require(ctx,"read",job.source)
            policy.require_root(self.jobs.root)
        if job.state not in ("COMPLETED","PARTIAL"):raise ContractError("RESULT_NOT_COMMITTED")
        p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job.job_id}/{job.attempt.attempt_id.root}/result.json",must_exist=True)
        data=read_bounded(p,12_000_000)
        if digest(data)!=job.result_sha256:raise ContractError("RESULT_INTEGRITY_ERROR")
        kind=NativeWindowResult if self.blobs.catalog.native_scope=="as_reported_admission" else NativeResult
        result=kind.model_validate_json(data)
        if result.source!=job.source:raise ContractError("RESULT_SOURCE_MISMATCH")
        if isinstance(result,NativeWindowResult):
            self.authorize_window(ctx,job.source,result.window,"read")
        return result

    def read_raster(self,ctx,job_id,page_index: int):
        job=self.jobs.get(ctx,job_id)
        result=self._read_committed_result(ctx,job)
        if type(page_index) is not int:raise ContractError("INVALID_PAGE_INDEX")
        offset=page_index-result.first_page_index
        if not 0<=offset<len(result.pages):raise ContractError("INVALID_PAGE_INDEX")
        data=self._read_verified_raster(ctx,job,page_index,result.pages[offset].raster.sha256)
        if self.jobs.get(ctx,job_id)!=job:raise ContractError("STALE_NATIVE_PARENT")
        if isinstance(result,NativeWindowResult):
            self.authorize_window(ctx,job.source,result.window,"read")
        return data

    def _read_verified_raster(self,ctx,job,page_index,expected):
        p=safe_path(self.jobs.root,f"results/{ctx.tenant_id.root}/{job.job_id}/{job.attempt.attempt_id.root}/page-{page_index}.png",must_exist=True)
        data=read_bounded(p,16_000_000)
        if digest(data)!=expected:raise ContractError("RASTER_INTEGRITY_ERROR")
        return data

    def read_rasters(self,ctx,parent):
        """Verify a committed manifest once, with current grant and revision fences."""
        job=self.jobs.get(ctx,parent.job_id)
        if job!=parent:raise ContractError("STALE_NATIVE_PARENT")
        result=self._read_committed_result(ctx,job)
        rasters=[self._read_verified_raster(ctx,job,i,p.raster.sha256)
                 for i,p in enumerate(result.pages,result.first_page_index)]
        if self.jobs.get(ctx,parent.job_id)!=job:raise ContractError("STALE_NATIVE_PARENT")
        if isinstance(result,NativeWindowResult):
            self.authorize_window(ctx,job.source,result.window,"read")
        return result,rasters
