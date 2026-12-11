"""Bounded local intent planning and value-blind composition contracts."""
import json
from typing import Annotated, Literal, Protocol

from pydantic import Field, ValidationError

from .agent_output import compose
from .contracts.base import ContractError, FrozenModel, IdText
from .contracts.execution import require_current_authorization
from .local_store import strict_json

RefKind=Literal["phrase_ref","claim_ref","relation_ref","warning_ref","entity_ref","citation_ref"]
Intent=Literal["financial_answer","clarification","status"]
Slot=Annotated[int,Field(ge=0,lt=384)]


class LocalModelPort(Protocol):
    def complete(self, payload: bytes, *, timeout_ms: int, cancel) -> bytes: ...


class IntentAction(FrozenModel):
    tool: IdText
    target: IdText


class LocalIntentReply(FrozenModel):
    actions: tuple[IntentAction, ...] = Field(max_length=4)


class LocalIntentPlanner:
    RESOURCE = "local-model-intent"
    REPAIRABLE = frozenset({"LOCAL_MODEL_REPLY_SCHEMA","LOCAL_MODEL_ACTION_DENIED"})

    def __init__(self, port: LocalModelPort):
        self.port = port

    def plan(self, ctx, ledger, question, actions, authorizer, *, minimum=None, required=(), clauses=()):
        from .public_development import AS_REPORTED

        if (ctx.tenant_id.root!="synthetic" and ctx.semantic_policy.root!=AS_REPORTED) or ctx.source_tier!="public":
            raise ContractError("LOCAL_MODEL_SCOPE")
        pending_clauses=tuple(clause for clause,objectives in clauses
                              if any(target in actions.get(tool,()) for tool,target in objectives))
        try:
            first=self._propose(ctx,ledger,question,actions,authorizer,repair=False,clauses=pending_clauses)
            if (minimum is not None and len(first)>=minimum) or (required and set(required)<=set(first)):
                return first,None
            reason="LOCAL_MODEL_PARTIAL_PLAN" if first else "LOCAL_MODEL_EMPTY_PLAN"
        except ContractError as error:
            if error.code not in self.REPAIRABLE:
                raise
            first=()
            reason=error.code
        completed=set(first)
        pending={tool:tuple(target for target in targets if (tool,target) not in completed
                            and (not required or (tool,target) in required))
                 for tool,targets in actions.items()}
        remaining=ledger.deadline-ledger.profile["reserve_ms"]-ledger.now()
        if (not any(pending.values()) or remaining<2500 or ledger.usage["retries"]>=ledger.profile["retries"]
                or any(ledger.usage[k]>=ledger.profile[k] for k in ("physical","total"))):
            if not first and reason in self.REPAIRABLE:
                raise ContractError(reason)
            return first,None
        ledger.debit("retries")
        ledger.trace.append(dict(event="LOCAL_MODEL_REPAIR",reason=reason))
        pending_pairs={(tool,target) for tool,targets in pending.items() for target in targets}
        repair_clauses=tuple(clause for clause,objectives in clauses if pending_pairs.intersection(objectives))
        try:
            repaired=self._propose(ctx,ledger,question,pending,authorizer,repair=True,clauses=repair_clauses)
        except ContractError as error:
            if first and error.code in self.REPAIRABLE:
                return first,None
            if first and error.code in {"LOCAL_MODEL_TIMEOUT","LOCAL_MODEL_UNAVAILABLE"}:
                return first,error.code
            raise
        return first+repaired,None

    def _propose(self,ctx,ledger,question,actions,authorizer,*,repair,clauses=()):
        require_current_authorization(ctx,self.RESOURCE,"plan",authorizer)
        ledger.check()
        timeout=min(10_000,ledger.deadline-ledger.profile["reserve_ms"]-ledger.now())
        if timeout<=0:
            raise ContractError("LOCAL_MODEL_TIMEOUT")
        prompt={"question":question,"allowed_actions":actions,"repair":repair}
        if clauses:
            prompt["pending_clauses"]=clauses
        payload=json.dumps(prompt,ensure_ascii=False).encode()
        ledger.debit("physical")
        ledger.debit("total")
        raw=self.port.complete(payload,timeout_ms=timeout,cancel=ledger.is_set)
        ledger.check(final=True)
        if ledger.now()>=ledger.deadline-ledger.profile["reserve_ms"]:
            raise ContractError("LOCAL_MODEL_TIMEOUT")
        require_current_authorization(ctx,self.RESOURCE,"plan",authorizer)
        try:
            if type(raw) is not bytes:
                raise ContractError("LOCAL_MODEL_REPLY_SCHEMA")
            strict_json(raw,4096)
            reply=LocalIntentReply.model_validate_json(raw)
        except (ContractError,ValidationError) as error:
            raise ContractError("LOCAL_MODEL_REPLY_SCHEMA") from error
        tasks=tuple((step.tool,step.target) for step in reply.actions)
        if (len(set(tasks))!=len(tasks)
                or any(target not in actions.get(tool,()) for tool,target in tasks)):
            raise ContractError("LOCAL_MODEL_ACTION_DENIED")
        return tasks


class MockComposeRequest(FrozenModel):
    version: Literal["mock-compose-1"] = "mock-compose-1"
    purpose: Literal["compose"] = "compose"
    intent: Intent
    kinds: tuple[RefKind,...] = Field(max_length=384)


class MockComposeReply(FrozenModel):
    status: Literal["OK","UNAVAILABLE","RATE_LIMIT"] = "OK"
    order: tuple[Slot,...] = Field(default=(),max_length=384)


class LocalMock:
    """Finite in-process adapter. Fault scripts are supplied by a trusted harness."""
    def __init__(self,reply=None):
        self.reply=reply

    def compose(self,payload):
        request=MockComposeRequest.model_validate_json(payload)
        if self.reply:
            return self.reply(request)
        return MockComposeReply(order=tuple(range(len(request.kinds)))).model_dump_json().encode()


class MockGateway:
    RESOURCE="gateway-mock"
    def __init__(self,store,adapter):
        if not isinstance(adapter,LocalMock):
            raise ContractError("GATEWAY_ADAPTER_UNAVAILABLE")
        self.store,self.adapter=store,adapter
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS gateway_mock_quota (
                scope TEXT PRIMARY KEY, window INTEGER NOT NULL, used INTEGER NOT NULL)""")

    def reserve(self,ctx,ledger):
        # One shared account plus its principal allocation. Attempts are
        # charged before dispatch and remain charged on unknown outcomes.
        window=ledger.now()//60000
        buckets=(("mock-account",12),("principal-"+ctx.tenant_id.root+":"+ctx.principal_id.root,4))
        with self.store.transaction() as db:
            for scope,cap in buckets:
                row=db.execute("SELECT * FROM gateway_mock_quota WHERE scope=?",(scope,)).fetchone()
                used=row["used"] if row and row["window"]>=window else 0
                if used>=cap:
                    raise ContractError("GATEWAY_QUOTA")
                db.execute("""INSERT INTO gateway_mock_quota VALUES(?,?,?) ON CONFLICT(scope)
                    DO UPDATE SET window=excluded.window,used=excluded.used""",(scope,max(window,row["window"]) if row else window,used+1))

    def draft(self,ctx,ledger,view,intent):
        if ctx.source_tier!="public" or ctx.tenant_id.root!="synthetic":
            raise ContractError("GATEWAY_PURPOSE_DENIED")
        authority=self.store.native.blobs.authorizer
        require_current_authorization(ctx,self.RESOURCE,"compose",authority)
        try:
            request=MockComposeRequest(intent=intent,kinds=tuple(view.values()))
        except ValidationError as error:
            raise ContractError("GATEWAY_EGRESS_SCHEMA") from error
        ledger.check(final=True)
        if ledger.now()+125>=ledger.deadline:
            raise ContractError("GATEWAY_TIMEOUT")
        ledger.debit("physical")
        ledger.debit("total")
        self.reserve(ctx,ledger)
        require_current_authorization(ctx,self.RESOURCE,"compose",authority)
        started=ledger.now()
        payload=request.model_dump_json().encode()
        try:
            raw=self.adapter.compose(payload)
            if ledger.now()-started>125:
                raise ContractError("GATEWAY_TIMEOUT")
            if type(raw) is not bytes:
                raise ContractError("GATEWAY_REPLY_SCHEMA")
            body=strict_json(raw,4096)
            reply=MockComposeReply.model_validate_json(json.dumps(body))
        except ValidationError as error:
            raise ContractError("GATEWAY_REPLY_SCHEMA") from error
        ledger.check(final=True)
        if reply.status!="OK":
            raise ContractError("GATEWAY_PROVIDER_"+reply.status)
        # Existing closed grammar needs the complete, ordered reference view.
        if reply.order!=tuple(range(len(view))):
            raise ContractError("GATEWAY_REPLY_COVERAGE")
        return compose({key:view[key] for key in (tuple(view)[i] for i in reply.order)})
