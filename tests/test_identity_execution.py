import pytest
from pydantic import ValidationError

from finagent.contracts.base import ContractError
from finagent.contracts.identity import TenantId, DocumentId, SourceRef, PageRef
from finagent.contracts.execution import (
    Deadline, ResourceBudget, AttemptRef, ExecutionContext, AuthorizationDecision,
    require_current_authorization, require_attempt,
)

def source(**updates):
    return SourceRef(**(dict(tenant_id="tenant1",document_id="doc1",source_id="src1",
        revision_id="rev1",sha256="a"*64,byte_length=42)|updates))

def context():
    return ExecutionContext(tenant_id="tenant1",principal_id="principal1",request_id="request1",
        semantic_policy="policy1",authorizer_ref="authorizer1",source_tier="private",
        deadline=Deadline(clock_id="clock1",monotonic_ms=1000))

def attempt(epoch=1):
    return AttemptRef(task_id="task1",attempt_id="attempt1",epoch=epoch,lease_id="lease1",
                      owner_id="owner1",source_revision="rev1")

def test_nominal_identifiers_and_immutable_refs():
    assert TenantId("tenant1")!=DocumentId("tenant1")
    for bad in ("", "../path", "x"*129,1,True):
        with pytest.raises(ValidationError):TenantId(bad)
    s=source()
    with pytest.raises(ValidationError):s.tenant_id=TenantId("tenant2")
    with pytest.raises(ValidationError):source(sha256="A"*64)
    with pytest.raises(ValidationError):source(extra="no")
    with pytest.raises(ValidationError):s.model_copy(update={"byte_length":False})
    with pytest.raises(TypeError):SourceRef.model_construct()

def test_deadline_parent_and_domain():
    p=Deadline(clock_id="clock1",monotonic_ms=1000)
    p.require_child(Deadline(clock_id="clock1",monotonic_ms=900))
    for child in (Deadline(clock_id="clock2",monotonic_ms=900),Deadline(clock_id="clock1",monotonic_ms=1001)):
        with pytest.raises(ContractError):p.require_child(child)
    assert p.remaining_ms(now_ms=1200,clock_id="clock1")==0
    with pytest.raises(ContractError):p.remaining_ms(now_ms=True,clock_id="clock1")

def test_resource_budgets_are_metadata_not_scheduler():
    b=ResourceBudget(ram_bytes=1000,vram_bytes=0,temp_bytes=1000,cache_bytes=200,cpu_slots=1,
        max_threads=2,max_inflight_pixels=1000,max_batch_items=8,max_attempts=2)
    assert b.vram_bytes==0
    with pytest.raises(ValidationError):b.validated_copy(ram_bytes=-1)
    with pytest.raises(ValidationError):b.validated_copy(max_attempts=True)

@pytest.mark.security
def test_authorization_lookup_is_current_and_bound():
    class Authority:
        allowed=True
        calls=0
        def authorize(self,ctx,resource_id,operation):
            self.calls+=1
            return AuthorizationDecision(tenant_id=ctx.tenant_id,principal_id=ctx.principal_id,
                resource_id=resource_id,operation=operation,allowed=self.allowed,decision_ref="decision1")
    authority=Authority();ctx=context()
    decision=require_current_authorization(ctx,"doc1","source:read",authority)
    assert decision.allowed and authority.calls==1
    authority.allowed=False
    with pytest.raises(ContractError,match="AUTHORIZATION_DENIED"):
        require_current_authorization(ctx,"doc1","source:read",authority)
    assert authority.calls==2 and ctx.semantic_policy.root=="policy1"

def test_attempt_representation_rejects_stale_epoch():
    require_attempt(attempt(),attempt())
    with pytest.raises(ContractError,match="STALE_ATTEMPT"):require_attempt(attempt(2),attempt(1))
    with pytest.raises(ValidationError):attempt().validated_copy(epoch=0)
