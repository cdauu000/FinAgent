"""Server-composed policy for public-development qualification on authored fixtures."""
from hashlib import file_digest
from importlib.util import find_spec
from pathlib import Path
import sys
import time
from typing import Literal

from pydantic import Field
from .contracts.base import ContractError, FrozenModel, IdText, PositiveInt, Sha256, ShortText
from .contracts.analytics import AsReportedBasis, AsReportedCell
from .contracts.context import BindingEvidence, ContextBinding, FlowPeriod, StockPeriod
from .contracts.execution import ResourceBudget, require_current_authorization
from .contracts.geometry import RegionRef
from .contracts.identity import PrincipalId, SourceRef
from .contracts.native import NativeLimits

PUBLIC_DEVELOPMENT = "public-development-fixture-v1"
AS_REPORTED = "public-development-as-reported-b01-v1"
VERIFIED_JSON = "local-verified-json"


class FinancialApproval(FrozenModel):
    template: Sha256
    rules: Sha256
    numeric_profile: Sha256
    definitions: Sha256


class JointReportedRead(FrozenModel):
    """An exact two-original policy, consumed only by the comparative read path."""

    sources: tuple[SourceRef, SourceRef]
    periods: tuple[FlowPeriod, FlowPeriod]
    entity: IdText
    financial: FinancialApproval
    reporting: AsReportedBasis
    flow_policy: Sha256

    def accepts(self,manifest,profile,periods):
        from .manifest import manifest_hash
        from .statements import fingerprint

        by_source=dict(zip(self.sources,self.periods,strict=True))
        return (len(by_source)==2 and len({source.tenant_id for source in by_source})==1
            and tuple(periods)==self.periods and manifest_hash(manifest)==manifest.sha256
            and manifest.entity==self.entity and manifest.scope=="consolidated" and manifest.selection=="explicit-original"
            and manifest.tenant==self.sources[0].tenant_id.root
            and manifest.profile_sha256==fingerprint(profile.model_dump(mode="json"))
            and (manifest.template_sha256,manifest.rules_sha256,manifest.profile_sha256,manifest.definitions_sha256)
                ==(self.financial.template,self.financial.rules,self.financial.numeric_profile,self.financial.definitions)
            and getattr(manifest,"reporting",None)==self.reporting and len(manifest.selected)==2
            and {item.snapshot.source for item in manifest.selected}==set(by_source)
            and all(item.snapshot.revision==1 and item.replaces is None for item in manifest.selected)
            and all(f.period==by_source.get(f.snapshot.source) and f.statement=="B02" and f.currency=="VND"
                and f.multiplier.value=="1" and f.basis=="VAS" and f.reporting==self.reporting
                and f.precision==self.reporting.pre_presentation_precision for f in manifest.facts))


class CheckpointFixtureApproval(FrozenModel):
    """Exact host-authorized checkpoint pair for authored B01 integration."""
    source: SourceRef
    parent_id: IdText
    jobs: tuple[IdText, IdText]
    columns: tuple[Literal["Current","Comparative"], ...] = ("Current","Comparative")
    registry_sha256: Sha256
    financial: FinancialApproval

    def require(self,ctx,source,authorizer):
        from .statements import fingerprint

        if (ctx.tenant_id.root!="synthetic" or ctx.source_tier!="public" or source!=self.source or source.tenant_id!=ctx.tenant_id
                or len(set(self.jobs))!=2 or not 1<=len(self.columns)==len(set(self.columns))<=2):
            raise ContractError("PUBLIC_CHECKPOINT_FIXTURE_SCOPE")
        resource="public-fixture-"+fingerprint(self.model_dump(mode="json"))
        require_current_authorization(ctx,resource,"publish-checkpoint-fixture",authorizer)


class AsReportedApproval(FrozenModel):
    """Exact externally configured scope. A parsed approval cannot grant access."""
    source: SourceRef
    principal: PrincipalId
    authorizer_ref: IdText
    entity: IdText
    period: StockPeriod
    root: Path
    parent_id: IdText
    jobs: tuple[IdText,...] = Field(max_length=4)
    registry_sha256: Sha256
    cells: tuple[AsReportedCell,...] = Field(min_length=6,max_length=6)
    financial: FinancialApproval
    expires_ms: PositiveInt
    owner_pinned_numeric_profile: bool = False

    @property
    def template(self):
        from .b01_evidence import B01_TEMPLATE

        return B01_TEMPLATE

    @property
    def ratio(self):
        return "debt_ratio"

    @property
    def output_policy(self):
        return AS_REPORTED

    def accepts_numeric_profile(self,profile):
        from .statements import fingerprint

        return (fingerprint(profile.model_dump(mode="json"))==self.financial.numeric_profile
                and (profile.purpose=="development" or
                     self.owner_pinned_numeric_profile and self.source.tenant_id.root!="synthetic"))

    def require(self,ctx,source,operation,authorizer):
        from .statements import fingerprint

        now=time.monotonic_ns()//1_000_000
        if (source!=self.source or ctx.tenant_id!=source.tenant_id or ctx.semantic_policy.root!=AS_REPORTED
                or ctx.principal_id!=self.principal or ctx.authorizer_ref!=self.authorizer_ref or ctx.source_tier!="public"
                or ctx.deadline.remaining_ms(now_ms=now,clock_id="host-monotonic")==0 or now>=self.expires_ms
                or len(set(self.jobs))!=len(self.jobs)
                or (len(self.jobs)<2 and (self.jobs or source.tenant_id.root=="synthetic" or operation not in {"execute","verify","deliver"}))
                or operation not in {"read","review","publish","consume","execute","verify","deliver"}):
            raise ContractError("AS_REPORTED_AUTH_SCOPE")
        resource="as-reported-"+fingerprint(self.model_dump(mode="json"))
        require_current_authorization(ctx,resource,operation,authorizer)
        require_current_authorization(ctx,source.source_id.root,"read",authorizer)


class ReportedFlowCell(FrozenModel):
    item_id: IdText
    printed_code: ShortText
    printed_label: str = Field(min_length=1,max_length=160)
    region: RegionRef
    context: ContextBinding
    reporting: AsReportedBasis
    literal_sha256: Sha256
    input_sha256: Sha256
    convention: BindingEvidence | None


class ReportedFlowApproval(AsReportedApproval):
    """Five corresponding figures under one reviewed B02 revision and owner activation."""
    period: FlowPeriod
    cells: tuple[ReportedFlowCell,...] = Field(min_length=5,max_length=5)
    manifest_sha256: Sha256
    checkpoint_sha256: Sha256
    policy_sha256: Sha256
    owner_pinned_numeric_profile: Literal[False] = False
    symbol_item: IdText | None = Field(default=None, exclude_if=lambda item: item is None)

    @property
    def template(self):
        return "vas-b02-dn-hn-as-reported-1"

    @property
    def ratio(self):
        return "gross_margin"

    @property
    def output_policy(self):
        from .flow_policy import VERSION

        return VERSION

    def flow_policy_evidence(self):
        return dict(id=self.output_policy,sha256=self.policy_sha256,
                    activation_manifest_sha256=self.manifest_sha256,checkpoint_sha256=self.checkpoint_sha256)

    def require(self,ctx,source,operation,authorizer):
        if (source.tenant_id.root!="public-dev-vn" or len(self.jobs)!=2
                or {c.context.concept for c in self.cells}!={"Sales","Returns","Revenue","Cost","Gross"}
                or len({c.item_id for c in self.cells})!=5 or len({c.region for c in self.cells})!=5
                or len({(c.context.column_id,c.reporting) for c in self.cells})!=1
                or any(c.region.page.source!=source or c.context.source!=source or c.context.statement_id!="B02"
                    or c.context.period!=self.period or c.context.scope!="consolidated" or c.context.basis!="VAS"
                    or c.context.currency!="VND" or c.context.unit_multiplier is None or c.context.unit_multiplier.value!="1"
                    or c.context.state!="AMBIGUOUS" or c.context.ambiguities!=("precision",)
                    or c.context.precision is None or c.context.precision.kind!="unknown"
                    or c.reporting.version!="as-reported-b02-1.0" or c.reporting.pre_presentation_precision!=c.context.precision
                    or c.reporting.display_increment is not None for c in self.cells)):
            raise ContractError("VAS_B02_APPROVAL_SCOPE")
        if self.symbol_item is not None and not any(cell.item_id==self.symbol_item and cell.printed_code=="20"
                                                   and cell.context.concept=="Gross" for cell in self.cells):
            raise ContractError("VAS_B02_SYMBOL_APPROVAL_SCOPE")
        super().require(ctx,source,operation,authorizer)


class PublicDevelopmentPolicy(FrozenModel):
    """Only a trusted constructor attaches this grant to an existing synthetic catalog."""

    source: SourceRef
    classification: Literal["public"]
    provenance: Literal["authored-synthetic"]
    purpose: Literal["capability-verification"]
    rights_ref: IdText
    principal: PrincipalId
    authorizer_ref: IdText
    operations: tuple[IdText, ...]
    sinks: tuple[Literal["local-verified-json"], ...]
    expires_ms: PositiveInt
    root: Path
    interpreter: Path
    interpreter_sha256: Sha256
    pdfium: Path
    pdfium_sha256: Sha256
    route: Literal["NATIVE"] = "NATIVE"
    ocr_budget: Literal[0] = 0
    budget: ResourceBudget
    limits: NativeLimits
    wall_ms: PositiveInt
    financial: FinancialApproval | None = None

    def require_root(self, path):
        # This slice uses the existing synthetic scratch scope even with an injected grant.
        scratch = Path(__file__).resolve().parents[2] / "cache" / "test-temp"
        candidate = Path(path).absolute()
        if (not self.root.is_absolute() or not self.root.is_relative_to(scratch) or self.root == scratch
                or self.root != self.root.resolve() or candidate != candidate.resolve()
                or not candidate.is_relative_to(self.root)):
            raise ContractError("PUBLIC_DEVELOPMENT_ROOT_DENIED")

    def require(self, ctx, operation, source=None):
        now = int(time.monotonic() * 1000)
        if (ctx.semantic_policy.root != PUBLIC_DEVELOPMENT or ctx.source_tier != self.classification
                or ctx.tenant_id != self.source.tenant_id or ctx.principal_id != self.principal
                or ctx.authorizer_ref != self.authorizer_ref):
            raise ContractError("PUBLIC_DEVELOPMENT_SCOPE")
        if ctx.deadline.remaining_ms(now_ms=now, clock_id="host-monotonic") == 0 or now >= self.expires_ms:
            raise ContractError("PUBLIC_DEVELOPMENT_EXPIRED")
        if source is not None and source != self.source:
            raise ContractError("PUBLIC_DEVELOPMENT_SOURCE_MISMATCH")
        if operation not in self.operations:
            raise ContractError("PUBLIC_DEVELOPMENT_OPERATION_DENIED")

    def authorize(self, ctx, authorizer, operation, *, sink=None):
        self.require(ctx, operation, self.source)
        if sink is not None and sink not in self.sinks:
            raise ContractError("PUBLIC_DEVELOPMENT_SINK_DENIED")
        require_current_authorization(ctx, self.source.source_id.root, operation, authorizer)

    def native_request(self, request, root):
        self.require(request.execution, "process", request.source)
        self.require_root(root)
        budget, limits = self.budget.model_dump(), self.limits.model_dump()
        if (any(v > budget[k] for k, v in request.budget.model_dump().items())
                or any(v > limits[k] for k, v in request.limits.model_dump().items())
                or request.execution.deadline.monotonic_ms > self.expires_ms
                or request.execution.deadline.remaining_ms(
                    now_ms=int(time.monotonic() * 1000), clock_id="host-monotonic") > self.wall_ms):
            raise ContractError("PUBLIC_DEVELOPMENT_BUDGET")

    def verify_runtime(self):
        spec = find_spec("pypdfium2_raw")
        if not spec or not spec.origin:
            raise ContractError("PUBLIC_DEVELOPMENT_RUNTIME_MISMATCH")
        paths = ((Path(sys.executable).resolve(), self.interpreter, self.interpreter_sha256),
                 (Path(spec.origin).resolve().with_name("pdfium.dll"), self.pdfium, self.pdfium_sha256))
        try:
            for actual, expected, digest in paths:
                if actual != expected:
                    raise ContractError("PUBLIC_DEVELOPMENT_RUNTIME_MISMATCH")
                with actual.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != digest:
                        raise ContractError("PUBLIC_DEVELOPMENT_RUNTIME_MISMATCH")
        except OSError as error:
            raise ContractError("PUBLIC_DEVELOPMENT_RUNTIME_MISMATCH") from error


def require_profile(policy, ctx):
    """The semantic marker cannot select a policy absent trusted composition."""
    if (policy is not None) != (ctx.semantic_policy.root == PUBLIC_DEVELOPMENT):
        raise ContractError("PUBLIC_DEVELOPMENT_SCOPE")
    return policy
