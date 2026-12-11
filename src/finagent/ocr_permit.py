"""Validate a host-issued permit for one controlled OCR dispatch."""
import time

from .contracts.base import ContractError
from .contracts.ocr import OcrAdmissionDispatch, OcrInspectionDispatch
from .local_store import digest, read_bounded, safe_path, strict_json


def permit_time(receipt, deadline_ms, *, now_ms, utc_ms):
    if not isinstance(receipt, dict):
        return False
    stamps = [receipt.get(key) for key in (
        "issued_monotonic_ms", "expires_monotonic_ms", "issued_utc_ms", "expires_utc_ms")]
    if any(type(value) is not int or value < 0 for value in stamps):
        return False
    issued, expires, issued_utc, expires_utc = stamps
    remaining = deadline_ms - now_ms
    return (0 < expires-issued <= 60_000 and 0 < expires_utc-issued_utc <= 60_000
            and issued <= now_ms < deadline_ms <= expires and issued_utc <= utc_ms < expires_utc
            and utc_ms+remaining <= expires_utc
            and abs((utc_ms-issued_utc)-(now_ms-issued)) <= 1000)


def permit_scope(dispatch, *, session, host_pid, installation_sha256, catalog_sha256, runtime_sha256):
    scope = dispatch.purpose if isinstance(dispatch,(OcrAdmissionDispatch,OcrInspectionDispatch)) else "controlled_synthetic_qualification"
    return dict(scope=scope, operation="ocr-inference",
                    session=session, host_pid=host_pid, registry_sha256=dispatch.registry_sha256,
                    installation_sha256=installation_sha256, source_catalog_sha256=catalog_sha256,
                    runtime_sha256=runtime_sha256, source=dispatch.task.source.model_dump(mode="json"),
                    parent=dispatch.parent_job_id, parent_sha256=dispatch.task.parent_result_sha256,
                    installation=dispatch.installation_id, engine=dispatch.task.engine_id.root,
                    dispatch_sha256=digest(dispatch.model_dump_json().encode()))


def require_permit(raw, dispatch, *, completed=False, **pins):
    receipt = strict_json(raw, 64_000)
    expected = permit_scope(dispatch, **pins)
    if (not pins["session"] or pins["host_pid"] <= 0 or not isinstance(receipt, dict)
            or not isinstance(receipt.get("owner_approval_ref"), str) or not receipt["owner_approval_ref"]
            or any(receipt.get(key) != value for key, value in expected.items())):
        raise ContractError("OCR_PERMIT_SCOPE")
    now_ms = time.monotonic_ns()//1_000_000
    deadline = dispatch.task.deadline.monotonic_ms
    # An already committed checkpoint can be consumed within the cycle after its worker deadline.
    if completed:
        if type(receipt.get("expires_monotonic_ms")) is not int or deadline > receipt["expires_monotonic_ms"]:
            raise ContractError("OCR_PERMIT_NOT_CURRENT")
        deadline = now_ms+1
    if not permit_time(receipt, deadline, now_ms=now_ms, utc_ms=time.time_ns()//1_000_000):
        raise ContractError("OCR_PERMIT_NOT_CURRENT")
    return digest(raw)


def installation_bytes(root, installation):
    directory = safe_path(root, installation, must_exist=True)
    return read_bounded(safe_path(directory,"installation.json",must_exist=True),128_000,expected_root=directory)
