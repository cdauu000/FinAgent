"""Negative evidence, authority and transport boundaries, not financial truth tests."""
import io
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from PIL import Image

from finagent.contracts.base import ContractError
from finagent.contracts.identity import TenantId
from finagent.contracts.native import NativeLimits,NormalizedToken
from finagent.local_store import JobStore,digest
from finagent.native_pdf import crop_raster
from finagent.native_service import NativeService
from finagent.windows_worker import NativeWorker
from test_native_pdf import harness,request_for,run_pdf
from test_geometry import raster


def test_result_and_ocr_handoff_reject_cross_source_and_admission(harness):
    result,_,req=run_pdf(harness,"scan.pdf")
    foreign=req.source.model_copy(update={"tenant_id":TenantId("tenant-b")})
    with pytest.raises(ValidationError):result.model_copy(update={"source":foreign})
    with pytest.raises(ValidationError):result.model_copy(update={"financial_admission":True})
    handoff=result.ocr_requirements[0]
    with pytest.raises(ValidationError):handoff.model_copy(update={"source":foreign})
    with pytest.raises(ValidationError):handoff.model_copy(update={"engine_available":True})
    with pytest.raises(ValidationError):req.model_copy(update={"source":foreign})


def test_publish_rechecks_current_authorization(harness):
    _,ctx,auth,catalog,store=harness;result,output,req=run_pdf(harness,"native.pdf")
    jobs=JobStore(store.root,auth);service=NativeService(store,jobs,NativeWorker(store.root/"workers",catalog))
    job=jobs.create(ctx,req.source,"revoked",digest(b"revoked"));jobs.transition(ctx,job.job_id,job.revision,"RUNNING",req.attempt)
    auth.revoke(ctx,req.source.source_id.root,"process")
    with pytest.raises(ContractError,match="AUTHORIZATION_DENIED"):service.publish(req,job.job_id,result,output)
    assert not (store.root/"results").exists()


def test_crop_hash_is_exact_png_and_inherits_source(harness):
    result,output,_=run_pdf(harness,"native.pdf");parent=result.pages[0].raster
    with Image.open(output/"page-0.png") as image:
        crop,provenance=crop_raster(image,parent,parent.source_coverage)
        encoded=io.BytesIO();crop.save(encoded,format="PNG")
        assert provenance.sha256==digest(encoded.getvalue()) and provenance.page==parent.page
        assert provenance.parent_raster_hash==parent.sha256 and not provenance.creates_independent_evidence
        crop.close()


def test_geometry_arithmetic_ulp_envelope_does_not_allow_real_out_of_bounds():
    original=raster()
    tiny=original.transform.model_copy(update={"e":1e-13})
    assert original.model_copy(update={"transform":tiny})
    with pytest.raises(ValidationError):original.model_copy(update={"transform":original.transform.model_copy(update={"e":.001})})


def test_profile_transport_bounds_and_no_numeric_metadata_value():
    for update in ({"max_pages":33},{"max_source_bytes":8_000_001},{"render_dpi":True}):
        with pytest.raises(ValidationError):NativeLimits(**update)
    with pytest.raises(ValidationError):NormalizedToken(raw_text="001",role="statement_code",status="NUMERIC",number=None)


def test_single_local_worker_slot_and_release_after_failure(harness):
    _,ctx,_,catalog,store=harness;req=request_for(harness,"native.pdf")
    worker=NativeWorker(store.root/"workers",catalog);data=store.read(req.source,ctx)
    worker._slot.acquire()
    try:
        with pytest.raises(ContractError,match="WORKER_BUSY"):worker.run(data,req)
    finally:worker._slot.release()
    # A preflight failure must release the slot rather than permanently stall jobs.
    with pytest.raises(ContractError,match="SOURCE_HASH_MISMATCH"):worker.run((catalog.root/"scan.pdf").read_bytes(),req)
    run=worker.run(data,req);assert run.state=="COMPLETED";worker.purge_attempt(run.directory)
