"""Consumed analytics inputs pinned to canonical publication and source evidence."""
from datetime import date
from typing import Literal
from pydantic import Field, model_validator

from .base import FrozenModel, IdText, Sha256, ShortText
from .context import ContextBinding, EvidenceRef, Period, RegionRef, SourcePrecision
from .numeric import DecimalValue
from .publication import PublicDevSnapshotRef, SnapshotRef


class Requirement(FrozenModel):
    concept: IdText
    period: Period


class Availability(FrozenModel):
    snapshot: SnapshotRef
    published: date | None
    effective: date
    ingested: date
    evidence: IdText
    replaces: Sha256 | None = None


class AnalyticsFact(FrozenModel):
    snapshot: SnapshotRef
    fact_id: IdText
    concept: IdText
    statement: IdText
    entity: IdText
    scope: Literal["separate","consolidated"]
    period: Period
    currency: IdText
    multiplier: DecimalValue
    basis: IdText
    role: IdText
    precision: SourcePrecision
    value: DecimalValue
    grade: Literal["A","B"]
    region: RegionRef
    support: Sha256


class MultiPeriodSnapshotManifest(FrozenModel):
    tenant: IdText
    entity: IdText
    scope: Literal["separate","consolidated"]
    cutoff: date
    selection: Literal["explicit-original","explicit-revision","restatement-known-at-cutoff"]
    knowledge_basis: Literal["publication","ingestion"]
    selection_version: Literal["1.0.0"] = "1.0.0"
    requirements: tuple[Requirement,...] = Field(min_length=1,max_length=128)
    selected: tuple[Availability,...] = Field(max_length=16)
    facts: tuple[AnalyticsFact,...] = Field(max_length=128)
    unresolved: tuple[tuple[Requirement,Literal["MISSING","BLOCKED","CONFLICT"]],...] = Field(max_length=128)
    template_sha256: Sha256 | None
    rules_sha256: Sha256 | None
    profile_sha256: Sha256
    definitions_sha256: Sha256
    sha256: Sha256


class PublicDevAvailability(Availability):
    snapshot: PublicDevSnapshotRef


class PublicDevAnalyticsFact(AnalyticsFact):
    snapshot: PublicDevSnapshotRef


class PublicDevSnapshotManifest(MultiPeriodSnapshotManifest):
    selected: tuple[PublicDevAvailability,...] = Field(max_length=16)
    facts: tuple[PublicDevAnalyticsFact,...] = Field(max_length=128)


class AsReportedBasis(FrozenModel):
    basis: Literal["as-reported"] = "as-reported"
    version: Literal["as-reported-b01-1.0","as-reported-b02-1.0"] = "as-reported-b01-1.0"
    pre_presentation_precision: SourcePrecision
    display_increment: DecimalValue | None = None
    display_evidence: EvidenceRef | None = None

    @model_validator(mode="after")
    def check_increment(self):
        if (self.display_increment is None)!=(self.display_evidence is None) or (
                self.display_increment is not None and self.display_increment.as_decimal()<=0):
            raise ValueError("Display increment needs positive source-backed evidence")
        return self


class AsReportedCell(FrozenModel):
    item_id: IdText
    printed_code: ShortText
    region: RegionRef
    context: ContextBinding
    reporting: AsReportedBasis

    @model_validator(mode="after")
    def known_reported_context(self):
        binding=self.context
        required={"concept","period","scope","measure","unit_multiplier","basis","row_role","column_role","currency"}
        proofs={(e.field,e.asserted_value) for e in binding.evidence if e.disposition=="supports"}
        if (binding.source!=self.region.page.source or binding.statement_id!="B01"
                or self.reporting.version!="as-reported-b01-1.0"
                or any(getattr(binding,k) is None for k in (
                    "table_id","row_id","column_id","period","concept","scope","measure","currency","unit_multiplier","basis"))
                or binding.state!="AMBIGUOUS" or binding.ambiguities!=("precision",)
                or binding.precision is None or binding.precision.kind!="unknown"
                or self.reporting.pre_presentation_precision!=binding.precision
                or not required<={field for field,_ in proofs}
                or ("concept",self.printed_code) not in proofs
                or any((field,str(getattr(binding,field))) not in proofs for field in
                       ("scope","basis","currency","measure","concept","row_role","column_role"))
                or ("unit_multiplier",binding.unit_multiplier.value) not in proofs
                or binding.row_role not in ("total","detail","closing") or binding.column_role!="value"
                or self.reporting.display_evidence is not None and self.reporting.display_evidence.region.page.source!=binding.source):
            raise ValueError("Incomplete or opposing as-reported context")
        return self


class AsReportedAnalyticsFact(PublicDevAnalyticsFact):
    reporting: AsReportedBasis


class AsReportedSnapshotManifest(PublicDevSnapshotManifest):
    reporting: AsReportedBasis
    facts: tuple[AsReportedAnalyticsFact,...] = Field(max_length=128)
