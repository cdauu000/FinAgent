import hashlib
from pathlib import Path
import time

from PIL import Image
import pytest

from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext, ResourceBudget
from finagent.contracts.geometry import Box
from finagent.contracts.identity import (AttemptId, LeaseId, PolicyRef, PrincipalId, RequestId, TaskId, TenantId)
from finagent.contracts.native import NativeLimits, WorkerRequest
from finagent.local_store import BlobStore, ControlledAuthorizer, Ingestor, SyntheticCatalog
from finagent.native_pdf import crop_raster, process_pdf
from native_fixtures import expected_device, write_catalog


@pytest.fixture
def harness(tmp_path):
    fixture=tmp_path/"fixtures";write_catalog(fixture)
    ctx=ExecutionContext(tenant_id=TenantId("tenant-a"),principal_id=PrincipalId("principal-a"),request_id=RequestId("request-a"),
        semantic_policy=PolicyRef("synthetic-policy"),authorizer_ref="controlled-local",source_tier="public",
        deadline=Deadline(clock_id="host-monotonic",monotonic_ms=int(time.monotonic()*1000)+30_000))
    auth=ControlledAuthorizer();auth.grant(ctx,"ingest","create")
    catalog=SyntheticCatalog(fixture);store=BlobStore(tmp_path/"runtime",auth,catalog)
    return fixture,ctx,auth,catalog,store


def request_for(harness,name,limits=None):
    fixture,ctx,auth,catalog,store=harness
    result=Ingestor(fixture,store).ingest(name,ctx);assert result.source,result
    source=result.source
    auth.grant(ctx,source.source_id.root,"read");auth.grant(ctx,source.source_id.root,"process")
    attempt=AttemptRef(task_id=TaskId("task-a"),attempt_id=AttemptId("attempt-a"),epoch=1,lease_id=LeaseId("lease-a"),
                       owner_id="local-worker",source_revision=source.revision_id)
    budget=ResourceBudget(ram_bytes=384_000_000,vram_bytes=0,temp_bytes=16_000_000,cache_bytes=0,cpu_slots=1,
                         max_threads=1,max_inflight_pixels=8_000_000,max_batch_items=32,max_attempts=2)
    return WorkerRequest(source=source,execution=ctx,attempt=attempt,budget=budget,limits=limits or NativeLimits())


def run_pdf(harness,name,limits=None):
    req=request_for(harness,name,limits);fixture,ctx,auth,catalog,store=harness
    output=store.root/(name+"-output")
    return process_pdf(store.read(req.source,ctx),req,output,catalog),output,req


def test_positive_native_and_duplicate_rows(harness):
    result,output,req=run_pdf(harness,"native.pdf")
    assert result.route=="NATIVE" and not result.financial_admission and result.ocr_requirements==()
    p=result.pages[0];assert p.geometry.page.printed_label=="iv" and p.geometry.page.physical_number==1
    assert "1.234" in p.raw_text and all(g.font_name for g in p.glyphs if not g.raw_text.isspace())
    table=p.tables[0];assert len(table.row_ids)==4 and len(table.column_ids)==3
    rows=[[c.raw_text for c in table.cells if c.row_id==rid] for rid in table.row_ids]
    assert rows==[["Code","Item","Value"],["001","Cash","1.234"],["001","Cash","(250)"],["Other","0"]]
    duplicate=[c for c in table.cells if c.raw_text=="001"]
    assert len({c.cell_id for c in duplicate})==2
    assert all(c.context.state=="AMBIGUOUS" and c.context.evidence[0].evidence.region==c.region for c in table.cells)
    assert hashlib.sha256((harness[0]/"native.pdf").read_bytes()).hexdigest()==req.source.sha256


@pytest.mark.parametrize("name,route",[("scan.pdf","SCANNED"),("signature.pdf","SCANNED"),("mixed.pdf","HYBRID"),("hidden.pdf","AMBIGUOUS")])
def test_scanned_signature_mixed_hidden(harness,name,route):
    result,_,req=run_pdf(harness,name)
    assert result.route==route and result.ocr_requirements[0].status=="NEEDS_OCR"
    assert not result.ocr_requirements[0].engine_available and not result.financial_admission
    if name=="signature.pdf":
        assert result.pages[0].raw_text.strip() and result.pages[0].route.body_glyphs==0
    assert result.ocr_requirements[0].source==req.source


@pytest.mark.parametrize("rotation",[0,90,180,270])
def test_actual_renderer_mapping_all_rotations_and_nonzero_crop(harness,rotation):
    result,output,_=run_pdf(harness,f"rotation-{rotation}.pdf")
    p=result.pages[0];r=p.raster
    assert p.geometry.crop_box==Box(x0=10.,y0=20.,x1=290.,y1=380.)
    assert r.clipped and r.clip_reason=="PDF_CROPBOX"
    assert (r.width,r.height)==((374,480) if rotation in (0,180) else (480,374))
    assert r.render_dpi_x==pytest.approx(r.width/(280 if rotation in (0,180) else 360)*72)
    for x,y in ((10,20),(290,380),(50,100),(150,200)):
        actual=r.transform.apply(x,y);expected=expected_device(x,y,rotation,r.width,r.height)
        assert actual==pytest.approx(expected,abs=1e-8)
        assert r.inverse_transform.apply(*actual)==pytest.approx((x,y),abs=1e-8)
    with Image.open(output/"page-0.png") as image:
        small,provenance=crop_raster(image,r,Box(x0=30.,y0=40.,x1=200.,y1=300.))
        for x,y in ((30.,40.),(200.,300.)):
            px,py=provenance.transform.apply(x,y)
            assert 0<=px<=small.width and 0<=py<=small.height
        small.close()
        with pytest.raises(ContractError,match="INVALID_CROP"):crop_raster(image,r,Box(x0=0.,y0=0.,x1=100.,y1=100.))


def test_composed_planes_soft_mask_and_clip_oracle(harness):
    result,output,_=run_pdf(harness,"scan.pdf")
    page=result.pages[0]
    with Image.open(output/"page-0.png") as image:
        for source,expected in [((50,200),(0,0,255)),((150,200),(0,128,127)),((250,200),(0,0,255))]:
            px,py=page.raster.transform.apply(*source)
            assert image.getpixel((round(px),round(py)))==pytest.approx(expected,abs=1)
    assert len(page.images)==2 and page.raster.kind=="composed_page_raster"
    assert len(page.region_routes)==1 and page.region_routes[0].region.bbox==page.geometry.crop_box
    assert page.raster.embedded_dpi_x is None and page.raster.placement_ppi_x is None
    assert all(im.embedded_dpi is None and not im.independent_evidence for im in page.images)


def test_limits_fail_before_raster_allocation(harness):
    with pytest.raises(ContractError,match="RASTER_PIXEL_LIMIT"):run_pdf(harness,"native.pdf",NativeLimits(max_raster_pixels=100))
    with pytest.raises(ContractError,match="GLYPH_LIMIT"):run_pdf(harness,"native.pdf",NativeLimits(max_glyphs_per_page=2))


def test_multiple_pages_document_router_and_page_limit(harness):
    result,_,_=run_pdf(harness,"multipage.pdf")
    assert result.route=="HYBRID" and [p.route.route for p in result.pages]==["NATIVE","SCANNED"]
    assert [p.geometry.page.physical_number for p in result.pages]==[1,2]
    assert len(result.ocr_requirements)==1 and result.ocr_requirements[0].region.page.physical_number==2
    with pytest.raises(ContractError,match="PAGE_LIMIT"):run_pdf(harness,"multipage.pdf",NativeLimits(max_pages=1))


def test_unsupported_nested_form_routes_to_rendered_ocr_requirement(harness):
    result,_,_=run_pdf(harness,"form.pdf")
    assert result.route=="UNSUPPORTED" and result.ocr_requirements[0].status=="NEEDS_OCR"
    assert "FORM_OBJECT_GEOMETRY_UNRESOLVED" in result.pages[0].risks


def test_malformed_container_is_not_accepted_by_pdfium(harness):
    with pytest.raises(ContractError,match="PDF_OPEN_FAILED"):run_pdf(harness,"malformed.pdf")


def test_metadata_candidates_preserve_evidence_and_do_not_resolve_context(harness):
    result,_,_=run_pdf(harness,"metadata.pdf")
    candidates=result.pages[0].metadata
    assert {c.kind for c in candidates}=={"entity","period","scope","unit","measure","header","footer"}
    assert all(c.state=="UNRESOLVED" and c.evidence_refs and c.region.page.source==result.source for c in candidates)
    assert not result.financial_admission


def test_password_required_is_explicit_and_no_raster_is_produced(harness):
    with pytest.raises(ContractError,match="PDF_PASSWORD_REQUIRED"):run_pdf(harness,"password.pdf")
    assert not list((harness[-1].root/"password.pdf-output").glob("*.png"))
