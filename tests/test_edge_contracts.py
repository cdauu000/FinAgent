"""Boundary cases that protect against silent loss, source fabrication and fake readiness."""
from datetime import date
from decimal import Decimal, localcontext
import hashlib
import json

import pytest
from pydantic import ValidationError

from test_numeric import profile
from test_geometry import raster,page
from test_context import context_data,region
from test_ocr_registry import artifact,backend,engine,ancestry,attempt,task,observation,bundle,document_bytes
from finagent.contracts.base import ContractError,SafeError
from finagent.contracts.identity import TenantId,DocumentId,SourceRef
from finagent.contracts.numeric import (
    IntegerValue,DecimalValue,SourceNumber,parse_integer,parse_decimal,
    checked_add,checked_multiply,checked_divide,classify_token,format_display,
)
from finagent.contracts.geometry import Affine,Box,PageGeometry,Point
from finagent.contracts.context import ContextBinding,FlowPeriod,SourcePrecision,BindingEvidence,EvidenceRef,require_same_context
from finagent.contracts.execution import LeaseRef,Deadline,ResourceBudget
from finagent.contracts.ocr import (
    OcrBatchResult,OcrCandidate,CandidateSupport,EvidenceSupportSet,HumanEvidence,
    lineage_relation,binding_digest,candidate_digest,
)
from finagent.registry import load_registry_json


@pytest.mark.parametrize("a,b,scale,rounding,expected",[
    ("1","2",0,"HALF_EVEN","0"),("3","2",0,"HALF_EVEN","2"),("5","2",0,"HALF_EVEN","2"),
    ("5","2",0,"HALF_UP","3"),("-5","2",0,"HALF_EVEN","-2"),("-5","2",0,"HALF_UP","-3"),
    ("1","8",2,"HALF_EVEN","0.12"),("1","8",2,"HALF_UP","0.13"),
])
def test_division_ties_have_explicit_symmetric_rounding(profile,a,b,scale,rounding,expected):
    p=profile.validated_copy(division_scale=scale,calculation_rounding=rounding)
    assert checked_divide(parse_decimal(a,p),parse_decimal(b,p),p).value.value==expected

def test_magnitude_precision_and_raw_input_limits_are_distinct(profile):
    with pytest.raises(ContractError,match="PRECISION"):
        parse_decimal("999999999999999999999999.12345",profile)
    with pytest.raises(ContractError,match="MAGNITUDE"):
        parse_decimal("101",profile.validated_copy(max_abs="100"))
    p=profile.validated_copy(max_abs="1",division_scale=0)
    with pytest.raises(ContractError,match="MAGNITUDE"):
        checked_divide(parse_decimal("1",p),parse_decimal("0.99",p),p)
    assert classify_token("101",profile.validated_copy(max_abs="100"),measure="amount").issue_code=="MAGNITUDE_OVERFLOW"
    with pytest.raises(ContractError):classify_token("x"*129,profile,measure="amount")
    with pytest.raises(ContractError):classify_token(True,profile,measure="amount")
    with pytest.raises(ContractError):classify_token("1",profile,measure="per_share")
    with pytest.raises(ValidationError):profile.validated_copy(division_scale=9)
    assert checked_multiply(parse_decimal("-2",profile),parse_decimal("0.00",profile),profile).value=="0.00"

@pytest.mark.parametrize("value",["-0","1\n","1e2","1,000","NaN","Infinity"])
def test_direct_numeric_dtos_cannot_bypass_lexical_rules(value):
    with pytest.raises(ValidationError):IntegerValue(value=value)
    with pytest.raises(ValidationError):DecimalValue(value=value,scale=0)

def test_display_rounding_does_not_destroy_exact_source(profile):
    value=parse_decimal("1.255",profile)
    assert format_display(value,profile)=="1.26" and value.value=="1.255"
    assert format_display(parse_integer("-2",profile),profile)=="-2.00"
    with pytest.raises(ValidationError):DecimalValue(value="1.25",scale=1)
    with pytest.raises(ValidationError):DecimalValue(value="-0.00",scale=2)
    with pytest.raises(ValidationError):
        SourceNumber(mark="NUMERIC",presence="PRESENT",raw_text=None,value=IntegerValue(value="1"),
                     precision_kind="unknown",display_increment=None)

@pytest.mark.parametrize("changes",[
    {"mark":"MISSING","raw_text":"x"},{"mark":"BLANK","raw_text":None},
    {"mark":"INVALID","raw_text":"x"},{"precision_kind":"unknown","display_increment":"1"},
    {"precision_kind":"rounded","display_increment":"0"},
    {"precision_kind":"exact","display_increment":"1"},
    {"mark":"DASH","raw_text":"-","presence":"PRESENT"},
])
def test_source_number_does_not_silently_promote_marks(changes):
    base=dict(mark="MISSING",presence="ABSENT",raw_text=None,value=None,precision_kind="unknown",display_increment=None)
    with pytest.raises(ValidationError):SourceNumber(**(base|changes))

def test_frozen_copy_and_nominal_ids_are_checked():
    s=page().source
    assert s.model_copy(deep=True)==s
    assert TenantId("tenant1").model_copy(update={"root":"tenant2"}).root=="tenant2"
    with pytest.raises(ValueError):TenantId("tenant1").model_copy(update={"admin":True})
    with pytest.raises(ValidationError):TenantId("tenant1").model_copy(update={"root":False})
    with pytest.raises(TypeError):TenantId.model_construct()
    with pytest.raises(ValidationError):s.validated_copy(tenant_id=DocumentId("wrong-kind"))
    with pytest.raises(ValidationError):SafeError(code="INVALID",message_key="safe-error",retryable=True,
                                                correlation_id="request1",question="private")

@pytest.mark.parametrize("change",[
    {"source_space":"raster-pixels"},{"composition_refs":()},
    {"kind":"extracted_image_plane"},{"kind":"resampled_raster"},
    {"embedded_dpi_y":None},{"source_coverage":Box(x0=0,y0=0,x1=250,y1=100)},
    {"clip_reason":"reason"},{"clipped":True,"clip_reason":"reason","clip_box":Box(x0=0,y0=0,x1=100,y1=100)},
])
def test_invalid_render_provenance_rejected(change):
    with pytest.raises(ValidationError):raster(**change)

def test_polygon_coverage_and_source_sampling_do_not_add_evidence():
    poly=(Point(x=0,y=0),Point(x=200,y=0),Point(x=0,y=100))
    r=raster(source_coverage_polygon=poly,clipped=True,clip_reason="source-clip",
             clip_box=Box(x0=0,y0=0,x1=200,y1=100))
    assert r.inverse_transform.apply(400,0)==pytest.approx((200,0))
    assert not r.creates_independent_evidence
    assert raster(kind="resampled_raster",parent_raster_hash="c"*64).parent_raster_hash=="c"*64
    with pytest.raises(ValidationError):
        raster(source_coverage_polygon=(Point(x=0,y=0),Point(x=100,y=50),Point(x=200,y=100)))
    with pytest.raises(ValidationError):raster(source_coverage_polygon=poly[:2])
    with pytest.raises(ValidationError):
        raster(source_coverage_polygon=(Point(x=0,y=0),Point(x=150,y=0),Point(x=0,y=100)))

@pytest.mark.parametrize("rotation,width,height",[(True,20,10),(45,20,10),(0,0,1),(0,float("inf"),1)])
def test_invalid_rotation_factory(rotation,width,height):
    with pytest.raises(ContractError):Affine.rotation(rotation,width=width,height=height)

def test_geometry_domain_and_page_rotation_types():
    t=Affine(a=1,b=0,c=0,d=1,e=0,f=0)
    with pytest.raises(ContractError):t.apply(True,0)
    with pytest.raises(ContractError):t.apply(float("nan"),0)
    with pytest.raises(ContractError):Affine(a=2,b=0,c=0,d=2,e=0,f=0).apply(1e9,0)
    with pytest.raises(ValidationError):
        PageGeometry(page=page(),media_box=Box(x0=0,y0=0,x1=200,y1=100),
                     crop_box=Box(x0=0,y0=0,x1=200,y1=100),pdf_rotation=True,display_orientation="landscape")
    with pytest.raises(ValidationError):
        PageGeometry(page=page(),media_box=Box(x0=0,y0=0,x1=200,y1=100),
                     crop_box=Box(x0=0,y0=0,x1=200,y1=100),pdf_rotation=0,display_orientation="portrait")
    with pytest.raises(ValidationError):region().validated_copy(bbox=Box(x0=0,y0=0,x1=201,y1=301))

@pytest.mark.parametrize("change",[
    {"statement_id":None},{"table_id":None},{"row_role":"unknown"},
    {"precision":SourcePrecision(kind="unknown",display_increment=None,evidence_refs=())},
    {"currency":None},{"unit_multiplier":DecimalValue(value="0",scale=0)},
    {"state":"AMBIGUOUS","ambiguities":()},{"state":"CONFLICTING","ambiguities":("scope",)},
])
def test_context_required_semantics_and_state_are_validated(change):
    with pytest.raises(ValidationError):ContextBinding(**(context_data()|change))

def test_context_authority_and_nonmonetary_measures():
    d=context_data()
    with pytest.raises(ValidationError):
        ContextBinding(**(d|{"evidence":d["evidence"][:-1]}))
    wrong=d["evidence"][0].validated_copy(evidence=d["evidence"][0].evidence.validated_copy(
        region=region().validated_copy(page=region().page.validated_copy(source=region().page.source.validated_copy(tenant_id="other-tenant")))))
    with pytest.raises(ValidationError):ContextBinding(**(d|{"evidence":(wrong,)+d["evidence"][1:]}))
    unsupported=ContextBinding(**(d|{"measure":"per_share"}))
    with pytest.raises(ContractError,match="UNSUPPORTED"):require_same_context(unsupported,unsupported)
    with pytest.raises(ValidationError):d["evidence"][0].validated_copy(asserted_value="")
    for precision in (
        dict(kind="unknown",display_increment="1",evidence_refs=()),
        dict(kind="exact",display_increment="1",evidence_refs=("e",)),
    ):
        with pytest.raises(ValidationError):SourcePrecision(**precision)
    with pytest.raises(ValidationError):
        FlowPeriod(start=date(2026,1,1),end=date(2026,3,31),period_type="quarter",fiscal_year=2026)
    with pytest.raises(ValidationError):
        FlowPeriod(start=date(2026,1,1),end=date(2026,12,31),period_type="annual",fiscal_year=2026,quarter=1)

def test_native_and_human_support_paths_are_distinct_and_never_admit():
    c=ContextBinding(**context_data())
    number=SourceNumber(mark="NUMERIC",presence="PRESENT",raw_text="12",value=IntegerValue(value="12"),
                        precision_kind="unknown",display_increment=None)
    candidate=OcrCandidate(candidate_id="candidate1",region=region(),binding=c,numeric_profile="synthetic-profile",
                           number=number,reading_ids=())
    native=EvidenceRef(evidence_id="native1",region=region(),kind="native_observation")
    n=EvidenceSupportSet(candidate=candidate,path="native",supports=(),native_evidence=(native,),human_evidence=None)
    assert not n.admitted
    h=HumanEvidence(review_ref="review1",reviewer_id="reviewer1",expected_revision="revision1",
                    reason_ref="reason1",region=region(),candidate_sha256=candidate_digest(candidate))
    human=EvidenceSupportSet(candidate=candidate,path="human",supports=(),native_evidence=(),human_evidence=h)
    assert not human.admitted
    with pytest.raises(ValidationError):human.validated_copy(human_evidence=h.validated_copy(candidate_sha256="f"*64))
    with pytest.raises(ValidationError):n.validated_copy(native_evidence=(native.validated_copy(kind="synthetic"),))
    with pytest.raises(ValidationError):n.validated_copy(candidate=candidate.validated_copy(reading_ids=("reading1",)))

def test_support_set_cannot_collect_unselected_or_wrong_source_votes():
    c=ContextBinding(**context_data())
    number=SourceNumber(mark="NUMERIC",presence="PRESENT",raw_text="12",value=IntegerValue(value="12"),
                        precision_kind="unknown",display_increment=None)
    candidate=OcrCandidate(candidate_id="candidate1",region=region(),binding=c,numeric_profile="synthetic-profile",
                           number=number,reading_ids=("reading1",))
    s=CandidateSupport(reading_id="reading1",region=region(),binding_sha256=binding_digest(c),number=number,ancestry=ancestry())
    with pytest.raises(ValidationError):
        EvidenceSupportSet(candidate=candidate,path="ocr",supports=(s,s),native_evidence=(),human_evidence=None)
    with pytest.raises(ValidationError):s.validated_copy(ancestry=ancestry("other"))
    with pytest.raises(ValidationError):s.validated_copy(ancestry=ancestry(cache_parent="reading1"))
    with pytest.raises(ValidationError):candidate.validated_copy(reading_ids=("reading1","reading1"))
    with pytest.raises(ValidationError):candidate.validated_copy(region=region().validated_copy(page=region().page.validated_copy(
        source=region().page.source.validated_copy(revision_id="wrong"))))

@pytest.mark.parametrize("status,raw,error",[
    ("READ",None,None),("EMPTY","not blank",None),("FAILED","12",None),
])
def test_observation_status_cannot_hide_failure(status,raw,error):
    with pytest.raises(ValidationError):observation(status=status,raw_text=raw,error=error)

def test_reading_and_task_reference_guards():
    error=SafeError(code="TIMEOUT",message_key="ocr-timeout",retryable=True,correlation_id="request1")
    assert observation(status="FAILED",raw_text=None,error=error).status=="FAILED"
    assert observation(status="EMPTY",raw_text="").raw_text==""
    assert observation(status="UNREADABLE",raw_text=None).raw_text is None
    with pytest.raises(ValidationError):observation(error=error)
    with pytest.raises(ValidationError):observation(ancestry=ancestry(cache_parent="reading1"))
    with pytest.raises(ValidationError):observation(attempt=attempt().validated_copy(source_revision="wrong"))
    with pytest.raises(ValidationError):task().validated_copy(attempt=attempt().validated_copy(task_id="other-task"))
    with pytest.raises(ValidationError):OcrBatchResult(task_id="other",attempt=attempt(),observations=(observation(),))
    with pytest.raises(ValidationError):OcrBatchResult(task_id="task1",attempt=attempt(),observations=(observation(),observation()))

def test_registry_missing_duplicate_ancestry_and_raw_hash_guards():
    with pytest.raises(ValidationError):bundle().validated_copy(artifacts=(artifact(),artifact()))
    with pytest.raises(ValidationError):bundle().validated_copy(backends=())
    with pytest.raises(ValidationError):artifact(parents=("missing",)).validated_copy(ancestry_state="known",lineage_roots=())
    with pytest.raises(ValidationError):bundle().validated_copy(artifacts=(artifact(parents=("missing",)),))
    with pytest.raises(ValidationError):artifact(roots=("b"*64,"b"*64))
    with pytest.raises(ValidationError):engine(status="candidate",qualification_ref="fake")
    with pytest.raises(ContractError):bundle().engine("missing")
    with pytest.raises(ContractError):bundle().numeric_profile("missing")
    raw=document_bytes()
    assert load_registry_json(raw,expected_sha256=hashlib.sha256(raw).hexdigest()).bundle==bundle()
    for data in (True,b"\xff",'{"x":'+("["*2000)+("]"*2000)+'}',"\u00e9"*600000):
        with pytest.raises(ContractError):load_registry_json(data)
    with pytest.raises(ContractError,match="HASH_MISMATCH"):load_registry_json(raw,expected_sha256="invalid")

def test_qualified_metadata_requires_current_external_evidence_for_exact_platform():
    class Verifier:
        def verify_current(self,*args):return True
    q=engine(status="qualified",qualification_ref="synthetic-review-reference")
    b=bundle().validated_copy(engines=(q,))
    with pytest.raises(ContractError,match="PLATFORM"):b.require_engine_ready("engine1",verifier=Verifier())
    with pytest.raises(ContractError,match="RIGHTS"):
        b.require_engine_ready("engine1",verifier=Verifier(),host_os="win32",architecture="AMD64")
    b=b.validated_copy(artifacts=(artifact().validated_copy(rights_status="REVIEWED_SCOPE"),))
    assert b.require_engine_ready("engine1",verifier=Verifier(),host_os="win32",architecture="AMD64")==q
    class Forged:
        def verify_current(self,*args):return "true"
    with pytest.raises(ContractError,match="UNQUALIFIED"):
        b.require_engine_ready("engine1",verifier=Forged(),host_os="win32",architecture="AMD64")
    unknown=b.validated_copy(artifacts=(artifact(state="unknown").validated_copy(rights_status="REVIEWED_SCOPE"),))
    with pytest.raises(ContractError,match="LINEAGE"):
        unknown.require_engine_ready("engine1",verifier=Verifier(),host_os="win32",architecture="AMD64")

def test_registry_observation_artifact_and_capability_refs():
    b=bundle();t=task()
    result=OcrBatchResult(task_id="task1",attempt=attempt(),observations=(
        observation(),observation("item2","reading2",region("region2"))))
    b.validate_observation_refs(t,result)
    wrong=observation(ancestry=ancestry(digest="d"*64))
    with pytest.raises(ContractError,match="ARTIFACT"):
        b.validate_observation_refs(t,result.validated_copy(observations=(wrong,result.observations[1])))
    with pytest.raises(ContractError):b.validated_copy(engines=(engine(capabilities=("detect",)),)).validate_task_refs(t)

def test_lease_identity_is_not_a_resource_authority():
    budget=ResourceBudget(ram_bytes=1000,vram_bytes=0,temp_bytes=0,cache_bytes=0,cpu_slots=1,
                          max_threads=1,max_inflight_pixels=1,max_batch_items=1,max_attempts=1)
    lease=LeaseRef(lease_id="lease1",attempt=attempt(),expiry=Deadline(clock_id="clock1",monotonic_ms=1000),budget=budget)
    assert lease.attempt.epoch==1
    with pytest.raises(ValidationError):lease.validated_copy(lease_id="other")


def test_ocr_task_context_preflight_binds_tenant_deadline_lease_and_batch_budget():
    from finagent.contracts.execution import ExecutionContext
    from finagent.contracts.ocr import validate_task_context
    budget=ResourceBudget(ram_bytes=1000,vram_bytes=0,temp_bytes=0,cache_bytes=0,cpu_slots=1,
                          max_threads=1,max_inflight_pixels=100,max_batch_items=2,max_attempts=1)
    lease=LeaseRef(lease_id="lease1",attempt=attempt(),expiry=Deadline(clock_id="clock1",monotonic_ms=1100),budget=budget)
    ctx=ExecutionContext(tenant_id="tenant1",principal_id="principal1",request_id="request1",
        semantic_policy="policy1",authorizer_ref="authorizer1",source_tier="private",
        deadline=Deadline(clock_id="clock1",monotonic_ms=1200))
    validate_task_context(task(),lease,ctx,now_ms=100)
    with pytest.raises(ContractError,match="TENANT"):
        validate_task_context(task(),lease,ctx.validated_copy(tenant_id="other"),now_ms=100)
    with pytest.raises(ContractError,match="PARENT_DEADLINE"):
        validate_task_context(task(),lease,ctx.validated_copy(deadline=Deadline(clock_id="clock1",monotonic_ms=900)),now_ms=100)
    with pytest.raises(ContractError,match="BUDGET"):
        validate_task_context(task(),lease.validated_copy(budget=budget.validated_copy(max_batch_items=1)),ctx,now_ms=100)
    with pytest.raises(ContractError,match="LEASE_EXPIRED"):
        validate_task_context(task(),lease,ctx,now_ms=1100)
    with pytest.raises(ContractError,match="DEADLINE_EXPIRED"):
        validate_task_context(task(),lease,ctx,now_ms=1050)
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):
        validate_task_context(task(),lease.validated_copy(attempt=attempt(2)),ctx,now_ms=100)
