"""Local machine-readable M5 boundary. Authority stays in ExecutionContext."""
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .analytics import Requirement
from .base import FrozenModel, IdText, Sha256, ShortText
from .context import Period
from .geometry import RegionRef

ToolName = Literal["list_documents","get_document_status","list_periods","get_statement","get_note_table",
    "search_evidence","get_validation_report","compute_ratios","compute_trend","compute_piotroski","compare_periods",
    "get_industry_context","assess_health","request_review","explain_ratio","export_result"]


class Selection(FrozenModel):
    entity: IdText | None = None
    scope: Literal["separate","consolidated"] | None = None
    periods: tuple[Period,...] = Field(default=(),max_length=8)
    cutoff: date | None = None
    policy: Literal["explicit-original","explicit-revision","restatement-known-at-cutoff"] = "explicit-revision"


class ClaimToCheck(FrozenModel):
    target: IdText
    literal: ShortText = Field(max_length=128)
    locale: Literal["vi-VN","en-US"]
    unit: Literal["VND","ratio","percent"]


class AgentRequest(FrozenModel):
    question: ShortText = Field(min_length=1,max_length=512)
    selection: Selection | None = None
    mode: Literal["Strict","Useful"] = "Strict"
    purpose: Literal["interactive","official"] = "interactive"
    claim_to_check: ClaimToCheck | None = None


class PlanStep(FrozenModel):
    step: IdText
    tool: ToolName
    targets: tuple[IdText,...] = Field(default=(),max_length=8)
    depends_on: tuple[IdText,...] = Field(default=(),max_length=8)
    essential: tuple[Requirement,...] = Field(default=(),max_length=128)
    optional: tuple[Requirement,...] = Field(default=(),max_length=128)


class Citation(FrozenModel):
    id: IdText
    snapshot: Sha256
    statement: IdText
    fact: IdText
    support: Sha256
    region: RegionRef


class NumericClaim(FrozenModel):
    id: IdText
    label: IdText
    value: str = Field(max_length=4096,pattern=r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")
    mark: Literal["NUMERIC"] = "NUMERIC"
    sign: Literal["negative","zero","positive"]
    unit: Literal["VND","ratio"]
    entity: IdText
    scope: Literal["separate","consolidated"]
    period: Period
    basis: IdText
    variant: IdText
    manifest: Sha256
    calculation: Sha256 | None = None
    citations: tuple[Citation,...] = Field(min_length=1,max_length=16)


class SemanticClaim(FrozenModel):
    id: IdText
    predicate: Literal["INCREASED","DECREASED","UNCHANGED","NEGATIVE","MATCH","MISMATCH"]
    subject: IdText
    basis: IdText
    periods: tuple[Period,...] = Field(min_length=1,max_length=2)
    variant: IdText
    proof: Sha256
    citations: tuple[Citation,...] = Field(min_length=1,max_length=32)


class ClaimOutcome(FrozenModel):
    target: IdText
    verdict: Literal["ANSWER","CAVEATS","ABSTAIN"]
    reason: IdText
    missing: tuple[Requirement,...] = Field(default=(),max_length=128)
    claim: NumericClaim | None = None
    relation: SemanticClaim | None = None
    warnings: tuple[IdText,...] = Field(default=(),max_length=12)
    details: tuple[IdText,...] = Field(default=(),max_length=48)


class AnswerSet(FrozenModel):
    status: Literal["ANSWER","CAVEATS","ABSTAIN","CLARIFICATION"]
    mode: Literal["Strict","Useful"]
    tier: Literal["public","private","strict_private"]
    manifest: Sha256 | None
    selection: Selection | None
    policy: IdText
    trace: Sha256
    outcomes: tuple[ClaimOutcome,...] = Field(max_length=8)
    next_actions: tuple[IdText,...] = Field(default=(),max_length=12)


class DraftNode(FrozenModel):
    kind: Literal["sequence","section","list","phrase_ref","claim_ref","relation_ref","warning_ref","entity_ref","citation_ref"]
    ref: IdText | None = None
    children: tuple["DraftNode",...] = Field(default=(),max_length=64)

    @model_validator(mode="after")
    def shape(self):
        if self.kind in ("sequence","section","list"):
            if self.ref is not None:
                raise ValueError("Container cannot carry a ref")
        elif self.ref is None or self.children:
            raise ValueError("Leaf requires exactly one ref")
        return self


class AnswerDraft(FrozenModel):
    version: Literal["m5-draft-1"] = "m5-draft-1"
    root: DraftNode
