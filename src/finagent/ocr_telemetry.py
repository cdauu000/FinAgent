"""Bounded stage markers recovered by the supervisor after worker exit."""
import time

from .contracts.base import ContractError
from .local_store import atomic_write, read_bounded


def record_stage(directory, name, item=0):
    # Each marker is published atomically before entering a potentially blocking stage.
    atomic_write(directory/f"{name}-{item}.stage", str(time.monotonic_ns()//1_000_000).encode("ascii"))


def read_worker_stages(directory, item_count):
    stages=[]
    names=[(name,0) for name in ("worker_ready","permit_validated","asset_verification_start","asset_verification_end",
                                 "sdk_import_start","sdk_import_end",
                                 "runtime_init_start","runtime_init_end","model_ready")]
    names.extend((name,item) for item in range(1,item_count+1) for name in ("inference_start","inference_end"))
    for name,item in names:
        path=directory/f"{name}-{item}.stage"
        if not path.is_file():
            continue
        try:
            raw=read_bounded(path,20,expected_root=directory)
        except (OSError,ContractError):
            continue
        if raw.isdigit():
            stages.append(dict(stage=name,item=item or None,monotonic_ms=int(raw)))
    return stages
