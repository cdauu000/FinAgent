import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from finagent.contracts.base import ContractError
from finagent.contracts.identity import TenantId
from finagent.contracts.identity import AttemptId
from finagent.local_store import Ingestor, JobStore, atomic_write, digest, safe_path, strict_json
from test_native_pdf import harness, request_for


def test_ingestion_dedup_exact_immutable_scoped_and_revocation(harness):
    fixture,ctx,auth,_,store=harness
    ingestion=Ingestor(fixture,store)
    first=ingestion.ingest("native.pdf",ctx);second=ingestion.ingest("native.pdf",ctx)
    assert first.state=="ACCEPTED" and second.state=="DUPLICATE" and first.source==second.source
    auth.grant(ctx,first.source.source_id.root,"read")
    assert store.read(first.source,ctx)==(fixture/"native.pdf").read_bytes()
    auth.revoke(ctx,first.source.source_id.root,"read")
    with pytest.raises(ContractError,match="AUTHORIZATION_DENIED"):store.read(first.source,ctx)
    other=ctx.model_copy(update={"tenant_id":TenantId("tenant-b")})
    with pytest.raises(ContractError,match="TENANT_MISMATCH"):store.read(first.source,other)


@pytest.mark.parametrize("path",["../native.pdf","C:/native.pdf","/native.pdf","native.pdf:secret","CON.pdf","dir/../native.pdf","native.pdf."])
def test_unsafe_paths_rejected(harness,path):
    fixture,ctx,_,_,store=harness
    assert Ingestor(fixture,store).ingest(path,ctx).state=="REJECTED"


def test_type_size_quarantine_and_untrusted_gate(harness):
    fixture,ctx,_,_,store=harness
    ingest=Ingestor(fixture,store)
    assert ingest.ingest("invalid.pdf",ctx).reason=="TYPE_MISMATCH"
    assert ingest.ingest("native.pdf",ctx,mime="image/png").reason=="TYPE_MISMATCH"
    q=ingest.ingest("truncated.pdf",ctx);assert q.state=="QUARANTINED" and q.source is None
    assert Ingestor(fixture,store,max_bytes=10).ingest("native.pdf",ctx).reason=="SOURCE_SIZE_LIMIT"
    (fixture/"unknown.pdf").write_bytes(b"%PDF-1.7\nunknown\n%%EOF")
    assert ingest.ingest("unknown.pdf",ctx).reason=="UNTRUSTED_PROCESSING_NOT_READY"
    (fixture/"wrong.txt").write_bytes((fixture/"native.pdf").read_bytes())
    assert ingest.ingest("wrong.txt",ctx).reason=="TYPE_MISMATCH"


def test_atomic_failure_and_existing_blob_corruption(harness):
    _,ctx,auth,_,store=harness
    req=request_for(harness,"native.pdf")
    p=store._path(req.source);original=p.read_bytes()
    assert atomic_write(p,b"different") is False and p.read_bytes()==original
    with patch("finagent.local_store.os.link",side_effect=OSError("injected disk failure")):
        with pytest.raises(OSError):atomic_write(store.root/"absent",b"test")
    assert not list(store.root.glob("tmp-*"))
    p.write_bytes(b"corrupted")
    with pytest.raises(ContractError,match="BLOB_INTEGRITY_ERROR"):store.read(req.source,ctx)


def test_job_persistence_idempotency_retry_fence_and_cancel(harness):
    _,ctx,auth,_,store=harness;req=request_for(harness,"native.pdf")
    jobs=JobStore(store.root,auth);key=digest(b"request")
    job=jobs.create(ctx,req.source,"key",key)
    assert jobs.create(ctx,req.source,"key",key)==job
    with pytest.raises(ContractError,match="IDEMPOTENCY_CONFLICT"):jobs.create(ctx,req.source,"key",digest(b"other"))
    running=jobs.transition(ctx,job.job_id,1,"RUNNING",req.attempt)
    assert JobStore(store.root,auth).get(ctx,job.job_id)==running
    with pytest.raises(ContractError,match="STALE_JOB_REVISION"):jobs.transition(ctx,job.job_id,1,"COMPLETED",req.attempt)
    failed=jobs.transition(ctx,job.job_id,running.revision,"FAILED",req.attempt,error_code="WORKER_FAILED")
    next_attempt=req.attempt.model_copy(update={"epoch":2})
    with pytest.raises(ContractError,match="ATTEMPT_ID_REUSED"):jobs.transition(ctx,job.job_id,failed.revision,"RUNNING",next_attempt)
    next_attempt=next_attempt.model_copy(update={"attempt_id":AttemptId("attempt-b")})
    retry=jobs.transition(ctx,job.job_id,failed.revision,"RUNNING",next_attempt)
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):jobs.require_current(ctx,job.job_id,req.attempt)
    cancelled=jobs.transition(ctx,job.job_id,retry.revision,"CANCELLED",next_attempt)
    assert cancelled.state=="CANCELLED"
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):jobs.require_current(ctx,job.job_id,next_attempt)
    with pytest.raises(ContractError,match="INVALID_JOB_TRANSITION"):jobs.transition(ctx,job.job_id,cancelled.revision,"COMPLETED",next_attempt)


def test_ipc_bounded_strict_json():
    for data in (b'{"a":1,"a":2}',b'{"x":NaN}',b'{oops'):
        with pytest.raises(ContractError):strict_json(data,100)
    with pytest.raises(ContractError,match="IPC_SIZE_LIMIT"):strict_json(b"[]",1)
    assert strict_json(b'{"value":"001"}',100)=={"value":"001"}


def test_actual_windows_junction_path_is_denied(harness):
    fixture,ctx,_,_,store=harness
    target=store.root/"junction-target";target.mkdir()
    (target/"native.pdf").write_bytes((fixture/"native.pdf").read_bytes())
    link=fixture/"junction"
    result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(link),str(target)],capture_output=True,check=False)
    assert result.returncode==0,result.stderr
    try:assert Ingestor(fixture,store).ingest("junction/native.pdf",ctx).reason=="REPARSE_PATH_DENIED"
    finally:link.rmdir()  # removes only the junction; target bytes must survive
    assert (target/"native.pdf").is_file()
