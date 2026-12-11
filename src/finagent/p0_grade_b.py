"""Owner-authorized Grade B eligibility for one controlled B02 run."""
from datetime import datetime, timezone
from typing import NamedTuple

from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .statements import fingerprint

SOURCE = "ccd4f8f68c8a4e23bffbfa9702e2358e3ad8a8e6eb37cfbcc8d656e9f9357437"
REVISION = "rev-d1a1582e1f2350a8b02444323ba44c2c"
OWNER_DECISION = "7922eb58b3bb841ecfe77b98742409c9fa835fb7f18b49ca5896a2b6cb507058"
POLICY_ID = "p0-b02-synthetic-grade-b-1"
REGISTRY = "34ad006d4f207c630b1b3f64a67552f8c8d7c3c50ab4b7c3fca3c2fc651d77df"
# Installation bytes pin detector, dictionaries/configuration, runtime versions,
# traineddata, backend registry, and adapter options reported by the P0 run.
INSTALLATIONS = {
    "paddle-mobile": ("paddle-numeric", "92be35314f5a1f1f0fe931998b4dbfdd9618da3b5c12c64874f958d63fe81965", ("eng",)),
    "tesseract-vie-eng": ("tess-synthetic", "2febe5c72821c99a3622d46bb99cb97dc6fdb53948958718edd6dc7f258643eb", ("vie","eng")),
}
RECOGNIZERS = frozenset({
    ("paddle-latin-rec", "53cdc8b481a7394bb108f96d0fb3432b0a8f392e22c7d18f06dbb2d42b8b25f9", "paddle-cpu"),
    ("tess-combined", "a20be8bb326773a5ca946f1562fcc5e0295ef0e11333dbbd9a73fc687622f4ea", "tesserocr-cpu-candidate"),
})
# Exact previously verified regions, ContextBindings and crops. The hashes of
# the bindings contain header/row evidence but no Gross amount.
SLOTS = {
    "Current": ("a990884170438043dc063323ec494c6940808a8b79c15e19441c922181f442c4",
                "8008d97a200cf6e8df1f4212528b4452673a31f93341d54eb7f09b0e64233885",
                "c4c2f8b1042b7617b3410839b8e57a3e907dc601a456bd28d304461e044e0d35"),
    "Comparative": ("4982681f3cf9154d8ef8bb698e3529d21771c53d82496ec3f4a73accf9172e2e",
                    "b7e8d2d35ce0a97de331bca9d2d28be33cb71309127be2bc7c74fe44f26767be",
                    "f8779aae19d8c995eefa361926c6d39ff8b0e8b59d16290137574e9468da5e74"),
}


class GradeBWindow(NamedTuple):
    """Host-owned permission window bound to one parent and checkpoint pair."""

    source_id: str
    parent_id: str
    jobs: tuple[str, ...]
    effective_ms: int
    expires_ms: int
    effective_utc: int
    expires_utc: int
    decision_sha256: str = OWNER_DECISION

    @property
    def resource(self):
        return "p0-grade-b-"+fingerprint(self.evidence())

    def evidence(self):
        utc=lambda seconds:datetime.fromtimestamp(seconds,timezone.utc).isoformat()
        return dict(policy=POLICY_ID,owner_decision_sha256=self.decision_sha256,source_sha256=SOURCE,source_revision=REVISION,
                    source_id=self.source_id,parent=self.parent_id,jobs=list(self.jobs),
                    effective_monotonic_ms=self.effective_ms,expires_monotonic_ms=self.expires_ms,
                    effective_utc=utc(self.effective_utc),expires_utc=utc(self.expires_utc),
                    revoke_operation="grade-b-eligibility")

    def check(self,ctx,source,authorizer,*,now_ms):
        if (ctx.tenant_id.root!="synthetic" or source.tenant_id!=ctx.tenant_id or source.sha256!=SOURCE
                or source.revision_id.root!=REVISION or source.source_id.root!=self.source_id
                or len(self.jobs)!=2 or len(set(self.jobs))!=2):
            raise ContractError("OCR_GRADE_AUTHORITY_SCOPE")
        if (not 0<self.expires_ms-self.effective_ms<=60_000 or not 0<self.expires_utc-self.effective_utc<=60
                or not self.effective_ms<=now_ms<self.expires_ms<=ctx.deadline.monotonic_ms
                or not self.effective_utc<=int(datetime.now(timezone.utc).timestamp())<self.expires_utc):
            raise ContractError("OCR_GRADE_AUTHORITY_EXPIRED")
        try:
            require_current_authorization(ctx,self.resource,"grade-b-eligibility",authorizer)
        except ContractError as error:
            raise ContractError("OCR_GRADE_AUTHORITY_REVOKED") from error


def matches_installation(task, installation_id, manifest_sha256):
    return INSTALLATIONS.get(task.engine_id.root)==(installation_id,manifest_sha256,task.languages)


def approved_candidate(proof):
    candidate=proof.candidate
    binding=candidate.binding
    pins=SLOTS.get(binding.column_id)
    if (candidate.numeric_profile!="synthetic-numeric-v1" or binding.source.sha256!=SOURCE
            or binding.source.revision_id.root!=REVISION or pins is None
            or fingerprint(candidate.region.model_dump(mode="json"))!=pins[0]
            or fingerprint(binding.model_dump(mode="json"))!=pins[1]):
        return False
    return ({(a.artifact_id.root,a.artifact_sha256,a.backend_id) for a in (s.ancestry for s in proof.supports)}==RECOGNIZERS
            and all(s.ancestry.transform_hashes==(pins[2],) and s.number.precision_kind=="unknown" for s in proof.supports))
