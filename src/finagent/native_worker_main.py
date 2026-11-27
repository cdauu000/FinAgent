"""Private fixed worker entry point; no arbitrary tool/command/pickle IPC."""
from pathlib import Path
import sys
import time

from .contracts.base import ContractError
from .contracts.native import WorkerRequest, WorkerResponse
from .local_store import SyntheticCatalog, atomic_write, read_bounded, strict_json
from .native_pdf import process_pdf


def main():
    directory=Path(sys.argv[1]).resolve(strict=True)
    request=WorkerRequest.model_validate_json(read_bounded(directory/"request.json",64_000))
    # JSON schema validation plus duplicate/nonfinite key rejection before native code.
    strict_json(read_bounded(directory/"request.json",64_000),64_000)
    atomic_write(directory/"ready.json",b'{"protocol":"m1.0","ready":true}')
    try:
        if request.execution.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:raise ContractError("DEADLINE_EXCEEDED")
        data=read_bounded(directory/"source.pdf",request.limits.max_source_bytes)
        result=process_pdf(data,request,directory/"output",SyntheticCatalog(Path(sys.argv[2])))
        response=WorkerResponse(attempt=request.attempt,status="OK",result=result,error_code=None)
    except ContractError as error:
        response=WorkerResponse(attempt=request.attempt,status="FAILED",result=None,error_code=str(error))
    except Exception:
        response=WorkerResponse(attempt=request.attempt,status="FAILED",result=None,error_code="NATIVE_PROCESSING_ERROR")
    atomic_write(directory/"response.json",response.model_dump_json().encode())
    return 0 if response.status=="OK" else 1


if __name__=="__main__":raise SystemExit(main())
