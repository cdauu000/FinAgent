"""ContextBinding representation/consistency only; no financial mapping resolver."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .base import ContractError, FrozenModel, IdText, ShortText
from .geometry import RegionRef
from .identity import DocumentId, SourceRef
from .numeric import DecimalText, DecimalValue

FiscalYear = Annotated[int, Field(strict=True, ge=1, le=9999)]
Quarter = Annotated[int, Field(strict=True, ge=1, le=4)]
BindingField = Literal["concept","period","scope","measure","currency","unit_multiplier",
                       "precision","basis","row_role","column_role","header_path","continuation"]


class StockPeriod(FrozenModel):
    kind: Literal["stock"] = "stock"
    as_of: date
    fiscal_year: FiscalYear


class FlowPeriod(FrozenModel):
    kind: Literal["flow"] = "flow"
    start: date
    end: date
    period_type: Literal["quarter","ytd","annual","other"]
    fiscal_year: FiscalYear
    quarter: Quarter | None = None
    months: Annotated[int, Field(strict=True, ge=1, le=24)] | None = None

    @model_validator(mode="after")
    def interval(self) -> Self:
        if self.start>self.end:
            raise ValueError("Flow start exceeds end")
        if self.period_type=="quarter" and self.quarter is None:
            raise ValueError("Quarter flow requires an explicit quarter")
        if self.period_type=="annual" and self.quarter is not None:
            raise ValueError("Annual flow cannot also be a quarter")
        return self


Period = Annotated[StockPeriod | FlowPeriod, Field(discriminator="kind")]


class SourcePrecision(FrozenModel):
    kind: Literal["exact","rounded","unknown"]
    display_increment: DecimalText | None
    evidence_refs: tuple[IdText, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def precision_evidence(self) -> Self:
        if self.kind=="rounded":
            if self.display_increment is None or Decimal(self.display_increment)<=0 or not self.evidence_refs:
                raise ValueError("Rounded precision requires positive increment and source evidence")
        elif self.kind=="exact":
            if self.display_increment!="0" or not self.evidence_refs:
                raise ValueError("Exact precision needs zero quantization loss and source evidence")
        elif self.display_increment is not None:
            raise ValueError("Unknown precision cannot invent a display increment")
        return self


class EvidenceRef(FrozenModel):
    evidence_id: IdText
    region: RegionRef
    kind: Literal["synthetic","native_observation","ocr_observation","human_review"]


class BindingEvidence(FrozenModel):
    field: BindingField
    level: Literal["document","statement","table","subtable","header","row","column","cell"]
    evidence: EvidenceRef
    # Preserved assertion text, NOT an executable resolver or independently proved semantics.
    asserted_value: ShortText
    disposition: Literal["supports","opposes"]

    @model_validator(mode="after")
    def nonempty_assertion(self) -> Self:
        if not self.asserted_value:
            raise ValueError("Binding evidence requires an explicit assertion")
        return self


class ContextBinding(FrozenModel):
    source: SourceRef
    document_id: DocumentId
    statement_id: IdText | None
    table_id: IdText | None
    subtable_id: IdText | None
    header_path: tuple[IdText, ...] = Field(max_length=32)
    row_id: IdText | None
    column_id: IdText | None
    row_role: Literal["opening","movement","closing","total","memo","detail","label","unknown"] | None
    column_role: Literal["code","note","value","cost","book","repayable","percent","count","label","unknown"] | None
    concept: IdText | None
    period: Period | None
    scope: Literal["separate","consolidated"] | None
    measure: Literal["amount","count","ratio","per_share","metadata_range","unsupported"] | None
    currency: Annotated[str, Field(strict=True, pattern=r"^[A-Z]{3}$")] | None
    unit_multiplier: DecimalValue | None
    precision: SourcePrecision | None
    basis: IdText | None
    state: Literal["RESOLVED","AMBIGUOUS","CONFLICTING","UNKNOWN"]
    ambiguities: tuple[BindingField, ...] = Field(max_length=12)
    evidence: tuple[BindingEvidence, ...] = Field(max_length=256)

    @model_validator(mode="after")
    def consistent_binding(self) -> Self:
        if self.document_id != self.source.document_id:
            raise ValueError("Document/source identity mismatch")
        if self.subtable_id is not None and self.table_id is None:
            raise ValueError("Orphan subtable context")
        if self.table_id is not None and self.statement_id is None:
            raise ValueError("Orphan table context")
        if any(e.evidence.region.page.source!=self.source for e in self.evidence):
            raise ValueError("Binding evidence must match exact tenant/source revision")
        if self.measure in ("count","ratio","metadata_range") and self.currency is not None:
            raise ValueError("Nonmonetary measure cannot be coerced into a currency")
        if self.unit_multiplier is not None and self.unit_multiplier.as_decimal()<=0:
            raise ValueError("Unit multiplier must be positive")
        opposed = any(e.disposition=="opposes" for e in self.evidence)
        if self.state=="RESOLVED":
            required = ("statement_id","table_id","row_id","column_id","row_role","column_role",
                        "concept","period","scope","measure","unit_multiplier","precision","basis")
            if any(getattr(self,k) is None for k in required) or self.ambiguities or opposed:
                raise ValueError("Resolved binding cannot hide missing or opposing evidence")
            if self.row_role=="unknown" or self.column_role=="unknown" or self.precision.kind=="unknown":
                raise ValueError("Resolved binding cannot default unknown semantics")
            fields = {"concept","period","scope","measure","unit_multiplier",
                      "precision","basis","row_role","column_role"}
            if self.measure in ("amount","per_share"):
                if self.currency is None:
                    raise ValueError("Monetary context needs a currency")
                fields.add("currency")
            supported = {e.field for e in self.evidence if e.disposition=="supports"}
            if not fields<=supported:
                raise ValueError("Resolved binding needs per-field evidence references")
        elif self.state in ("AMBIGUOUS","CONFLICTING") and not self.ambiguities:
            raise ValueError("Unresolved binding must identify ambiguous fields")
        if self.state=="CONFLICTING" and not opposed:
            raise ValueError("Conflicting context must retain opposing evidence")
        if self.state!="CONFLICTING" and opposed:
            raise ValueError("Opposing evidence requires explicit conflicting state")
        return self

    @property
    def is_supported_measure(self) -> bool:
        return self.measure in ("amount","count","ratio") and (
            self.measure!="amount" or self.currency=="VND")


def require_same_context(a: ContextBinding, b: ContextBinding) -> None:
    """Pure compatibility check; no revision/period selection, bridges or admission."""
    if a.state!="RESOLVED" or b.state!="RESOLVED":
        raise ContractError("UNRESOLVED_CONTEXT")
    fields = ("scope","period","measure","currency","unit_multiplier","basis")
    if any(getattr(a,f)!=getattr(b,f) for f in fields):
        raise ContractError("CONTEXT_MISMATCH")
    if not a.is_supported_measure or not b.is_supported_measure:
        raise ContractError("UNSUPPORTED_MEASURE")
