"""Private fixed worker entry point; no arbitrary tool/command/pickle IPC."""
from pathlib import Path
import sys
import time

from .contracts.base import ContractError
from .contracts.native import NativeWindowRequest, NativeWindowResponse, WorkerRequest, WorkerResponse
from .local_store import SyntheticCatalog, atomic_write, read_bounded, strict_json
from .native_pdf import process_native_window, process_pdf
from .public_development import AS_REPORTED


def main():
    directory=Path(sys.argv[1]).resolve(strict=True)
    raw=read_bounded(directory/"request.json",64_000)
    strict_json(raw,64_000)
    catalog=SyntheticCatalog(Path(sys.argv[2]))
    is_window=catalog.native_scope=="as_reported_admission"
    request_kind,response_kind,process=(NativeWindowRequest,NativeWindowResponse,process_native_window) if is_window else (
        WorkerRequest,WorkerResponse,process_pdf)
    request=request_kind.model_validate_json(raw)
    atomic_write(directory/"ready.json",b'{"protocol":"m1.0","ready":true}')
    try:
        if request.execution.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:raise ContractError("DEADLINE_EXCEEDED")
        data=read_bounded(directory/"source.pdf",request.limits.max_source_bytes)
        if is_window and (request.execution.source_tier!="public" or request.execution.semantic_policy.root!=AS_REPORTED):
            raise ContractError("NATIVE_WINDOW_SCOPE")
        result=process(data,request,directory/"output",catalog)
        response=response_kind(attempt=request.attempt,status="OK",result=result,error_code=None)
    except ContractError as error:
        response=response_kind(attempt=request.attempt,status="FAILED",result=None,error_code=str(error))
    except Exception:
        response=response_kind(attempt=request.attempt,status="FAILED",result=None,error_code="NATIVE_PROCESSING_ERROR")
    atomic_write(directory/"response.json",response.model_dump_json().encode())
    return 0 if response.status=="OK" else 1


if __name__=="__main__":raise SystemExit(main())
