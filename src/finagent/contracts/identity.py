"""Nominal, immutable IDs and exact source/page references (DATA_MODEL D/D.2)."""
from __future__ import annotations

from typing import Any, Self

from pydantic import ConfigDict, RootModel, model_validator

from .base import FrozenModel, IdText, NonNegativeInt, PositiveInt, Sha256, ShortText


class OpaqueId(RootModel[IdText]):
    model_config = ConfigDict(strict=True, frozen=True, revalidate_instances="always",
                              hide_input_in_errors=True)

    @classmethod
    def model_construct(cls, *args: Any, **kwargs: Any) -> Self:
        raise TypeError("Unvalidated identity construction is not supported")

    def model_copy(self, *, update: dict[str, Any] | None = None, deep: bool = False) -> Self:
        data = {"root": self.root} | (update or {})
        if set(data) != {"root"}:
            raise ValueError("Unknown identity field")
        return type(self).model_validate(data["root"])


class TenantId(OpaqueId): """Tenant identity supplied by the authenticated server boundary."""
class PrincipalId(OpaqueId): """Authenticated principal reference; not authentication proof."""
class DocumentId(OpaqueId): """Logical document identity, independent of filename."""
class SourceId(OpaqueId): """Acquisition/source identity."""
class RevisionId(OpaqueId): """Immutable source revision identity."""
class PageId(OpaqueId): """Page identity, independent of the printed page label."""
class RegionId(OpaqueId): """Source region identity, not a printed statement code."""
class TaskId(OpaqueId): """Logical task identity."""
class ItemId(OpaqueId): """Batch item identity, preserving duplicate/no-code rows."""
class AttemptId(OpaqueId): """Physical attempt identity."""
class ReadingId(OpaqueId): """Immutable originating/cache reading identity."""
class ArtifactId(OpaqueId): """Exact model artifact identity."""
class EngineId(OpaqueId): """Engine bundle identity."""
class LeaseId(OpaqueId): """Resource lease reference, not an allocation authority."""
class PolicyRef(OpaqueId): """Pinned semantic policy reference."""
class RequestId(OpaqueId): """Request correlation identity."""


class SourceRef(FrozenModel):
    tenant_id: TenantId
    document_id: DocumentId
    source_id: SourceId
    revision_id: RevisionId
    sha256: Sha256
    byte_length: PositiveInt


class PageRef(FrozenModel):
    source: SourceRef
    page_id: PageId
    physical_index: NonNegativeInt
    physical_number: PositiveInt
    printed_label: ShortText | None = None

    @model_validator(mode="after")
    def numbering(self) -> Self:
        if self.physical_number != self.physical_index + 1:
            raise ValueError("Physical page number must be the one-based physical index")
        return self
