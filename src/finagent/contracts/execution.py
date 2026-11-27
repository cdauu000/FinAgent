"""Execution descriptors and pure boundary predicates, not a scheduler or auth server."""
from __future__ import annotations

from typing import Literal, Protocol, Self

from pydantic import model_validator

from .base import ContractError, FrozenModel, IdText, NonNegativeInt, PositiveInt
from .identity import AttemptId, LeaseId, PolicyRef, PrincipalId, RequestId, RevisionId, TaskId, TenantId


class Deadline(FrozenModel):
    clock_id: IdText
    monotonic_ms: NonNegativeInt

    def require_child(self, child: Deadline) -> None:
        if child.clock_id != self.clock_id or child.monotonic_ms > self.monotonic_ms:
            raise ContractError("PARENT_DEADLINE_EXCEEDED")

    def remaining_ms(self, *, now_ms: int, clock_id: str) -> int:
        if type(now_ms) is not int or now_ms < 0 or now_ms > 2**53-1 or clock_id != self.clock_id:
            raise ContractError("INVALID_CLOCK")
        return max(0, self.monotonic_ms - now_ms)


class ResourceBudget(FrozenModel):
    ram_bytes: PositiveInt
    vram_bytes: NonNegativeInt
    temp_bytes: NonNegativeInt
    cache_bytes: NonNegativeInt
    cpu_slots: PositiveInt
    max_threads: PositiveInt
    max_inflight_pixels: PositiveInt
    max_batch_items: PositiveInt
    max_attempts: PositiveInt


class AttemptRef(FrozenModel):
    task_id: TaskId
    attempt_id: AttemptId
    epoch: PositiveInt
    lease_id: LeaseId
    owner_id: IdText
    source_revision: RevisionId


class LeaseRef(FrozenModel):
    lease_id: LeaseId
    attempt: AttemptRef
    expiry: Deadline
    budget: ResourceBudget

    @model_validator(mode="after")
    def same_lease(self) -> Self:
        if self.lease_id != self.attempt.lease_id:
            raise ValueError("Lease and attempt references differ")
        return self


class ExecutionContext(FrozenModel):
    tenant_id: TenantId
    principal_id: PrincipalId
    request_id: RequestId
    semantic_policy: PolicyRef
    authorizer_ref: IdText
    source_tier: Literal["public", "private", "strict_private"]
    deadline: Deadline


class AuthorizationDecision(FrozenModel):
    tenant_id: TenantId
    principal_id: PrincipalId
    resource_id: IdText
    operation: IdText
    allowed: bool
    decision_ref: IdText


class CurrentAuthorizer(Protocol):
    def authorize(self, ctx: ExecutionContext, resource_id: str,
                  operation: str) -> AuthorizationDecision:
        """Implementations must evaluate current permissions; no permanent cached grant."""
        ...


def require_current_authorization(ctx: ExecutionContext, resource_id: str,
                                  operation: str, authorizer: CurrentAuthorizer) -> AuthorizationDecision:
    # Each invocation asks the authority. No permissions are pinned in ExecutionContext.
    decision = AuthorizationDecision.model_validate(authorizer.authorize(ctx, resource_id, operation))
    if (not decision.allowed or decision.tenant_id != ctx.tenant_id
            or decision.principal_id != ctx.principal_id or decision.resource_id != resource_id
            or decision.operation != operation):
        raise ContractError("AUTHORIZATION_DENIED")
    return decision


def require_attempt(expected: AttemptRef, actual: AttemptRef) -> None:
    """Compare against a coordinator-supplied current ref; not a DB commit fence."""
    if expected != actual:
        raise ContractError("STALE_ATTEMPT")
