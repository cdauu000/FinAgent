"""Durable local Agent job lifecycle on the existing SQLite transaction boundary."""
from contextlib import closing
import json
import secrets
import sqlite3
import time
from typing import NamedTuple

from .contracts.agent import AgentRequest
from .contracts.base import ContractError
from .contracts.execution import Deadline,require_current_authorization
from .statements import POLICY,fingerprint


DDL="""
CREATE TABLE IF NOT EXISTS agent_jobs (
 id TEXT PRIMARY KEY, tenant TEXT NOT NULL, principal TEXT NOT NULL, key TEXT NOT NULL,
 intent TEXT NOT NULL, request TEXT NOT NULL, tier TEXT NOT NULL, authority TEXT NOT NULL,
 state TEXT NOT NULL, revision INTEGER NOT NULL, deadline INTEGER NOT NULL, lease TEXT,
 lease_until INTEGER, attempts INTEGER NOT NULL, dispatched INTEGER NOT NULL, receipt TEXT REFERENCES agent_verified_receipts(id),
 UNIQUE(tenant,principal,key)
);
CREATE TABLE IF NOT EXISTS agent_job_events (
 job TEXT NOT NULL REFERENCES agent_jobs(id), seq INTEGER NOT NULL, state TEXT NOT NULL,
 reason TEXT NOT NULL, PRIMARY KEY(job,seq)
);
CREATE INDEX IF NOT EXISTS agent_job_queue ON agent_jobs(tenant,principal,state,deadline);
"""
RESOURCE="agent-jobs"
TRANSIENT_CLAIMS=2


class JobLease(NamedTuple):
    job: str
    revision: int
    token: str


class AgentJobs:
    def __init__(self,store,agent):
        if agent.recovery is not None or agent.registry.store is not store:
            raise ContractError("JOB_WORKER_SCOPE")
        self.store,self.agent=store,agent
        with store.transaction() as db:
            for statement in DDL.strip().split(";"):
                if statement.strip():
                    db.execute(statement)

    @staticmethod
    def now():
        return int(time.monotonic()*1000)

    def authorize(self,ctx,operation):
        if (ctx.tenant_id.root!="synthetic" or ctx.semantic_policy.root!=POLICY or
                ctx.deadline.clock_id!="host-monotonic" or ctx.deadline.monotonic_ms<=self.now()):
            raise ContractError("JOB_AUTH_SCOPE")
        require_current_authorization(ctx,RESOURCE,operation,self.store.native.blobs.authorizer)

    def read_row(self,db,ctx,job,permission):
        self.authorize(ctx,permission)
        row=db.execute("SELECT * FROM agent_jobs WHERE id=? AND tenant=? AND principal=?",
                       (job,ctx.tenant_id.root,ctx.principal_id.root)).fetchone()
        if row is None or row["tier"]!=ctx.source_tier or row["authority"]!=ctx.authorizer_ref:
            raise ContractError("JOB_UNAVAILABLE")
        return row

    @staticmethod
    def emit(db,job,revision,state,reason):
        db.execute("INSERT INTO agent_job_events VALUES(?,?,?,?)",(job,revision,state,reason))

    @staticmethod
    def public(row):
        return {k:row[k] for k in ("id","state","revision","attempts")}

    def submit(self,ctx,request,key,*,continuation=None):
        request=AgentRequest.model_validate(request)
        self.authorize(ctx,"submit")
        if type(key) is not str or not 1<=len(key)<=128 or not all(c.isascii() and (c.isalnum() or c in "-_.") for c in key):
            raise ContractError("IDEMPOTENCY_KEY")
        payload=request.model_dump_json()
        intent_fields=[request.model_dump(mode="json"),ctx.source_tier,ctx.authorizer_ref,ctx.semantic_policy.root]
        if continuation is not None:
            intent_fields.append(continuation)
        intent=fingerprint(intent_fields)
        tenant,principal=ctx.tenant_id.root,ctx.principal_id.root
        with self.store.transaction() as db:
            self.authorize(ctx,"submit")
            old=db.execute("SELECT * FROM agent_jobs WHERE tenant=? AND principal=? AND key=?",(tenant,principal,key)).fetchone()
            if old:
                if old["intent"]!=intent:
                    raise ContractError("IDEMPOTENCY_CONFLICT")
                return self.public(old)
            now=self.now()
            overdue=db.execute("""SELECT * FROM agent_jobs WHERE tenant=? AND state IN ('QUEUED','RUNNING')
                                  AND deadline<=?""",(tenant,now)).fetchall()
            for row in overdue:
                reason="DISPATCH_UNCERTAIN" if row["dispatched"] else "JOB_EXPIRED_OR_EXHAUSTED"
                self.transition(db,row,"FAILED",reason)
            count=db.execute("SELECT count(*) FROM agent_jobs WHERE tenant=? AND state IN ('QUEUED','RUNNING')",(tenant,)).fetchone()[0]
            retained=db.execute("SELECT count(*) FROM agent_jobs WHERE tenant=?",(tenant,)).fetchone()[0]
            if count>=16 or retained>=1024:
                raise ContractError("JOB_QUEUE_LIMIT")
            job="job-"+secrets.token_hex(16)
            deadline=min(ctx.deadline.monotonic_ms,now+45000)
            db.execute("""INSERT INTO agent_jobs VALUES(?,?,?,?,?,?,?,?,'QUEUED',1,?,NULL,NULL,0,0,NULL)""",
                       (job,tenant,principal,key,intent,payload,ctx.source_tier,ctx.authorizer_ref,deadline))
            self.emit(db,job,1,"QUEUED","CONTINUED" if continuation else "SUBMITTED")
            return dict(id=job,state="QUEUED",revision=1,attempts=0)

    def status(self,ctx,job):
        with self.store.transaction() as db:
            return self.public(self.read_row(db,ctx,job,"read"))

    def events(self,ctx,job,after=0):
        if type(after) is not int or not 0<=after<=2**53-1:
            raise ContractError("EVENT_CURSOR")
        with self.store.transaction() as db:
            self.read_row(db,ctx,job,"read")
            rows=db.execute("SELECT seq,state,reason FROM agent_job_events WHERE job=? AND seq>? ORDER BY seq LIMIT 32",(job,after))
            return [dict(row) for row in rows]

    def transition(self,db,row,state,reason,receipt=None):
        revision=row["revision"]+1
        db.execute("UPDATE agent_jobs SET state=?,revision=?,lease=NULL,lease_until=NULL,receipt=? WHERE id=? AND revision=?",
                   (state,revision,receipt,row["id"],row["revision"]))
        self.emit(db,row["id"],revision,state,reason)
        return dict(id=row["id"],state=state,revision=revision,attempts=row["attempts"])

    def claim(self,ctx,job,*,lease_ms=18000):
        if type(lease_ms) is not int or not 1<=lease_ms<=18000:
            raise ContractError("JOB_LEASE_LIMIT")
        with self.store.transaction() as db:
            row=self.read_row(db,ctx,job,"work")
            now=self.now()
            if row["state"]=="RUNNING" and row["lease_until"]>now:
                return None
            if row["state"] not in ("QUEUED","RUNNING"):
                return None
            if now>=row["deadline"] or row["dispatched"] or row["attempts"]>=TRANSIENT_CLAIMS:
                reason="DISPATCH_UNCERTAIN" if row["dispatched"] else "JOB_EXPIRED_OR_EXHAUSTED"
                self.transition(db,row,"FAILED",reason)
                return None
            active=db.execute("""SELECT count(*) FROM agent_jobs WHERE tenant=? AND state='RUNNING'
                                 AND lease_until>?""",(row["tenant"],now)).fetchone()[0]
            if active>=2:
                return None
            revision=row["revision"]+1
            token="lease-"+secrets.token_hex(24)
            expiry=min(row["deadline"],ctx.deadline.monotonic_ms,now+lease_ms)
            db.execute("""UPDATE agent_jobs SET state='RUNNING',revision=?,lease=?,lease_until=?,attempts=attempts+1
                          WHERE id=? AND revision=?""",(revision,token,expiry,job,row["revision"]))
            self.emit(db,job,revision,"RUNNING","CLAIMED" if row["state"]=="QUEUED" else "RECLAIMED_BEFORE_DISPATCH")
            return JobLease(job,revision,token)

    def owned(self,db,ctx,lease):
        row=self.read_row(db,ctx,lease.job,"work")
        if (row["state"]!="RUNNING" or row["revision"]!=lease.revision or row["lease"]!=lease.token
                or row["lease_until"]<=self.now()):
            raise ContractError("JOB_STALE_LEASE")
        return row

    def begin(self,ctx,lease):
        with self.store.transaction() as db:
            row=self.owned(db,ctx,lease)
            if row["dispatched"]:
                raise ContractError("JOB_ALREADY_DISPATCHED")
            db.execute("UPDATE agent_jobs SET dispatched=1 WHERE id=?",(lease.job,))
            return AgentRequest.model_validate_json(row["request"]),row["lease_until"]

    def cancel(self,ctx,job,expected_revision):
        with self.store.transaction() as db:
            row=self.read_row(db,ctx,job,"cancel")
            if row["state"]=="CANCELLED":
                return self.public(row)
            if row["state"]=="COMPLETED":
                self.authorize(ctx,"read")
                request=AgentRequest.model_validate_json(row["request"])
                committed=self.agent.verifier.deliver_transaction(db,ctx,row["receipt"],request.selection,
                                                                  expected_request=request)
                return dict(self.public(row),receipt=committed.receipt)
            if row["revision"]!=expected_revision or row["state"] not in ("QUEUED","RUNNING"):
                raise ContractError("JOB_REVISION_CONFLICT")
            return self.transition(db,row,"CANCELLED","CANCELLED_BY_OWNER")

    def complete(self,ctx,lease,delivery):
        with self.store.transaction() as db:
            row=self.owned(db,ctx,lease)
            if not row["dispatched"]:
                raise ContractError("JOB_DISPATCH_REQUIRED")
            request=AgentRequest.model_validate_json(row["request"])
            checked=self.agent.verifier.deliver_transaction(db,ctx,delivery.receipt,request.selection,expected_request=request)
            if checked!=delivery:
                raise ContractError("JOB_RESULT_MISMATCH")
            self.owned(db,ctx,lease)
            return self.transition(db,row,"COMPLETED","VERIFIED_RESULT",delivery.receipt)

    def run_one(self,ctx,job,cancel=lambda:False):
        lease=self.claim(ctx,job)
        if lease is None:
            return self.status(ctx,job)
        try:
            request,expires=self.begin(ctx,lease)
            child=ctx.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",monotonic_ms=expires)})
            delivery,_=self.agent.execute(child,request,cancel=lambda:cancel() or self.stopped(lease))
            return self.complete(ctx,lease,delivery)
        except ContractError:
            with self.store.transaction() as db:
                row=self.read_row(db,ctx,job,"work")
                if row["state"]=="RUNNING" and row["revision"]==lease.revision and row["lease"]==lease.token:
                    return self.transition(db,row,"FAILED","RUN_NOT_VERIFIED")
                return self.public(row)

    def stopped(self,lease):
        # Read-only probe also works during the verifier's reserved write transaction.
        with closing(sqlite3.connect(self.store.path.as_uri()+"?mode=ro",uri=True,timeout=.05)) as db:
            row=db.execute("SELECT state,revision,lease,lease_until FROM agent_jobs WHERE id=?",(lease.job,)).fetchone()
        return not row or row[:3]!=("RUNNING",lease.revision,lease.token) or row[3]<=self.now()

    def deliver(self,ctx,job,*,export=False,official=False):
        with self.store.transaction() as db:
            row=self.read_row(db,ctx,job,"export" if export else "read")
            if row["state"]!="COMPLETED" or not row["receipt"]:
                raise ContractError("JOB_RESULT_UNAVAILABLE")
            request=AgentRequest.model_validate_json(row["request"])
            if official and request.purpose!="official":
                raise ContractError("OFFICIAL_STRICT_RUN_REQUIRED")
            return self.agent.verifier.deliver_transaction(db,ctx,row["receipt"],request.selection,strict=official,expected_request=request)

    def continue_periods(self,ctx,job,periods,key):
        with self.store.transaction() as db:
            row=self.read_row(db,ctx,job,"read")
            if row["state"]!="COMPLETED" or not row["receipt"]:
                raise ContractError("JOB_RESULT_UNAVAILABLE")
            request=AgentRequest.model_validate_json(row["request"])
            result=self.agent.verifier.deliver_transaction(db,ctx,row["receipt"],request.selection,expected_request=request)
            body=json.loads(result.artifact)
            if (request.selection is None or body["status"]!="CLARIFICATION"
                    or body["next_actions"]!=["SELECT_EXACT_PERIOD"]):
                raise ContractError("JOB_CONTINUATION_UNAVAILABLE")
            if len(set(periods))!=len(periods) or not set(request.selection.periods)<set(periods):
                raise ContractError("PERIOD_ANSWER_MUST_EXTEND_SELECTION")
            selection=request.selection.model_copy(update={"periods":periods})
        return self.submit(ctx,request.model_copy(update={"selection":selection}),key,continuation=job)
