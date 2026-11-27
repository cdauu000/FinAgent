"""Synthetic registry/reading metadata; no OCR runtime or model qualification."""
import json

import pytest
from pydantic import ValidationError

from test_context import region, context_data
from finagent.contracts.context import ContextBinding
from finagent.contracts.execution import AttemptRef, Deadline
from finagent.contracts.numeric import IntegerValue, SourceNumber
from finagent.contracts.ocr import (
    ArtifactSpec, BackendSpec, EngineSpec, ReadingAncestry, OcrItem, OcrTask,
    OcrObservation, OcrBatchResult, OcrCandidate, CandidateSupport, EvidenceSupportSet,
    lineage_relation, validate_batch_result, binding_digest,
)
from finagent.contracts.base import ContractError
from finagent.registry import RegistryBundle, RegistryDocument, load_registry_json, bundle_digest


def artifact(name="artifact1",digest="b"*64,roots=None,parents=(),state="known"):
    return ArtifactSpec(artifact_id=name,component="recognizer",sha256=digest,architecture="synthetic-rec",
        version="0.1.0",lineage_roots=(digest,) if roots is None and state=="known" else roots or (),
        parent_artifacts=parents,ancestry_state=state,license_ref="synthetic-rights",
        rights_status="DEVELOPMENT_ONLY",source_ref="synthetic-source")


def backend():
    return BackendSpec(backend_id="backend1",version="0.1.0",device="cpu",os="win32",architecture="AMD64")


def engine(**updates):
    return EngineSpec(**(dict(engine_id="engine1",version="0.1.0",backend_id="backend1",
        artifact_ids=("artifact1",),capabilities=("recognize",),status="candidate",qualification_ref=None)|updates))


def ancestry(reading="reading1",origin=None,artifact_id="artifact1",digest="b"*64,backend_id="backend1",cache_parent=None):
    return ReadingAncestry(origin_reading_id=origin or reading,artifact_id=artifact_id,
        artifact_sha256=digest,backend_id=backend_id,cache_parent_reading_id=cache_parent,
        transform_hashes=())


def attempt(epoch=1):
    return AttemptRef(task_id="task1",attempt_id="attempt1",epoch=epoch,lease_id="lease1",
                      owner_id="worker1",source_revision="revision1")


def task():
    return OcrTask(task_id="task1",source=region().page.source,engine_id="engine1",attempt=attempt(),
        deadline=Deadline(clock_id="clock1",monotonic_ms=1000),kind="cell",
        items=(OcrItem(item_id="item1",region=region(),printed_code=None),
               OcrItem(item_id="item2",region=region("region2"),printed_code=None)),
        languages=("synthetic-language",))


def observation(item="item1",reading="reading1",reg=None,**updates):
    return OcrObservation(**(dict(reading_id=reading,item_id=item,attempt=attempt(),
        region=reg or region(),engine_id="engine1",ancestry=ancestry(reading),
        status="READ",raw_text="12",error=None)|updates))


def bundle():
    return RegistryBundle(schema_version="0.1.0",bundle_id="synthetic-registry",version="0.1.0",
        numeric_profiles=(),backends=(backend(),),artifacts=(artifact(),),engines=(engine(),))


def document_bytes(b=None):
    b=b or bundle()
    return RegistryDocument(bundle=b,content_sha256=bundle_digest(b)).model_dump_json().encode()


def test_unknown_lineage_repeat_cache_and_same_weights_backend():
    a=ancestry()
    assert lineage_relation(a,ancestry("reading2",backend_id="other-backend"),(artifact(),))=="CORRELATED"
    cached=ancestry("cache-reading",origin="reading1",cache_parent="reading1")
    assert lineage_relation(a,cached,(artifact(),))=="CORRELATED"
    unknown=artifact("artifact2","c"*64,state="unknown")
    other=ancestry("reading3",artifact_id="artifact2",digest="c"*64)
    assert lineage_relation(a,other,(artifact(),unknown))=="UNPROVEN"
    known=artifact("artifact2","c"*64)
    assert lineage_relation(a,other,(artifact(),known))=="DISTINCT_LINEAGE_METADATA"

def test_converted_weights_retain_ancestor():
    converted=artifact("converted","c"*64,roots=("b"*64,),parents=("artifact1",))
    rel=lineage_relation(ancestry(),ancestry("reading2",artifact_id="converted",digest="c"*64),(artifact(),converted))
    assert rel=="CORRELATED"

def test_batch_ids_duplicate_codes_and_stale_attempt():
    t=task()
    assert t.items[0].printed_code is None and t.items[1].printed_code is None
    result=OcrBatchResult(task_id="task1",attempt=attempt(),
        observations=(observation(),observation("item2","reading2",region("region2"))))
    validate_batch_result(t,result)
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):
        validate_batch_result(t,result.validated_copy(attempt=attempt(2)))
    with pytest.raises(ValidationError):t.validated_copy(items=(t.items[0],t.items[0]))
    with pytest.raises(ContractError):
        validate_batch_result(t,result.validated_copy(observations=(result.observations[0],)))
    with pytest.raises(ContractError):
        validate_batch_result(t,result.validated_copy(observations=(observation(raw_text="x",reg=region("wrong")),result.observations[1])))

def test_observation_cannot_be_fact_or_hide_failed_item():
    for field in ("admitted","fact_id","grade"):
        with pytest.raises(ValidationError):
            observation(**{field:True})
    with pytest.raises(ValidationError):
        observation(status="FAILED",raw_text=None,error=None)
    with pytest.raises(ValidationError):
        observation(ancestry=ancestry("reading1",origin="different"))

def test_support_set_binds_selected_value_geometry_context_and_lineage():
    c=ContextBinding(**context_data())
    number=SourceNumber(mark="NUMERIC",presence="PRESENT",raw_text="12",value=IntegerValue(value="12"),
                        precision_kind="unknown",display_increment=None)
    candidate=OcrCandidate(candidate_id="candidate1",region=region(),binding=c,numeric_profile="synthetic-profile",
                           number=number,reading_ids=("reading1",))
    support=CandidateSupport(reading_id="reading1",region=region(),binding_sha256=binding_digest(c),
                             number=number,ancestry=ancestry())
    rep=EvidenceSupportSet(candidate=candidate,path="ocr",supports=(support,),native_evidence=(),human_evidence=None)
    assert rep.path=="ocr" and not rep.admitted
    with pytest.raises(ValidationError):rep.validated_copy(supports=(support.validated_copy(binding_sha256="c"*64),))
    wrong=number.validated_copy(value=IntegerValue(value="-12"),presence="NEGATIVE")
    with pytest.raises(ValidationError):rep.validated_copy(supports=(support.validated_copy(number=wrong),))
    with pytest.raises(ValidationError):rep.validated_copy(path="human")  # Not an OCR vote/auto review.

def test_registry_hash_strict_fields_missing_refs_and_qualification():
    raw=document_bytes()
    registry=load_registry_json(raw)
    assert registry.bundle.engines[0].status=="candidate"
    with pytest.raises(ContractError,match="UNQUALIFIED"):
        registry.bundle.require_engine_ready("engine1",verifier=None)
    bad=json.loads(raw);bad["bundle"]["engines"][0]["python"]="__import__('os')"
    with pytest.raises(ContractError):load_registry_json(json.dumps(bad))
    bad=json.loads(raw);bad["content_sha256"]="0"*64
    with pytest.raises(ContractError,match="HASH_MISMATCH"):load_registry_json(json.dumps(bad))
    with pytest.raises(ValidationError):bundle().validated_copy(engines=(engine(backend_id="missing"),))
    with pytest.raises(ValidationError):engine(status="qualified")
    with pytest.raises(ContractError):load_registry_json('{"bundle":{},"bundle":{}}')

def test_registry_reference_cycles_and_parent_lineage():
    a=artifact(parents=("artifact2",),roots=("b"*64,))
    b=artifact("artifact2","c"*64,parents=("artifact1",),roots=("b"*64,))
    with pytest.raises(ValidationError):bundle().validated_copy(artifacts=(a,b))
    bad=artifact("converted","c"*64,parents=("artifact1",),roots=("c"*64,))
    with pytest.raises(ValidationError):bundle().validated_copy(artifacts=(artifact(),bad))

@pytest.mark.security
def test_registry_no_eval_or_network_config():
    for raw in ('{"__class__":"object"}','{"callable":"os.system"}','NaN','[]','{"x":Infinity}'):
        with pytest.raises(ContractError):load_registry_json(raw)
    with pytest.raises(ContractError):load_registry_json(b" "*1_048_577)
