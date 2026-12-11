"""M1 transport contracts. Observations/candidates never constitute financial admission."""
from __future__ import annotations

from hashlib import sha256
from typing import Annotated, Literal, Self
from pydantic import Field, model_validator

from .base import FrozenModel, IdText, NonNegativeInt, PositiveInt, Sha256, ShortText
from .context import ContextBinding
from .execution import AttemptRef, ExecutionContext, ResourceBudget
from .geometry import Affine, Box, CoordinateSpace, PageGeometry, RasterProvenance, RegionRef
from .identity import PageRef, SourceRef
from .numeric import SourceNumber

Role = Literal["amount","ratio","count","date","duration","statement_code","note_reference",
               "header","footer","metadata","unknown","per_share"]


class LocaleProfile(FrozenModel):
    locale: Literal["vi-VN","en-US"]
    purpose: Literal["development","synthetic"] = "development"
    parentheses_negative: bool = True


class NormalizedToken(FrozenModel):
    raw_text: ShortText | None
    role: Role
    status: Literal["NUMERIC","MARK","METADATA","INVALID","AMBIGUOUS","UNSUPPORTED"]
    number: SourceNumber | None
    reasons: tuple[IdText,...] = Field(max_length=16)

    @model_validator(mode="after")
    def token_semantics(self) -> Self:
        if self.number is not None and self.number.raw_text!=self.raw_text:raise ValueError("Normalized token loses raw source")
        if self.status=="NUMERIC" and (self.number is None or self.number.mark!="NUMERIC" or self.role not in ("amount","count","ratio")):
            raise ValueError("Numeric token requires numeric measure and source value")
        if self.status!="NUMERIC" and self.number is not None and self.number.mark=="NUMERIC":raise ValueError("Non-numeric status cannot carry a numeric value")
        return self


class IngestResult(FrozenModel):
    state: Literal["ACCEPTED","DUPLICATE","REJECTED","QUARANTINED"]
    source: SourceRef | None
    reason: IdText
    quarantine_id: IdText | None = None


class NativeLimits(FrozenModel):
    max_source_bytes: Annotated[int,Field(strict=True,ge=1,le=8_000_000)] = 8_000_000
    max_pages: Annotated[int,Field(strict=True,ge=1,le=32)] = 32
    max_glyphs_per_page: Annotated[int,Field(strict=True,ge=1,le=30_000)] = 30_000
    max_objects_per_page: Annotated[int,Field(strict=True,ge=1,le=4_096)] = 4_096
    max_raster_pixels: Annotated[int,Field(strict=True,ge=1,le=8_000_000)] = 8_000_000
    max_output_bytes: Annotated[int,Field(strict=True,ge=1,le=12_000_000)] = 12_000_000
    render_dpi: Annotated[int,Field(strict=True,ge=36,le=300)] = 96


class Glyph(FrozenModel):
    glyph_id: IdText
    index: NonNegativeInt
    raw_text: Annotated[str,Field(strict=True,max_length=4)]
    bbox: Box | None
    font_name: ShortText | None
    font_size: Annotated[float,Field(strict=True,ge=0,le=1e9,allow_inf_nan=False)]
    hidden: bool
    administrative: bool


class TextSpan(FrozenModel):
    span_id: IdText
    raw_text: ShortText
    region: RegionRef
    glyph_ids: tuple[IdText,...] = Field(min_length=1,max_length=30_000)
    order: NonNegativeInt
    hidden: bool
    administrative: bool


class ImageOccurrence(FrozenModel):
    occurrence_id: IdText
    bbox: Box
    matrix: Affine
    pixel_width: PositiveInt
    pixel_height: PositiveInt
    placement_ppi_x: float
    placement_ppi_y: float
    embedded_dpi: None = None
    clipping: Literal["unknown"] = "unknown"
    independent_evidence: Literal[False] = False


class RouteDecision(FrozenModel):
    page: PageRef
    region: RegionRef | None = None
    route: Literal["NATIVE","SCANNED","HYBRID","UNSUPPORTED","AMBIGUOUS"]
    reasons: tuple[IdText,...] = Field(min_length=1,max_length=32)
    required_capabilities: tuple[IdText,...] = Field(max_length=16)
    evidence_refs: tuple[IdText,...] = Field(max_length=30_000)
    extraction_plan: tuple[IdText,...] = Field(min_length=1,max_length=16)
    body_glyphs: NonNegativeInt
    body_bbox_coverage: Annotated[float,Field(strict=True,ge=0,le=1)]

    @model_validator(mode="after")
    def region_source(self) -> Self:
        if self.region is not None and self.region.page!=self.page:raise ValueError("Route region/page mismatch")
        return self


class NativeCell(FrozenModel):
    cell_id: IdText
    row_id: IdText
    column_id: IdText
    region: RegionRef
    raw_text: ShortText
    word_ids: tuple[IdText,...] = Field(min_length=1,max_length=1024)
    header_candidate: bool
    role_candidates: tuple[Role,...] = Field(min_length=1,max_length=12)
    state: Literal["UNRESOLVED","AMBIGUOUS"]
    context: ContextBinding


class TableCandidate(FrozenModel):
    table_id: IdText
    region: RegionRef
    row_ids: tuple[IdText,...] = Field(min_length=2,max_length=1000)
    column_ids: tuple[IdText,...] = Field(min_length=2,max_length=128)
    cells: tuple[NativeCell,...] = Field(min_length=4,max_length=10_000)
    state: Literal["UNRESOLVED"] = "UNRESOLVED"


class MetadataCandidate(FrozenModel):
    kind: Literal["entity","period","scope","unit","measure","header","footer"]
    raw_text: ShortText
    region: RegionRef
    evidence_refs: tuple[IdText,...] = Field(min_length=1,max_length=1024)
    state: Literal["UNRESOLVED"] = "UNRESOLVED"


class PageInspection(FrozenModel):
    geometry: PageGeometry
    source_space: CoordinateSpace
    raw_text: Annotated[str,Field(strict=True,max_length=120_000)]
    glyphs: tuple[Glyph,...] = Field(max_length=30_000)
    words: tuple[TextSpan,...] = Field(max_length=30_000)
    lines: tuple[TextSpan,...] = Field(max_length=30_000)
    images: tuple[ImageOccurrence,...] = Field(max_length=4_096)
    annotation_boxes: tuple[Box,...] = Field(max_length=4_096)
    risks: tuple[IdText,...] = Field(max_length=32)
    route: RouteDecision
    region_routes: tuple[RouteDecision,...] = Field(default=(),max_length=256)
    tables: tuple[TableCandidate,...] = Field(max_length=128)
    metadata: tuple[MetadataCandidate,...] = Field(default=(),max_length=1024)
    raster: RasterProvenance
    renderer: IdText


class OcrRequirement(FrozenModel):
    status: Literal["NEEDS_OCR"] = "NEEDS_OCR"
    task_id: IdText
    item_id: IdText
    source: SourceRef
    region: RegionRef
    raster: RasterProvenance
    attempt: AttemptRef
    execution: ExecutionContext
    budget: ResourceBudget
    required_capabilities: tuple[IdText,...] = Field(min_length=1,max_length=16)
    reasons: tuple[IdText,...] = Field(min_length=1,max_length=32)
    context_state: Literal["UNRESOLVED"] = "UNRESOLVED"
    engine_available: Literal[False] = False

    @model_validator(mode="after")
    def same_source(self) -> Self:
        if (self.region.page.source!=self.source or self.raster.page!=self.region.page or
                self.attempt.source_revision!=self.source.revision_id or self.execution.tenant_id!=self.source.tenant_id or
                not self.raster.source_coverage.contains(self.region.bbox)):
            raise ValueError("OCR handoff must bind exact source, page, region and execution")
        return self


class NativeResult(FrozenModel):
    source: SourceRef
    format: Literal["PDF"] = "PDF"
    encrypted: bool
    password_status: Literal["NOT_REQUIRED"] = "NOT_REQUIRED"
    pages: tuple[PageInspection,...] = Field(min_length=1,max_length=32)
    route: Literal["NATIVE","SCANNED","HYBRID","UNSUPPORTED","AMBIGUOUS"]
    ocr_requirements: tuple[OcrRequirement,...] = Field(max_length=32)
    financial_admission: Literal[False] = False
    profile: dict[IdText,Annotated[float,Field(ge=0,allow_inf_nan=False)]] = Field(max_length=32)

    @property
    def first_page_index(self):
        return 0

    @model_validator(mode="after")
    def provenance_bindings(self) -> Self:
        for index,p in enumerate(self.pages,self.first_page_index):
            page=p.geometry.page
            if (page.source!=self.source or page.physical_index!=index or p.raster.page!=page or p.route.page!=page or
                    p.raster.source_space!=p.source_space.space_id or p.raster.source_coverage!=p.geometry.crop_box):
                raise ValueError("Page/raster/route source identity mismatch")
            if any(w.region.page!=page for w in (*p.words,*p.lines)):
                raise ValueError("Native span source mismatch")
            if any(r.page!=page for r in p.region_routes) or any(m.region.page!=page for m in p.metadata):
                raise ValueError("Region routing/metadata source mismatch")
            for table in p.tables:
                if table.region.page!=page or any(c.region.page!=page or c.context.source!=self.source for c in table.cells):
                    raise ValueError("Table source mismatch")
        if any(h.source!=self.source or h.region.page not in tuple(p.geometry.page for p in self.pages) for h in self.ocr_requirements):
            raise ValueError("OCR requirement source mismatch")
        return self


class NativeWindow(FrozenModel):
    start: NonNegativeInt
    count: Annotated[int,Field(strict=True,ge=1,le=32)]

    def resource(self,source):
        pin=sha256((source.model_dump_json()+self.model_dump_json()).encode()).hexdigest()
        return "native-window-"+pin


class NativeWindowResult(NativeResult):
    window: NativeWindow
    source_page_count: PositiveInt

    @property
    def first_page_index(self):
        return self.window.start

    @model_validator(mode="after")
    def matches_window(self):
        if len(self.pages)!=self.window.count or self.first_page_index+self.window.count>self.source_page_count:
            raise ValueError("Native result does not match requested window")
        return self


class JobRecord(FrozenModel):
    job_id: IdText
    source: SourceRef
    request_hash: Sha256
    revision: PositiveInt
    stage: Literal["INGESTED","NATIVE","OCR"]
    state: Literal["QUEUED","RUNNING","COMPLETED","PARTIAL","FAILED","CANCELLED"]
    attempt: AttemptRef | None
    error_code: IdText | None = None
    result_sha256: Sha256 | None = None

    @model_validator(mode="after")
    def committed_result(self) -> Self:
        if (self.state in ("COMPLETED","PARTIAL"))!=(self.result_sha256 is not None):raise ValueError("Committed job requires exact result hash")
        if self.state=="FAILED" and self.error_code is None:raise ValueError("Failed job needs a safe error code")
        return self


class WorkerRequest(FrozenModel):
    protocol: Literal["m1.0"] = "m1.0"
    source: SourceRef
    execution: ExecutionContext
    attempt: AttemptRef
    budget: ResourceBudget
    limits: NativeLimits

    @model_validator(mode="after")
    def binds(self) -> Self:
        if self.source.tenant_id!=self.execution.tenant_id or self.source.revision_id!=self.attempt.source_revision:
            raise ValueError("Worker source/execution/attempt mismatch")
        return self


class WorkerResponse(FrozenModel):
    protocol: Literal["m1.0"] = "m1.0"
    attempt: AttemptRef
    status: Literal["OK","FAILED"]
    result: NativeResult | None
    error_code: IdText | None

    @model_validator(mode="after")
    def outcome(self) -> Self:
        if (self.status=="OK")!=(self.result is not None) or (self.status=="FAILED")!=(self.error_code is not None):
            raise ValueError("Worker outcome mismatch")
        return self


class NativeWindowRequest(WorkerRequest):
    window: NativeWindow

    @model_validator(mode="after")
    def matches_budget(self):
        if self.window.count>min(self.limits.max_pages,self.budget.max_batch_items):
            raise ValueError("Native window exceeds authorized page budget")
        return self


class NativeWindowResponse(WorkerResponse):
    result: NativeWindowResult | None
