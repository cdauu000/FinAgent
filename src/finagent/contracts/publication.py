"""Pinned publication references consumed by snapshot and outbox readers."""
from typing import Literal

from .base import FrozenModel, PositiveInt, Sha256
from .identity import SourceRef


class SnapshotRef(FrozenModel):
    namespace: Literal["controlled-synthetic-m3"]
    source: SourceRef
    revision: PositiveInt
    sha256: Sha256


class PublicDevSnapshotRef(SnapshotRef):
    namespace: Literal["public-development-m3"]
