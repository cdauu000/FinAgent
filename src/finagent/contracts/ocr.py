"""OCR metadata only. No engine, download, evidence admission or financial fact."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, model_validator

from .base import ContractError, FrozenModel, IdText, PositiveInt, SafeError, Sha256, ShortText, VersionText
from .context import ContextBinding, EvidenceRef
from .execution import AttemptRef, Deadline, ExecutionContext, LeaseRef, require_attempt
from .geometry import Box, RasterProvenance, RegionRef
from .native import LocaleProfile, Role
from .identity import ArtifactId, EngineId, ItemId, PrincipalId, ReadingId, RevisionId, SourceRef, TaskId
from .numeric import SourceNumber


def _digest(model: FrozenModel) -> str:
    return hashlib.sha256(json.dumps(model.model_dump(mode="json"),sort_keys=True,
        separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")).hexdigest()


def binding_digest(binding: ContextBinding) -> str:
    """Draft canonical metadata digest, not an output receipt or authorization proof."""
    return _digest(binding)


class ArtifactSpec(FrozenModel):
    artifact_id: ArtifactId
    component: Literal["detector","recognizer","structure","dictionary"]
    sha256: Sha256
    architecture: IdText
    version: VersionText
    lineage_roots: tuple[Sha256, ...] = Field(max_length=32)
    parent_artifacts: tuple[ArtifactId, ...] = Field(max_length=16)
    ancestry_state: Literal["known","unknown"]
    license_ref: IdText
    rights_status: Literal["UNREVIEWED","DEVELOPMENT_ONLY","REVIEWED_SCOPE","REVOKED"]
    source_ref: IdText

    @model_validator(mode="after")
    def lineage(self) -> Self:
        if self.ancestry_state=="known" and not self.lineage_roots:
            raise ValueError("Known ancestry needs explicit root weight identities")
        if len(set(self.lineage_roots))!=len(self.lineage_roots) or len(set(self.parent_artifacts))!=len(self.parent_artifacts):
            raise ValueError("Duplicate ancestry references")
        return self


class BackendSpec(FrozenModel):
    backend_id: IdText
    version: VersionText
    device: Literal["cpu","gpu"]
    os: Literal["win32","linux","darwin"]
    architecture: Literal["AMD64","x86_64","arm64","aarch64"]


class EngineSpec(FrozenModel):
    engine_id: EngineId
    version: VersionText
    backend_id: IdText
    artifact_ids: tuple[ArtifactId, ...] = Field(min_length=1,max_length=16)
    capabilities: tuple[Literal["detect","recognize","layout","table"], ...] = Field(min_length=1,max_length=4)
    status: Literal["candidate","qualified","disabled"]
    qualification_ref: IdText | None

    @model_validator(mode="after")
    def status_consistency(self) -> Self:
        if len(set(self.artifact_ids))!=len(self.artifact_ids) or len(set(self.capabilities))!=len(self.capabilities):
            raise ValueError("Duplicate engine metadata")
        if self.status=="qualified" and self.qualification_ref is None:
            raise ValueError("Qualified status needs an externally verified qualification reference")
        if self.status=="candidate" and self.qualification_ref is not None:
            raise ValueError("Candidate cannot claim qualification")
        return self


class ReadingAncestry(FrozenModel):
    origin_reading_id: ReadingId
    artifact_id: ArtifactId
    artifact_sha256: Sha256
    backend_id: IdText
    cache_parent_reading_id: ReadingId | None = None
    transform_hashes: tuple[Sha256, ...] = Field(max_length=32)


class OcrItem(FrozenModel):
    item_id: ItemId
    region: RegionRef
    printed_code: ShortText | None
    input_raster: RasterProvenance | None = None
    input_variant: Literal["raw","clean"] | None = None
    role: Role | None = None
    locale: LocaleProfile | None = None

    @model_validator(mode="after")
    def input_binding(self) -> Self:
        image=self.input_raster
        if (image is None)!=(self.input_variant is None):raise ValueError("Input raster and variant must be paired")
        if image is not None and (image.page!=self.region.page or image.source_space!=self.region.space.space_id or
                                  not image.source_coverage.contains(self.region.bbox)):
            raise ValueError("Input image must cover exact item source region")
        if (self.role is None)!=(self.locale is None):raise ValueError("Normalization requires explicit role and locale together")
        return self


class OcrTask(FrozenModel):
    task_id: TaskId
    source: SourceRef
    engine_id: EngineId
    attempt: AttemptRef
    deadline: Deadline
    kind: Literal["cell","region"]
    items: tuple[OcrItem, ...] = Field(min_length=1,max_length=256)
    languages: tuple[IdText, ...] = Field(min_length=1,max_length=16)
    parent_attempt: AttemptRef | None = None
    parent_result_sha256: Sha256 | None = None
    parent_job_revision: PositiveInt | None = None

    @model_validator(mode="after")
    def task_consistency(self) -> Self:
        if self.attempt.task_id!=self.task_id or self.attempt.source_revision!=self.source.revision_id:
            raise ValueError("Task/attempt/source revision mismatch")
        if len({i.item_id for i in self.items})!=len(self.items):
            raise ValueError("Duplicate immutable item IDs")
        if any(i.region.page.source!=self.source for i in self.items):
            raise ValueError("Cross-source/tenant batch item")
        parent=self.parent_attempt
        if any(x is not None for x in (parent,self.parent_result_sha256,self.parent_job_revision)):
            if parent is None or self.parent_result_sha256 is None or self.parent_job_revision is None:
                raise ValueError("Parent lineage requires complete committed-result binding")
            if (parent.source_revision!=self.source.revision_id or parent.task_id==self.task_id or parent.attempt_id==self.attempt.attempt_id):
                raise ValueError("OCR task needs a fresh child task and physical attempt")
        return self


class OcrObservation(FrozenModel):
    reading_id: ReadingId
    item_id: ItemId
    attempt: AttemptRef
    region: RegionRef
    engine_id: EngineId
    ancestry: ReadingAncestry
    status: Literal["READ","EMPTY","UNREADABLE","FAILED"]
    raw_text: ShortText | None
    error: SafeError | None
    input_sha256: Sha256 | None = None
    detected_regions: tuple[RegionRef,...] = Field(default=(),max_length=256)

    @model_validator(mode="after")
    def reading_consistency(self) -> Self:
        if any(r.page!=self.region.page or r.space!=self.region.space or not self.region.bbox.contains(r.bbox) for r in self.detected_regions):
            raise ValueError('Detected regions must stay inside the bound source item')
        if self.attempt.source_revision!=self.region.page.source.revision_id:
            raise ValueError("Observation source revision mismatch")
        if self.ancestry.cache_parent_reading_id is None:
            if self.ancestry.origin_reading_id!=self.reading_id:
                raise ValueError("New reading must retain its own origin identity")
        elif self.ancestry.cache_parent_reading_id==self.reading_id:
            raise ValueError("Cache reading cannot be its own parent")
        if self.status=="FAILED":
            if self.error is None or self.raw_text is not None:
                raise ValueError("Failed item needs safe error and no successful reading")
        elif self.error is not None:
            raise ValueError("Successful reading cannot hide an error")
        if self.status=="READ" and not self.raw_text:
            raise ValueError("READ status needs raw text")
        if self.status=="EMPTY" and self.raw_text!="":
            raise ValueError("EMPTY status must preserve literal blank text")
        return self


class OcrBatchResult(FrozenModel):
    task_id: TaskId
    attempt: AttemptRef
    observations: tuple[OcrObservation, ...] = Field(min_length=1,max_length=256)

    @model_validator(mode="after")
    def batch_consistency(self) -> Self:
        if self.task_id!=self.attempt.task_id:
            raise ValueError("Batch task/attempt mismatch")
        if len({o.item_id for o in self.observations})!=len(self.observations) or len({o.reading_id for o in self.observations})!=len(self.observations):
            raise ValueError("Duplicate item or reading IDs")
        return self


class OcrAdapter(Protocol):
    def read(self, task: OcrTask, lease: LeaseRef, ctx: ExecutionContext) -> OcrBatchResult:
        """M2 adapter boundary. No engine implementation is supplied by foundation."""
        ...


class OcrInstalledFile(FrozenModel):
    relative_path: ShortText
    sha256: Sha256
    byte_length: PositiveInt
    artifact_id: ArtifactId | None


class OcrInstallation(FrozenModel):
    installation_id: IdText
    registry_sha256: Sha256
    engine_id: EngineId
    adapter: Literal["paddle_mobile","tesseract"]
    packages: dict[IdText,Annotated[str,Field(min_length=1,max_length=128,pattern=r'^[A-Za-z0-9][A-Za-z0-9.!+_-]*$')]] = Field(min_length=1,max_length=32)
    files: tuple[OcrInstalledFile,...] = Field(min_length=1,max_length=128)
    runtime_version: ShortText
    tesseract_psm: Literal[6,7,10,13] | None = None

    @model_validator(mode="after")
    def unique_files(self) -> Self:
        if self.adapter!='tesseract' and self.tesseract_psm is not None:raise ValueError('Tesseract mode cannot configure another adapter')
        if len({f.relative_path for f in self.files})!=len(self.files):raise ValueError("Duplicate installed file")
        return self


class OcrDispatch(FrozenModel):
    protocol: Literal["ocr-0.1"] = "ocr-0.1"
    task: OcrTask
    lease: LeaseRef
    execution: ExecutionContext
    parent_job_id: IdText
    installation_id: IdText | None
    registry_sha256: Sha256
    purpose: Literal["controlled_synthetic"] = "controlled_synthetic"

    @model_validator(mode="after")
    def dispatch_binding(self) -> Self:
        if self.task.parent_attempt is None or any(i.input_raster is None for i in self.task.items):
            raise ValueError("M2 dispatch requires committed parent lineage and raster inputs")
        require_attempt(self.task.attempt,self.lease.attempt)
        if self.task.source.tenant_id!=self.execution.tenant_id:raise ValueError("Cross-tenant OCR dispatch")
        self.execution.deadline.require_child(self.task.deadline)
        self.lease.expiry.require_child(self.task.deadline)
        return self


class OcrInspectionDispatch(OcrDispatch):
    """Internal worker input for a public technical observation."""

    purpose: Literal["public_dev_inspection"] = "public_dev_inspection"

    @model_validator(mode="after")
    def public_context(self) -> Self:
        if self.execution.source_tier!="public" or self.execution.semantic_policy.root!="public-native-development":
            raise ValueError("Public OCR inspection requires a public technical context")
        return self


class OcrAdmissionDispatch(OcrDispatch):
    """Fresh OCR bound to a committed As-Reported native window."""

    purpose: Literal["as_reported_admission"] = "as_reported_admission"
    crop_boxes: dict[IdText, Box] = Field(default_factory=dict,max_length=32)
    row_items: tuple[IdText,...] = Field(default=(),max_length=32)
    symbol_item: ItemId | None = Field(default=None, exclude_if=lambda item: item is None)

    @model_validator(mode="after")
    def admission_context(self) -> Self:
        if (self.execution.source_tier!="public" or self.execution.semantic_policy.root!="public-development-as-reported-b01-v1"
                or self.installation_id is None or self.task.kind!="cell"
                or any(i.input_variant!="raw" for i in self.task.items)):
            raise ValueError("OCR admission needs an authorized cell dispatch")
        items={item.item_id.root:item for item in self.task.items}
        if self.symbol_item is not None and (self.symbol_item.root not in items
                or self.symbol_item.root in self.row_items or self.task.engine_id.root!="tesseract-vie-eng"
                or items[self.symbol_item.root].role!="amount" or items[self.symbol_item.root].printed_code!="20"
                or items[self.symbol_item.root].region.bbox!=self.crop_boxes.get(
                    self.symbol_item.root,items[self.symbol_item.root].region.bbox)):
            raise ValueError("Symbol capture requires one exact gross-profit cell")
        if (set(self.crop_boxes)-set(items) or not set(self.row_items)<=set(self.crop_boxes)
                or len(set(self.row_items))!=len(self.row_items)
                or self.row_items and self.task.engine_id.root!="tesseract-vie-eng"
                or any(not bounds.contains(items[key].region.bbox) or
                       not items[key].input_raster.source_coverage.contains(bounds) for key,bounds in self.crop_boxes.items())):
            raise ValueError("Recovery crop must preserve the exact logical cell")
        return self


class OcrWorkerResponse(FrozenModel):
    protocol: Literal["ocr-0.1"] = "ocr-0.1"
    attempt: AttemptRef
    dispatch_sha256: Sha256
    status: Literal["OK","UNAVAILABLE","FAILED"]
    result: OcrBatchResult | None
    error_code: IdText | None
    inference_executed: bool
    profile: dict[IdText,float] = Field(default_factory=dict,max_length=24)

    @model_validator(mode="after")
    def response_binding(self) -> Self:
        if (self.status=="OK")!=(self.result is not None):raise ValueError("OCR response outcome mismatch")
        if self.result is not None:
            require_attempt(self.attempt,self.result.attempt)
            if not self.inference_executed or self.error_code is not None:raise ValueError("Readings require actual inference")
        elif self.error_code is None:raise ValueError("Unavailable/failed response needs reason")
        if self.status=="UNAVAILABLE" and self.inference_executed:raise ValueError("Unavailable engine cannot claim inference")
        return self


def validate_batch_result(task: OcrTask, result: OcrBatchResult) -> None:
    require_attempt(task.attempt,result.attempt)
    if task.task_id!=result.task_id:
        raise ContractError("TASK_MISMATCH")
    expected = {item.item_id:item for item in task.items}
    if set(expected)!={o.item_id for o in result.observations}:
        raise ContractError("BATCH_ITEM_MISMATCH")
    for reading in result.observations:
        require_attempt(task.attempt,reading.attempt)
        if reading.region!=expected[reading.item_id].region or reading.engine_id!=task.engine_id:
            raise ContractError("BATCH_SOURCE_MISMATCH")
        image=expected[reading.item_id].input_raster
        if image is not None and reading.input_sha256!=image.sha256:
            raise ContractError("OBSERVATION_INPUT_MISMATCH")


def lineage_relation(a: ReadingAncestry, b: ReadingAncestry,
                     artifacts: tuple[ArtifactSpec, ...]) -> Literal["CORRELATED","UNPROVEN","DISTINCT_LINEAGE_METADATA"]:
    """Metadata classification, never a count of admitted/independent financial votes."""
    if a.origin_reading_id==b.origin_reading_id or a.artifact_sha256==b.artifact_sha256:
        return "CORRELATED"
    by_id = {spec.artifact_id:spec for spec in artifacts}
    x,y = by_id.get(a.artifact_id),by_id.get(b.artifact_id)
    if (x is None or y is None or x.sha256!=a.artifact_sha256 or y.sha256!=b.artifact_sha256
            or x.component!="recognizer" or y.component!="recognizer"
            or x.ancestry_state!="known" or y.ancestry_state!="known"):
        return "UNPROVEN"
    if set(x.lineage_roots)&set(y.lineage_roots):
        return "CORRELATED"
    return "DISTINCT_LINEAGE_METADATA"


class OcrCandidate(FrozenModel):
    candidate_id: IdText
    region: RegionRef
    binding: ContextBinding
    numeric_profile: IdText
    number: SourceNumber
    reading_ids: tuple[ReadingId, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def candidate_consistency(self) -> Self:
        if self.region.page.source!=self.binding.source:
            raise ValueError("Candidate and context use different exact sources")
        if len(set(self.reading_ids))!=len(self.reading_ids):
            raise ValueError("Duplicate candidate reading IDs")
        return self


class CandidateSupport(FrozenModel):
    reading_id: ReadingId
    region: RegionRef
    binding_sha256: Sha256
    number: SourceNumber
    ancestry: ReadingAncestry

    @model_validator(mode="after")
    def support_origin(self) -> Self:
        if self.ancestry.cache_parent_reading_id is None and self.reading_id!=self.ancestry.origin_reading_id:
            raise ValueError("Support must preserve the originating reading identity")
        if self.ancestry.cache_parent_reading_id==self.reading_id:
            raise ValueError("Self-referential cache support")
        return self


class HumanEvidence(FrozenModel):
    review_ref: IdText
    reviewer_id: PrincipalId
    expected_revision: RevisionId
    reason_ref: IdText
    region: RegionRef
    candidate_sha256: Sha256


def candidate_digest(candidate: OcrCandidate) -> str:
    return _digest(candidate)


def _same_source_number(a: SourceNumber, b: SourceNumber) -> bool:
    if a.mark!=b.mark or a.presence!=b.presence:
        return False
    if a.value is None or b.value is None:
        return a.value is b.value
    return a.value.kind==b.value.kind and Decimal(a.value.value)==Decimal(b.value.value)


class EvidenceSupportSet(FrozenModel):
    candidate: OcrCandidate
    path: Literal["ocr","native","human"]
    supports: tuple[CandidateSupport, ...] = Field(max_length=256)
    native_evidence: tuple[EvidenceRef, ...] = Field(max_length=256)
    human_evidence: HumanEvidence | None

    @model_validator(mode="after")
    def bound_support(self) -> Self:
        if self.path=="ocr":
            if not self.supports or self.native_evidence or self.human_evidence is not None:
                raise ValueError("OCR representation needs readings, not a human/native vote")
            ids = tuple(s.reading_id for s in self.supports)
            if len(set(ids))!=len(ids) or set(ids)!=set(self.candidate.reading_ids):
                raise ValueError("Support must be exactly the selected candidate readings")
            digest = binding_digest(self.candidate.binding)
            for support in self.supports:
                if (support.region!=self.candidate.region or support.binding_sha256!=digest
                        or not _same_source_number(support.number,self.candidate.number)):
                    raise ValueError("Support value/sign/mark/geometry/context mismatch")
        elif self.path=="native":
            if self.supports or not self.native_evidence or self.human_evidence is not None:
                raise ValueError("Native proof is a separate evidence path")
            if self.candidate.reading_ids:
                raise ValueError("Native support cannot claim OCR readings")
            if any(e.kind!="native_observation" or e.region!=self.candidate.region for e in self.native_evidence):
                raise ValueError("Native proof must bind the exact source region")
        else:
            h = self.human_evidence
            if self.supports or self.native_evidence or h is None or self.candidate.reading_ids:
                raise ValueError("Human review is separate evidence, never an OCR vote")
            if (h.region!=self.candidate.region or h.expected_revision!=self.candidate.region.page.source.revision_id
                    or h.candidate_sha256!=candidate_digest(self.candidate)):
                raise ValueError("Human evidence needs exact reviewed candidate/source revision")
        return self

    @property
    def admitted(self) -> bool:
        return False  # Representation cannot confer financial admission.


def validate_task_context(task: OcrTask, lease: LeaseRef, ctx: ExecutionContext, *, now_ms: int) -> None:
    """Pure preflight against supplied refs; not current auth, lease authority or OS limits."""
    if task.source.tenant_id!=ctx.tenant_id:
        raise ContractError("TENANT_MISMATCH")
    require_attempt(lease.attempt,task.attempt)
    ctx.deadline.require_child(task.deadline)
    lease.expiry.require_child(task.deadline)
    if lease.expiry.remaining_ms(now_ms=now_ms,clock_id=ctx.deadline.clock_id)==0:
        raise ContractError("LEASE_EXPIRED")
    if task.deadline.remaining_ms(now_ms=now_ms,clock_id=ctx.deadline.clock_id)==0:
        raise ContractError("DEADLINE_EXPIRED")
    if len(task.items)>lease.budget.max_batch_items:
        raise ContractError("RESOURCE_BUDGET_EXCEEDED")
