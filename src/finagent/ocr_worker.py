"""M2 fixed worker supervisor reusing actual Windows Job/process primitives."""
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import sys
import time
import uuid

from .contracts.base import ContractError
from .contracts.ocr import OcrWorkerResponse,validate_task_context
from .local_store import atomic_write,digest,read_bounded,retry_windows_file_operation,strict_json,workspace_bytes,safe_path
from .ocr_permit import installation_bytes, require_permit
from .ocr_telemetry import read_worker_stages
from .public_development import PUBLIC_DEVELOPMENT
from .registry import RegistryDocument,bundle_digest
from .windows_worker import TreeRssProfile,WindowsJob,worker_environment


@dataclass(frozen=True)
class OcrRun:
    state: str
    response: OcrWorkerResponse | None
    directory: Path
    evidence: dict
    layout: dict | None = None
    symbols: dict | None = None


class OcrWorker:
    def __init__(self,root,catalog,registry,installations_root,*,interpreter=None,aggregate_ram_bytes=None):
        root.mkdir(parents=True,exist_ok=True);installations_root.mkdir(parents=True,exist_ok=True)
        self.root=root.resolve();self.catalog=catalog;self.registry=registry;self.installations=installations_root.resolve()
        self.interpreter=str(Path(interpreter or sys.executable).resolve(strict=True))
        self.permit_session=uuid.uuid4().hex
        if aggregate_ram_bytes is not None and (type(aggregate_ram_bytes) is not int or aggregate_ram_bytes<=0):raise ContractError('INVALID_AGGREGATE_CAP')
        self.aggregate_ram_bytes=aggregate_ram_bytes  # trusted coordinator setting, never worker/request JSON
        if not Path(self.interpreter).is_relative_to(Path(__file__).resolve().parents[2]):raise ContractError('OCR_INTERPRETER_OUTSIDE_WORKSPACE')
    def current_permit(self,dispatch,*,completed=False):
        root=self.installations
        path=safe_path(root,dispatch.installation_id+"/controlled-permit.json")
        if not path.is_file():
            raise ContractError("OCR_PERMIT_NOT_CURRENT")
        worker_home=Path(self.interpreter).parent.parent
        for module in ("ocr_worker_main.py","ocr_permit.py","ocr_adapters.py","ocr_telemetry.py","contracts/ocr.py","registry.py"):
            installed=safe_path(worker_home,"Lib/site-packages/finagent/"+module)
            if not installed.is_file() or read_bounded(installed,256_000)!=read_bounded(Path(__file__).parent/module,256_000):
                raise ContractError("OCR_WORKER_RUNTIME_CODE_PIN_MISMATCH")
        raw=read_bounded(path,64_000,expected_root=root)
        installation=installation_bytes(root,dispatch.installation_id)
        catalog=read_bounded(self.catalog.root/"manifest.json",64_000)
        runtime=read_bounded(Path(self.interpreter),2_000_000)
        pin=require_permit(raw,dispatch,completed=completed,session=self.permit_session,host_pid=os.getpid(),
                           installation_sha256=digest(installation),catalog_sha256=digest(catalog),runtime_sha256=digest(runtime))
        return raw,pin

    def run(self,dispatch,blobs,*,cancel=None,fault_probe=None,permit_sha256=None):
        if dispatch.execution.semantic_policy.root==PUBLIC_DEVELOPMENT or self.catalog.public_development is not None:
            raise ContractError("PUBLIC_DEVELOPMENT_OCR_DISABLED")
        if fault_probe not in (None,'startup_stall','allocation'):raise ContractError('UNKNOWN_CONTROLLED_FAULT')
        aggregate_limit=self.aggregate_ram_bytes or dispatch.lease.budget.ram_bytes
        reserve=max(0,aggregate_limit-dispatch.lease.budget.ram_bytes)
        validate_task_context(dispatch.task,dispatch.lease,dispatch.execution,now_ms=int(time.monotonic()*1000))
        if dispatch.task.source.sha256 not in self.catalog.hashes:raise ContractError('UNTRUSTED_PROCESSING_NOT_READY')
        if dispatch.registry_sha256!=bundle_digest(self.registry):raise ContractError('DISPATCH_REGISTRY_MISMATCH')
        if set(blobs)!={i.item_id.root for i in dispatch.task.items}:raise ContractError('BATCH_ITEM_MISMATCH')
        if sum(map(len,blobs.values()))>dispatch.lease.budget.temp_bytes:raise ContractError('OCR_IPC_INPUT_LIMIT')
        for item in dispatch.task.items:
            if digest(blobs[item.item_id.root])!=item.input_raster.sha256:raise ContractError('OCR_INPUT_HASH_MISMATCH')
        permit=None
        if dispatch.installation_id is not None:
            permit,actual=self.current_permit(dispatch)
            if not permit_sha256 or actual!=permit_sha256:
                raise ContractError("OCR_PERMIT_SCOPE")
        directory=self.root/('attempt-'+uuid.uuid4().hex);directory.mkdir();(directory/'tmp').mkdir()
        payload=dispatch.model_dump_json().encode();atomic_write(directory/'dispatch.json',payload)
        atomic_write(directory/'registry.json',RegistryDocument(bundle=self.registry,content_sha256=bundle_digest(self.registry)).model_dump_json().encode())
        if permit is not None:
            atomic_write(directory/'permit.json',permit)
        for item in dispatch.task.items:atomic_write(directory/(item.input_raster.sha256+'.png'),blobs[item.item_id.root])
        assets=safe_path(self.installations,dispatch.installation_id) if dispatch.installation_id else None
        static_assets=workspace_bytes(assets) if assets else 0
        start=time.perf_counter();ready=None;state='PROCESS_EXIT';response=None;evidence={};rss=TreeRssProfile();temp_peak=workspace_bytes(directory);aggregate_peak=0;coordinator_peak=0
        wall_ms=dispatch.task.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id='host-monotonic')
        if not 0<wall_ms<=60_000:raise ContractError('OCR_DEADLINE_PROFILE')
        env=worker_environment(directory/'tmp')
        env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK='True',
                   PADDLE_PDX_CACHE_HOME=str(directory/'tmp'),OMP_THREAD_LIMIT='1',
                   PATH=str(Path(env['SystemRoot'])/'System32'),USERPROFILE=str(directory/'tmp'),
                   MODELSCOPE_CACHE=str(directory/'tmp/modelscope'),HF_HOME=str(directory/'tmp/hf'),
                   HF_HUB_DISABLE_TELEMETRY='1',MODELSCOPE_OFFLINE='1')
        if fault_probe:env['FINAGENT_CONTROLLED_FAULT']=fault_probe
        if permit is not None:
            # Windows venv launchers can put a redirector between supervisor and worker.
            env.update(FINAGENT_OCR_SESSION=self.permit_session,FINAGENT_OCR_HOST_PID=str(os.getpid()))
        with WindowsJob(dispatch.lease.budget.ram_bytes,wall_ms,dispatch.lease.budget.cpu_slots) as job:
            job.launch([self.interpreter,'-I','-B','-m','finagent.ocr_worker_main',str(directory),str(self.installations),str(self.catalog.root)],directory,env)
            while job.running():
                elapsed=(time.perf_counter()-start)*1000
                memory=job.sampled_aggregate_memory();aggregate_peak=max(aggregate_peak,memory['aggregate_committed_upper_bound']);coordinator_peak=max(coordinator_peak,memory['coordinator_private_bytes'])
                asset_growth=max(0,workspace_bytes(assets)-static_assets) if assets else 0
                temp_bytes=workspace_bytes(directory)+asset_growth;temp_peak=max(temp_peak,temp_bytes)
                if ready is None and (directory/'ready.json').exists():ready=elapsed
                if cancel is not None and cancel.is_set():state='CANCELLED';job.terminate();break
                if elapsed>=wall_ms:state='TIMED_OUT';job.terminate();break
                if fault_probe is None and aggregate_peak>aggregate_limit:state='AGGREGATE_RAM_LIMIT';job.terminate();break
                if fault_probe is None and reserve and coordinator_peak>reserve:state='COORDINATOR_RAM_LIMIT';job.terminate();break
                if job.enforce_cpu_budget():state='CPU_LIMIT';break
                if temp_bytes>dispatch.lease.budget.temp_bytes:state='TEMP_LIMIT';job.terminate();break
                rss.observe(job)
                time.sleep(.01)
            evidence=job.metrics()
            memory=job.sampled_aggregate_memory();aggregate_peak=max(aggregate_peak,memory['aggregate_committed_upper_bound']);coordinator_peak=max(coordinator_peak,memory['coordinator_private_bytes'])
            if state=='PROCESS_EXIT':
                if fault_probe is None and aggregate_peak>aggregate_limit:state='AGGREGATE_RAM_LIMIT'
                elif fault_probe is None and reserve and coordinator_peak>reserve:state='COORDINATOR_RAM_LIMIT'
                elif time.monotonic_ns()//1_000_000>=dispatch.task.deadline.monotonic_ms:state='TIMED_OUT'
            evidence['supervisor_stop_trigger']=state
            if state=='PROCESS_EXIT':
                state='FAILED'
                if evidence['exit_code']!=0:
                    evidence['worker_protocol_error']='NONZERO_EXIT'
                elif not (directory/'response.json').is_file():
                    evidence['worker_protocol_error']='MISSING_RESPONSE'
                else:
                    try:
                        raw=read_bounded(directory/'response.json',1_000_000,expected_root=directory)
                        strict_json(raw,1_000_000)
                        candidate=OcrWorkerResponse.model_validate_json(raw)
                    except (OSError,ValueError):
                        evidence['worker_protocol_error']='INVALID_RESPONSE'
                    else:
                        if candidate.attempt!=dispatch.task.attempt or candidate.dispatch_sha256!=digest(payload):
                            evidence['worker_protocol_error']='STALE_OCR_RESULT'
                        else:
                            response=candidate
                            state=response.status
        evidence.update(wall_ms=(time.perf_counter()-start)*1000,startup_to_ready_ms=ready,
            sampled_peak_temp_bytes=temp_peak,
            coordinator_peak_private_bytes=coordinator_peak,aggregate_committed_upper_bound=aggregate_peak,
            aggregate_guard='ENFORCED' if fault_probe is None else 'MEASURE_ONLY_FIXED_NO_SDK_FAULT',
            aggregate_limit_bytes=aggregate_limit,coordinator_reserved_bytes=max(0,aggregate_limit-dispatch.lease.budget.ram_bytes),
            installed_static_asset_bytes=static_assets,generated_asset_cache_bytes=max(0,workspace_bytes(assets)-static_assets) if assets else 0,
            decoded_rgb_bytes=sum(i.input_raster.width*i.input_raster.height*3 for i in dispatch.task.items),
            filesystem_confinement='NOT_ENFORCED',network_denial='NOT_ENFORCED',real_input='BLOCKED',
            sdk_inference=response.inference_executed if response is not None else None,
            worker_outcome=response.status if response is not None else None,
            stages=read_worker_stages(directory,len(dispatch.task.items)),ipc_input_bytes=sum(map(len,blobs.values())))
        evidence.update(rss.evidence())
        evidence['controlled_fault_probe']=fault_probe
        if (directory/'diagnostic.json').is_file():evidence['sdk_diagnostic']=strict_json(read_bounded(directory/'diagnostic.json',64_000,expected_root=directory),64_000)
        cleanup=time.perf_counter()
        for p in directory.glob('*.png'):retry_windows_file_operation(p.unlink)
        for name in ('dispatch.json','registry.json','permit.json'):
            retry_windows_file_operation((directory/name).unlink,missing_ok=True)
        evidence['input_cleanup_ms']=(time.perf_counter()-cleanup)*1000
        return OcrRun(state,response,directory,evidence)
    def purge_attempt(self,directory):
        resolved=directory.resolve(strict=True)
        if resolved.parent!=self.root or not resolved.name.startswith('attempt-') or directory.is_symlink():raise ContractError('UNSAFE_PURGE_PATH')
        shutil.rmtree(resolved)
