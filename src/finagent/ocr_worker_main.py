"""Private fixed M2 child entry: verified typed inputs, gated SDK, no acquisition."""
from pathlib import Path
import os
import sys
import time
import socket
import json

from .contracts.base import ContractError
from .contracts.ocr import OcrAdmissionDispatch,OcrDispatch,OcrInspectionDispatch,OcrInstallation,OcrWorkerResponse,validate_task_context
from .local_store import SyntheticCatalog,atomic_write,digest,read_bounded,safe_path,strict_json
from .ocr_adapters import PaddleMobileAdapter,TesseractAdapter,decode_input
from .ocr_permit import require_permit
from .ocr_telemetry import record_stage
from .registry import bundle_digest,load_registry_json


class ReceiptPermit:
    def __init__(self,*,raw,dispatch,installation_hash,catalog_hash):
        self.raw=raw
        self.dispatch=dispatch
        self.installation_hash=installation_hash
        self.catalog_hash=catalog_hash
        self.runtime_hash=digest(read_bounded(Path(sys.executable),2_000_000))

    def verify_current(self,installation,bundle,ctx):
        require_permit(self.raw,self.dispatch,session=os.environ.get('FINAGENT_OCR_SESSION'),
                       host_pid=int(os.environ.get('FINAGENT_OCR_HOST_PID','0')),
                       installation_sha256=self.installation_hash,catalog_sha256=self.catalog_hash,
                       runtime_sha256=self.runtime_hash)
        return True


def main():
    directory=Path(sys.argv[1]).resolve(strict=True)
    raw=read_bounded(directory/'dispatch.json',1_000_000)
    payload=strict_json(raw,1_000_000)
    kinds={"public_dev_inspection":OcrInspectionDispatch,"as_reported_admission":OcrAdmissionDispatch}
    kind=kinds.get(payload.get('purpose'),OcrDispatch) if isinstance(payload,dict) else OcrDispatch
    dispatch=kind.model_validate_json(raw)
    kwargs={'attempt':dispatch.task.attempt,'dispatch_sha256':digest(raw),'inference_executed':False}
    adapter=None;profile={};started=time.perf_counter();phase="worker_input";symbol_packet=None
    try:
        validate_task_context(dispatch.task,dispatch.lease,dispatch.execution,now_ms=int(time.monotonic()*1000))
        catalog=SyntheticCatalog(Path(sys.argv[3]))
        if catalog.ocr_scope!=(None if dispatch.purpose=='controlled_synthetic' else dispatch.purpose):
            raise ContractError('OCR_CATALOG_SCOPE')
        if dispatch.task.source.sha256 not in catalog.hashes:raise ContractError('UNTRUSTED_PROCESSING_NOT_READY')
        def deny_network(*args,**kwargs):raise ContractError('OCR_RUNTIME_NETWORK_DISABLED')
        socket.create_connection=deny_network;socket.getaddrinfo=deny_network;socket.socket.connect=deny_network
        registry=load_registry_json(read_bounded(directory/'registry.json',1_048_576)).bundle
        if bundle_digest(registry)!=dispatch.registry_sha256:raise ContractError('DISPATCH_REGISTRY_MISMATCH')
        inputs={};pixels=0
        for item in dispatch.task.items:
            data=read_bounded(directory/(item.input_raster.sha256+'.png'),dispatch.lease.budget.temp_bytes,expected_root=directory)
            image=decode_input(data,item,dispatch.lease.budget.max_inflight_pixels);image.close()
            inputs[item.item_id.root]=data;pixels+=item.input_raster.width*item.input_raster.height
        if pixels>dispatch.lease.budget.max_inflight_pixels:raise ContractError('OCR_INPUT_BUDGET_EXCEEDED')
        atomic_write(directory/'ready.json',b'{"protocol":"ocr-0.1","ready":true}')
        record_stage(directory,"worker_ready")
        if os.environ.get('FINAGENT_CONTROLLED_FAULT')=='startup_stall':time.sleep(10)
        if os.environ.get('FINAGENT_CONTROLLED_FAULT')=='allocation':
            try:allocation=bytearray(200_000_000)
            except MemoryError:raise ContractError('CONTROLLED_ALLOCATION_DENIED') from None
            raise ContractError('CONTROLLED_ALLOCATION_UNEXPECTEDLY_FIT')
        if dispatch.installation_id is None:raise ContractError('ENGINE_INSTALLATION_UNAVAILABLE')
        phase="installation_manifest"
        installation_root=safe_path(Path(sys.argv[2]),dispatch.installation_id,must_exist=True)
        installation_raw=read_bounded(installation_root/'installation.json',128_000,expected_root=installation_root)
        strict_json(installation_raw,128_000);installation=OcrInstallation.model_validate_json(installation_raw)
        if installation.installation_id!=dispatch.installation_id or installation.engine_id!=dispatch.task.engine_id:raise ContractError('INSTALLATION_ID_MISMATCH')
        phase="permit_validation"
        receipt=read_bounded(directory/'permit.json',64_000,expected_root=directory)
        permit=ReceiptPermit(
            raw=receipt,
            dispatch=dispatch,
            installation_hash=digest(installation_raw),
            catalog_hash=catalog.manifest_sha256,
        )
        permit.verify_current(installation,registry,dispatch.execution)
        record_stage(directory,"permit_validated")

        def stage(name,item=0):
            if name.endswith("_start"):
                validate_task_context(dispatch.task,dispatch.lease,dispatch.execution,now_ms=time.monotonic_ns()//1_000_000)
                permit.verify_current(installation,registry,dispatch.execution)
            record_stage(directory,name,item)

        kind=PaddleMobileAdapter if installation.adapter=='paddle_mobile' else TesseractAdapter
        capture_symbols=sys.argv[4:]==["--symbols"]
        if sys.argv[4:] and (not capture_symbols or not isinstance(dispatch,OcrInspectionDispatch)
                or kind is not TesseractAdapter or dispatch.task.kind!="cell" or len(dispatch.task.items)>8):
            raise ContractError("OCR_SYMBOL_INSPECTION_SCOPE")
        symbol_item=dispatch.symbol_item if isinstance(dispatch,OcrAdmissionDispatch) else None
        if symbol_item is not None and kind is not TesseractAdapter:
            raise ContractError("OCR_SYMBOL_ADMISSION_SCOPE")
        symbols={} if capture_symbols or symbol_item is not None else None
        row_items=dispatch.row_items if isinstance(dispatch,OcrAdmissionDispatch) else ()
        layout={} if kind is TesseractAdapter and (isinstance(dispatch,OcrInspectionDispatch) or row_items) else None
        adapter=kind(installation_root,installation,registry,permit,inputs,stage=stage,layout=layout,row_items=row_items,
                     symbols=symbols,symbol_item=symbol_item.root if symbol_item else None)
        phase="adapter_read"
        result=adapter.read(dispatch.task,dispatch.lease,dispatch.execution)
        if symbols is not None:
            packet={o.item_id.root:dict(reading_id=o.reading_id.root,input_sha256=o.input_sha256,
                      symbols=symbols[o.item_id.root]) for o in result.observations
                    if o.status=="READ" and o.item_id.root in symbols}
            symbol_packet=dict(dispatch_sha256=digest(raw),readings=packet)
        if layout or row_items:
            spans={o.item_id.root:[{"text":text,"region":region.model_dump(mode="json")}
                                   for text,region in layout.get(o.item_id.root,())]
                   for o in result.observations if o.status=="READ" and (not row_items or o.item_id.root in row_items)}
            layout_packet={"dispatch_sha256":digest(raw),"spans":spans}
            if row_items:
                layout_packet["readings"]={o.item_id.root:{"reading_id":o.reading_id.root,"input_sha256":o.input_sha256}
                                           for o in result.observations if o.item_id.root in spans}
            encoded=json.dumps(layout_packet).encode()
            if len(encoded)>1_000_000:
                raise ContractError("OCR_LAYOUT_LIMIT")
            atomic_write(directory/'layout.json',encoded)
        profile.update(adapter.profile);kwargs['inference_executed']=adapter.inference_executed
        response=OcrWorkerResponse(**kwargs,status='OK',result=result,error_code=None,profile=profile)
    except ContractError as error:
        kwargs['inference_executed']=bool(adapter and adapter.inference_executed)
        response=OcrWorkerResponse(**kwargs,status='FAILED' if kwargs['inference_executed'] else 'UNAVAILABLE',result=None,error_code=str(error),profile=profile)
    except Exception as error:
        # SDK exception messages and tracebacks can contain source data.
        detail={'type':type(error).__name__[:128]}
        if isinstance(dispatch,OcrAdmissionDispatch):
            detail["phase"]=phase
        atomic_write(directory/'diagnostic.json',json.dumps(detail).encode())
        kwargs['inference_executed']=bool(adapter and adapter.inference_executed)
        response=OcrWorkerResponse(**kwargs,status='FAILED',result=None,error_code='OCR_WORKER_FAILURE',profile=profile)
    profile=dict(response.profile);profile['child_wall_ms']=(time.perf_counter()-started)*1000
    response=response.model_copy(update={'profile':profile})
    encoded=response.model_dump_json().encode()
    if len(encoded)>1_000_000:raise ContractError('OCR_IPC_OUTPUT_LIMIT')
    if response.status=="OK" and symbol_packet is not None:
        if symbol_item is not None:
            symbol_packet["response_sha256"]=digest(encoded)
        sidecar=json.dumps(symbol_packet,sort_keys=symbol_item is not None).encode()
        if len(sidecar)>128_000:
            raise ContractError("OCR_SYMBOL_LIMIT")
        atomic_write(directory/'symbols.json',sidecar)
    atomic_write(directory/'response.json',encoded)
    return 0


if __name__=='__main__':raise SystemExit(main())
