from pathlib import Path
import threading
from unittest.mock import patch

import pytest
from finagent.contracts.base import ContractError
from finagent.local_store import JobStore,digest
from finagent.native_service import NativeService,intent_hash
from finagent.contracts.identity import AttemptId,RequestId
from finagent.windows_worker import NativeWorker
from test_native_pdf import harness,request_for,run_pdf


@pytest.mark.parametrize("name,state",[("native.pdf","COMPLETED"),("scan.pdf","PARTIAL"),("mixed.pdf","PARTIAL")])
def test_actual_service_round_trip_and_idempotency(harness,name,state):
    _,ctx,auth,catalog,store=harness;req=request_for(harness,name)
    service=NativeService(store,JobStore(store.root,auth),NativeWorker(store.root/"workers",catalog))
    job,result,evidence=service.process(req,"same-request")
    assert job.state==state and result.source==req.source and evidence["active_processes"]==0
    same,cached,no_worker=service.process(req,"same-request")
    assert same==job and cached==result and no_worker is None
    assert service.read_raster(ctx,job.job_id,0).startswith(b"\x89PNG")
    with pytest.raises(ContractError,match="INVALID_PAGE_INDEX"):service.read_raster(ctx,job.job_id,True)
    auth.revoke(ctx,req.source.source_id.root,"read")
    with pytest.raises(ContractError,match="AUTHORIZATION_DENIED"):service.read_result(ctx,job.job_id)


def test_cancel_fences_late_publish_and_never_read_partial_files(harness):
    _,ctx,auth,catalog,store=harness;result,output,req=run_pdf(harness,"native.pdf")
    jobs=JobStore(store.root,auth);service=NativeService(store,jobs,NativeWorker(store.root/"workers",catalog))
    job=jobs.create(ctx,req.source,"cancel",digest(b"cancel"))
    jobs.transition(ctx,job.job_id,job.revision,"RUNNING",req.attempt)
    event=threading.Event();service.cancel(ctx,job.job_id,event);assert event.is_set()
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):service.publish(req,job.job_id,result,output)
    with pytest.raises(ContractError,match="RESULT_NOT_COMMITTED"):service.read_result(ctx,job.job_id)
    assert not (store.root/"results").exists()


def test_worker_render_error_is_persisted_without_result(harness):
    _,ctx,auth,catalog,store=harness;req=request_for(harness,"native.pdf")
    req=req.model_copy(update={"limits":req.limits.model_copy(update={"max_raster_pixels":1})})
    service=NativeService(store,JobStore(store.root,auth),NativeWorker(store.root/"workers",catalog))
    job,result,_=service.process(req,"limited")
    assert job.state=="FAILED" and result is None and job.error_code=="RASTER_PIXEL_LIMIT"


def test_published_result_and_raster_tampering_fail_closed(harness):
    _,ctx,auth,catalog,store=harness;req=request_for(harness,"native.pdf")
    service=NativeService(store,JobStore(store.root,auth),NativeWorker(store.root/"workers",catalog))
    job,_,_=service.process(req,"tamper")
    path=store.root/"results"/ctx.tenant_id.root/job.job_id/req.attempt.attempt_id.root
    (path/"page-0.png").write_bytes(b"tampered")
    with pytest.raises(ContractError,match="RASTER_INTEGRITY_ERROR"):service.read_raster(ctx,job.job_id,0)
    (path/"result.json").write_bytes(b'{}')
    with pytest.raises(ContractError,match="RESULT_INTEGRITY_ERROR"):service.read_result(ctx,job.job_id)


def test_retry_keeps_work_identity_but_uses_fresh_attempt_and_actual_worker(harness):
    _,ctx,auth,catalog,store=harness;req=request_for(harness,"native.pdf")
    jobs=JobStore(store.root,auth);worker=NativeWorker(store.root/"workers",catalog);service=NativeService(store,jobs,worker)
    job=jobs.create(ctx,req.source,"retry",intent_hash(req))
    with patch.object(worker,"run",side_effect=ContractError("TRANSIENT_STARTUP_FAILURE")):
        with pytest.raises(ContractError,match="TRANSIENT_STARTUP_FAILURE"):service.process(req,"retry")
    failed=jobs.get(ctx,job.job_id);assert failed.state=="FAILED" and failed.attempt.epoch==1
    retry=req.model_copy(update={"attempt":req.attempt.model_copy(update={"epoch":2,"attempt_id":AttemptId("attempt-retry")}),
        "execution":ctx.model_copy(update={"request_id":RequestId("request-retry")})})
    assert intent_hash(retry)==intent_hash(req)
    completed,result,evidence=service.process(retry,"retry")
    assert completed.job_id==job.job_id and completed.state=="COMPLETED" and completed.attempt.epoch==2
    assert result.route=="NATIVE" and evidence["active_processes"]==0
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):jobs.require_current(ctx,job.job_id,req.attempt)


def test_attempt_exhaustion_does_not_start_or_advance_failed_job(harness):
    _,ctx,auth,catalog,store=harness;req=request_for(harness,"native.pdf")
    req=req.model_copy(update={"budget":req.budget.model_copy(update={"max_attempts":1})})
    jobs=JobStore(store.root,auth);worker=NativeWorker(store.root/"workers",catalog);service=NativeService(store,jobs,worker)
    job=jobs.create(ctx,req.source,"bounded-retry",intent_hash(req))
    with patch.object(worker,"run",side_effect=ContractError("TRANSIENT_STARTUP_FAILURE")):
        with pytest.raises(ContractError):service.process(req,"bounded-retry")
    retry=req.model_copy(update={"attempt":req.attempt.model_copy(update={"epoch":2,"attempt_id":AttemptId("attempt-b")})})
    with pytest.raises(ContractError,match="ATTEMPT_LIMIT"):service.process(retry,"bounded-retry")
    current=jobs.get(ctx,job.job_id);assert current.state=="FAILED" and current.attempt.epoch==1
