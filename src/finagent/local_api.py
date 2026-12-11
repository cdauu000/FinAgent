"""In-process /v1 boundary. The trusted host supplies ExecutionContext."""
import json
import re
from typing import NamedTuple

from pydantic import Field, ValidationError

from .contracts.agent import AgentRequest
from .contracts.base import ContractError,FrozenModel,PositiveInt
from .contracts.context import Period
from .local_store import strict_json


class CancelRun(FrozenModel):
    expected_revision: PositiveInt


class PeriodAnswer(FrozenModel):
    periods: tuple[Period,...] = Field(min_length=1,max_length=8)


class Response(NamedTuple):
    status: int
    body: bytes
    headers: dict


def json_response(status,body):
    return Response(status,json.dumps(body,separators=(",",":"),ensure_ascii=False).encode(),
                    {"Content-Type":"application/json","Cache-Control":"no-store"})


class LocalAPI:
    def __init__(self,jobs):
        self.jobs=jobs

    def handle(self,method,target,ctx,*,body=b"",idempotency_key=None):
        if type(target) is not str or len(target)>256 or type(body) is not bytes or len(body)>8192:
            return json_response(413,{"code":"REQUEST_LIMIT"})
        path,_,query=target.partition("?")
        if method=="GET" and path in ("/health","/health/ready") and not query and not body:
            return json_response(200,{"local_synthetic":"AVAILABLE","real_input":"BLOCKED","live_provider":"DISABLED"})
        if ctx is None:
            return json_response(401,{"code":"EXECUTION_CONTEXT_REQUIRED"})
        try:
            if method=="POST" and path=="/v1/agent/run" and not query:
                request=AgentRequest.model_validate_json(json.dumps(strict_json(body,8192)))
                job=self.jobs.submit(ctx,request,idempotency_key)
                return json_response(202,job)
            if path in ("/v1/documents","/v1/documents/url","/v1/documents/text") and method=="POST":
                return json_response(415,{"code":"INPUT_FORMAT_OR_ROUTE_DISABLED"})
            match=re.fullmatch(r"/v1/(jobs|agent/runs)/(job-[a-f0-9]{32})(?:/(events|cancel|export|continue))?",path)
            if not match:
                return json_response(404,{"code":"ROUTE_UNAVAILABLE"})
            family,job,operation=match.groups()
            if method=="GET" and not body:
                if operation=="events":
                    if query and not re.fullmatch(r"after=[0-9]{1,16}",query):
                        raise ContractError("EVENT_CURSOR")
                    return json_response(200,{"events":self.jobs.events(ctx,job,int(query[6:]) if query else 0)})
                if family=="jobs" and operation is None and not query:
                    return json_response(200,self.jobs.status(ctx,job))
                if family=="agent/runs" and operation in (None,"export"):
                    official=operation=="export" and query=="format=json&purpose=official"
                    if operation=="export" and query not in ("format=json","format=json&purpose=official"):
                        return json_response(415,{"code":"EXPORT_FORMAT_DISABLED"})
                    if operation is None and query:
                        return json_response(422,{"code":"INVALID_QUERY"})
                    result=self.jobs.deliver(ctx,job,export=operation=="export",official=official)
                    return Response(200,result.artifact,{"Content-Type":"application/json","Cache-Control":"no-store",
                        "X-FinAgent-Receipt":result.receipt})
            if method=="POST" and family=="jobs" and operation=="cancel" and not query:
                cancel=CancelRun.model_validate_json(json.dumps(strict_json(body,8192)))
                return json_response(200,self.jobs.cancel(ctx,job,cancel.expected_revision))
            if method=="POST" and family=="agent/runs" and operation=="continue" and not query:
                answer=PeriodAnswer.model_validate_json(json.dumps(strict_json(body,8192)))
                return json_response(202,self.jobs.continue_periods(ctx,job,answer.periods,idempotency_key))
            return json_response(405,{"code":"METHOD_UNAVAILABLE"})
        except ValidationError:
            return json_response(422,{"code":"INVALID_REQUEST"})
        except ContractError as error:
            code=error.code
            status=403 if code in ("AUTHORIZATION_DENIED","JOB_AUTH_SCOPE","FINANCIAL_AUTH_SCOPE") else (
                404 if code=="JOB_UNAVAILABLE" else 429 if code=="JOB_QUEUE_LIMIT" else 409 if code in (
                    "JOB_RESULT_UNAVAILABLE","JOB_REVISION_CONFLICT","IDEMPOTENCY_CONFLICT","OFFICIAL_STRICT_RUN_REQUIRED",
                    "VERIFIER_STALE_SELECTION","SNAPSHOT_UNAVAILABLE","RECEIPT_INVALID","RECEIPT_UNAVAILABLE",
                    "BLOB_INTEGRITY_ERROR") else 422)
            return json_response(status,{"code":code})
