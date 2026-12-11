"""Bounded declarative registry loader. No import, eval, file paths, sockets or downloads."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Literal, Protocol, Self

from pydantic import Field, ValidationError, model_validator

from .contracts.base import ContractError, FrozenModel, IdText, Sha256, VersionText
from .contracts.numeric import NumericProfile
from .contracts.ocr import (
    ArtifactSpec, BackendSpec, EngineSpec, OcrTask, OcrBatchResult, validate_batch_result,
)


class QualificationVerifier(Protocol):
    def verify_current(self, engine: EngineSpec, backend: BackendSpec,
                       artifacts: tuple[ArtifactSpec, ...]) -> bool:
        """Resolve actual current approval evidence outside user-supplied config."""
        ...


class RegistryBundle(FrozenModel):
    schema_version: Literal["0.1.0"]
    bundle_id: IdText
    version: VersionText
    numeric_profiles: tuple[NumericProfile, ...] = Field(max_length=64)
    backends: tuple[BackendSpec, ...] = Field(max_length=64)
    artifacts: tuple[ArtifactSpec, ...] = Field(max_length=128)
    engines: tuple[EngineSpec, ...] = Field(max_length=64)

    @model_validator(mode="after")
    def references_and_graph(self) -> Self:
        groups = (
            [p.profile_id for p in self.numeric_profiles],[b.backend_id for b in self.backends],
            [a.artifact_id.root for a in self.artifacts],[e.engine_id.root for e in self.engines],
        )
        if any(len(set(ids))!=len(ids) for ids in groups):
            raise ValueError("Duplicate registry identities")
        by_id = {a.artifact_id:a for a in self.artifacts}
        backend_ids = {b.backend_id for b in self.backends}
        for e in self.engines:
            if e.backend_id not in backend_ids or any(a not in by_id for a in e.artifact_ids):
                raise ValueError("Missing backend/artifact reference")
            if "recognize" in e.capabilities and not any(by_id[a].component=="recognizer" for a in e.artifact_ids):
                raise ValueError("Recognition capability needs a recognizer artifact")
        visiting,done = set(),set()

        def visit(artifact: ArtifactSpec) -> None:
            key=artifact.artifact_id
            if key in visiting:
                raise ValueError("Artifact ancestry cycle")
            if key in done:
                return
            visiting.add(key)
            for parent in artifact.parent_artifacts:
                if parent not in by_id:
                    raise ValueError("Missing ancestor artifact reference")
                visit(by_id[parent])
            visiting.remove(key)
            done.add(key)

        for a in self.artifacts:
            visit(a)
        for a in self.artifacts:
            if a.ancestry_state=="known":
                if a.parent_artifacts:
                    parents=[by_id[p] for p in a.parent_artifacts]
                    if any(p.ancestry_state!="known" for p in parents):
                        raise ValueError("Known child cannot erase unknown parent ancestry")
                    roots={root for p in parents for root in p.lineage_roots}
                else:
                    roots={a.sha256}
                if set(a.lineage_roots)!=roots:
                    raise ValueError("Declared root lineage conflicts with exact ancestry graph")
        return self

    def engine(self, engine_id: str) -> EngineSpec:
        for engine in self.engines:
            if engine.engine_id.root==engine_id:
                return engine
        raise ContractError("MISSING_ENGINE_REFERENCE")

    def numeric_profile(self, profile_id: str) -> NumericProfile:
        for profile in self.numeric_profiles:
            if profile.profile_id==profile_id:
                return profile
        raise ContractError("MISSING_PROFILE_REFERENCE")

    def engine_artifacts(self,engine_id: str) -> tuple[ArtifactSpec,...]:
        """Exact transitive artifact closure; parent rights cannot disappear."""
        by_id={a.artifact_id:a for a in self.artifacts};selected=set()
        def visit(key):
            if key in selected:return
            selected.add(key)
            for parent in by_id[key].parent_artifacts:visit(parent)
        for key in self.engine(engine_id).artifact_ids:visit(key)
        return tuple(a for a in self.artifacts if a.artifact_id in selected)

    def require_engine_ready(self, engine_id: str, *, verifier: QualificationVerifier | None,
                             host_os: str | None = None, architecture: str | None = None) -> EngineSpec:
        engine=self.engine(engine_id)
        if engine.status!="qualified" or verifier is None:
            raise ContractError("UNQUALIFIED")
        backend=next(b for b in self.backends if b.backend_id==engine.backend_id)
        artifacts=self.engine_artifacts(engine_id)
        if host_os!=backend.os or architecture!=backend.architecture:
            raise ContractError("UNQUALIFIED_PLATFORM")
        if any(a.rights_status!="REVIEWED_SCOPE" for a in artifacts):
            raise ContractError("UNQUALIFIED_RIGHTS")
        if any(a.component=="recognizer" and a.ancestry_state!="known" for a in artifacts):
            raise ContractError("UNQUALIFIED_LINEAGE")
        if verifier.verify_current(engine,backend,artifacts) is not True:
            raise ContractError("UNQUALIFIED")
        return engine

    def validate_task_refs(self, task: OcrTask) -> None:
        engine=self.engine(task.engine_id.root)
        if "recognize" not in engine.capabilities:
            raise ContractError("MISSING_CAPABILITY")

    def validate_observation_refs(self, task: OcrTask, result: OcrBatchResult) -> None:
        self.validate_task_refs(task)
        validate_batch_result(task,result)
        engine=self.engine(task.engine_id.root)
        artifacts={a.artifact_id:a for a in self.artifacts}
        for o in result.observations:
            a=artifacts.get(o.ancestry.artifact_id)
            if (a is None or a.artifact_id not in engine.artifact_ids or a.component!="recognizer"
                    or a.sha256!=o.ancestry.artifact_sha256 or o.ancestry.backend_id!=engine.backend_id):
                raise ContractError("OBSERVATION_ARTIFACT_MISMATCH")


def bundle_digest(bundle: RegistryBundle) -> str:
    raw=json.dumps(bundle.model_dump(mode="json"),sort_keys=True,separators=(",",":"),
                   ensure_ascii=True,allow_nan=False).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


class RegistryDocument(FrozenModel):
    bundle: RegistryBundle
    content_sha256: Sha256

    @model_validator(mode="after")
    def content_hash(self) -> Self:
        if bundle_digest(self.bundle)!=self.content_sha256:
            raise ValueError("HASH_MISMATCH")
        return self


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result={}
    for key,value in pairs:
        if key in result:
            raise ContractError("DUPLICATE_CONFIG_KEY")
        result[key]=value
    return result


def _reject_constant(value: str) -> None:
    raise ContractError("NONFINITE_CONFIG")


def load_registry_json(data: str | bytes, *, expected_sha256: str | None = None) -> RegistryDocument:
    """1 MiB draft transport cap. Hash is integrity metadata, not approval authority."""
    if type(data) not in (str,bytes):
        raise ContractError("INVALID_CONFIG_TYPE")
    if len(data)>1_048_576:
        raise ContractError("CONFIG_LIMIT")
    try:
        raw=data.encode("utf-8") if isinstance(data,str) else data
        if len(raw)>1_048_576:
            raise ContractError("CONFIG_LIMIT")
        if expected_sha256 is not None:
            if (type(expected_sha256) is not str or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256)
                    or hashlib.sha256(raw).hexdigest()!=expected_sha256):
                raise ContractError("HASH_MISMATCH")
        obj=json.loads(raw,object_pairs_hook=_unique_pairs,parse_constant=_reject_constant)
        if not isinstance(obj,dict):
            raise ContractError("INVALID_CONFIG")
        return RegistryDocument.model_validate_json(raw)
    except ValidationError as exc:
        code="HASH_MISMATCH" if "HASH_MISMATCH" in str(exc) else "INVALID_CONFIG"
        raise ContractError(code) from None
    except (UnicodeError,ValueError,RecursionError) as exc:
        if isinstance(exc,ContractError):
            raise
        raise ContractError("INVALID_CONFIG") from None
