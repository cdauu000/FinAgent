"""Actual offline adapter implementations, gated before any OCR SDK import.

Candidate qualification is separate from production readiness. No model is fetched
here; the server must provide an exact installation and a current execution permit.
"""
from __future__ import annotations
import importlib.metadata
import ctypes
import os
import hashlib
import io
import json
import math
import time
import uuid
from typing import Protocol

from .contracts.base import ContractError,SafeError
from .contracts.execution import ExecutionContext,LeaseRef
from .contracts.ocr import (OcrBatchResult,OcrInstallation,OcrObservation,OcrTask,ReadingAncestry,
                            validate_task_context,validate_batch_result)
from .local_store import digest,read_bounded,safe_path
from .registry import RegistryBundle,bundle_digest


class ControlledPermit(Protocol):
    def verify_current(self,installation: OcrInstallation,bundle: RegistryBundle,ctx: ExecutionContext) -> bool: ...


def locked_asset(path,root):
    """Hold a Windows read handle denying write/delete until native inference ends."""
    import msvcrt
    from ctypes import wintypes as w
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE];k.CreateFileW.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    handle=k.CreateFileW(str(path),0x80000000,1,None,3,0x00200000,None)
    if handle==ctypes.c_void_p(-1).value:raise ContractError('MODEL_ASSET_OPEN_DENIED')
    try:
        k.GetFinalPathNameByHandleW.argtypes=[w.HANDLE,w.LPWSTR,w.DWORD,w.DWORD];k.GetFinalPathNameByHandleW.restype=w.DWORD
        buf=ctypes.create_unicode_buffer(32768);length=k.GetFinalPathNameByHandleW(handle,buf,len(buf),0)
        from pathlib import Path
        final=buf.value[4:] if buf.value.startswith('\\\\?\\') else buf.value
        if not 0<length<len(buf) or not Path(final).is_relative_to(root.resolve()):raise ContractError('MODEL_ASSET_PATH_ESCAPE')
        fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except BaseException:k.CloseHandle(handle);raise
    return os.fdopen(fd,'rb')


def verify_installation(root,installation,bundle,ctx,permit,held_assets=None):
    if installation.registry_sha256!=bundle_digest(bundle):raise ContractError("INSTALLATION_REGISTRY_MISMATCH")
    engine=bundle.engine(installation.engine_id.root)
    if engine.status=="disabled":raise ContractError("ENGINE_DISABLED")
    artifacts=bundle.engine_artifacts(engine.engine_id.root)
    if any(a.rights_status not in ("DEVELOPMENT_ONLY","REVIEWED_SCOPE") for a in artifacts):raise ContractError("ARTIFACT_RIGHTS_BLOCKED")
    if permit is None or permit.verify_current(installation,bundle,ctx) is not True:raise ContractError("QUALIFICATION_EXECUTION_NOT_APPROVED")
    bound={f.artifact_id:f for f in installation.files if f.artifact_id is not None}
    if any(a.artifact_id not in bound or bound[a.artifact_id].sha256!=a.sha256 for a in artifacts):raise ContractError("INSTALLATION_ARTIFACT_MISMATCH")
    for f in installation.files:
        stream=locked_asset(safe_path(root,f.relative_path,must_exist=True),root)
        try:
            hasher=hashlib.sha256();length=0
            for block in iter(lambda:stream.read(65536),b''):
                length+=len(block)
                if length>f.byte_length:raise ContractError('MODEL_FILE_HASH_MISMATCH')
                hasher.update(block)
            if length!=f.byte_length or hasher.hexdigest()!=f.sha256:raise ContractError('MODEL_FILE_HASH_MISMATCH')
            if held_assets is not None:held_assets.append(stream);stream=None
        finally:
            if stream is not None:stream.close()
    required={'detector/inference.json','detector/inference.pdiparams','detector/inference.yml',
              'recognizer/inference.json','recognizer/inference.pdiparams','recognizer/inference.yml'} if installation.adapter=='paddle_mobile' else {'tessdata/eng.traineddata','tessdata/vie.traineddata'}
    if not required<={f.relative_path for f in installation.files}:raise ContractError("INCOMPLETE_ENGINE_INSTALLATION")
    for name,version in installation.packages.items():
        try:actual=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:raise ContractError("OCR_DEPENDENCY_UNAVAILABLE") from None
        if actual!=version:raise ContractError("OCR_DEPENDENCY_VERSION_MISMATCH")


def decode_input(data,item,max_pixels):
    image_ref=item.input_raster
    if image_ref is None or digest(data)!=image_ref.sha256:raise ContractError("OCR_INPUT_HASH_MISMATCH")
    from PIL import Image
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):raise ContractError("OCR_INPUT_FORMAT")
    image=Image.open(io.BytesIO(data))
    if image.size!=(image_ref.width,image_ref.height) or image.width*image.height>max_pixels:
        image.close();raise ContractError("OCR_INPUT_DIMENSION_MISMATCH")
    image.load();result=image.convert("RGB");image.close();return result


def paddle_text(results):
    # One input image must produce one typed pipeline result, even with no text.
    entries=list(results)
    if len(entries)!=1:raise ContractError("PADDLE_OUTPUT_CONTRACT")
    value=entries[0].json
    if not isinstance(value,dict) or not isinstance(value.get("res"),dict):raise ContractError("PADDLE_OUTPUT_CONTRACT")
    texts=value["res"].get("rec_texts")
    if not isinstance(texts,list) or any(type(t) is not str for t in texts):raise ContractError("PADDLE_OUTPUT_CONTRACT")
    text="\n".join(texts)
    if len(text)>4096:raise ContractError("OCR_RAW_TEXT_LIMIT")
    return text


def reading_status(raw,image):
    """An empty recognizer string does not prove a visibly marked crop is blank."""
    if raw is None:return 'UNREADABLE'
    white=all(edge==(255,255) for edge in image.getextrema())
    if raw=='':return 'EMPTY' if white else 'UNREADABLE'
    if white:return 'UNREADABLE'  # retain raw hallucinated text, never invent a blank/zero
    return 'READ'


def detected_source_regions(result,item):
    """Map actual Paddle recognition polygons from input pixels to source space."""
    from .contracts.geometry import Box,RegionRef
    res=result.json['res'];polygons=res.get('rec_polys',[]);texts=res.get('rec_texts',[])
    if len(polygons)!=len(texts):raise ContractError('PADDLE_GEOMETRY_ITEM_MISMATCH')
    mapped=[];image=item.input_raster
    inverse=image.inverse_transform
    coverage=image.source_coverage
    coverage_edges=(coverage.x0,coverage.y0,coverage.x1,coverage.y1)
    roundoff=32*math.ulp(max(1.0,*(abs(value) for value in coverage_edges)))
    for polygon in polygons:
        if not 3<=len(polygon)<=64:raise ContractError('PADDLE_POLYGON_CONTRACT')
        points=[]
        for pair in polygon:
            if len(pair)!=2:raise ContractError('PADDLE_POLYGON_CONTRACT')
            x,y=map(float,pair)
            if not (0<=x<=image.width and 0<=y<=image.height):raise ContractError('PADDLE_POLYGON_OUTSIDE_INPUT')
            points.append(inverse.apply(x,y))
        xs,ys=zip(*points,strict=True)
        edges=(min(xs),min(ys),max(xs),max(ys))
        # Inversion can round a pixel edge just outside the recorded source coverage.
        x0,y0,x1,y1=(limit if abs(value-limit)<=roundoff else value
                     for value,limit in zip(edges,coverage_edges,strict=True))
        box=Box(x0=x0,y0=y0,x1=x1,y1=y1)
        if not item.region.bbox.contains(box):raise ContractError('PADDLE_REGION_OUTSIDE_ITEM')
        identifier='det-'+digest(json.dumps({'input':image.sha256,'polygon':len(mapped),'box':box.model_dump()},sort_keys=True).encode())[:40]
        mapped.append(RegionRef(region_id=identifier,page=item.region.page,space=item.region.space,bbox=box))
    return tuple(mapped)


class OfflineAdapter:
    def __init__(self,root,installation: OcrInstallation,bundle: RegistryBundle,permit: ControlledPermit,input_bytes,*,
                 stage=None,layout=None,row_items=(),symbols=None,symbol_item=None):
        self.root=root;self.installation=installation;self.bundle=bundle;self.permit=permit;self.inputs=input_bytes
        self.runtime=None;self.profile={};self.inference_executed=False;self.assets=[]
        self.stage=stage if stage is not None else lambda name,item=0:None
        self.layout=layout
        self.row_items=frozenset(row_items)
        self.symbols=symbols
        self.symbol_item=symbol_item
    def _check(self,task,lease,ctx):
        validate_task_context(task,lease,ctx,now_ms=int(time.monotonic()*1000))
        if task.engine_id!=self.installation.engine_id:raise ContractError("ADAPTER_ENGINE_MISMATCH")
        self.bundle.validate_task_refs(task)
        if any(i.input_raster is None for i in task.items):raise ContractError('OCR_INPUT_BINDING_REQUIRED')
        self.stage("asset_verification_start")
        started=time.perf_counter()
        verify_installation(self.root,self.installation,self.bundle,ctx,self.permit,self.assets)
        self.profile["asset_verification_ms"]=(time.perf_counter()-started)*1000
        self.stage("asset_verification_end")
    def read(self,task: OcrTask,lease: LeaseRef,ctx: ExecutionContext) -> OcrBatchResult:
        try:
            self._check(task,lease,ctx)
            if self.runtime is None:
                start=time.perf_counter();self._load(task,lease);self.profile["model_load_ms"]=(time.perf_counter()-start)*1000
                self.stage("model_ready")
        except BaseException:self.close();raise
        artifact=next(a for a in self.bundle.artifacts if a.artifact_id in self.bundle.engine(task.engine_id.root).artifact_ids and a.component=="recognizer")
        engine=self.bundle.engine(task.engine_id.root);observations=[]
        try:
            for position,item in enumerate(task.items,1):
                validate_task_context(task,lease,ctx,now_ms=int(time.monotonic()*1000))
                raw=None;error=None;status="FAILED";image=None;self._detected_regions=()
                try:
                    image=decode_input(self.inputs[item.item_id.root],item,lease.budget.max_inflight_pixels)
                    self.stage("inference_start",position)
                    start=time.perf_counter();self.inference_executed=True
                    self.profile['predict_call_count']=self.profile.get('predict_call_count',0.0)+1.0
                    raw=self._recognize(image,task,item)
                    elapsed=(time.perf_counter()-start)*1000
                    self.stage("inference_end",position)
                    self.profile["inference_ms"]=self.profile.get("inference_ms",0.0)+elapsed
                    self.profile['first_item_inference_ms' if not observations else 'last_reused_runtime_inference_ms']=elapsed
                    if raw is not None and (type(raw) is not str or len(raw)>4096):raise ContractError("OCR_RAW_TEXT_LIMIT")
                    status=reading_status(raw,image)
                except ContractError as fault:
                    if fault.code in {"DEADLINE_EXPIRED","LEASE_EXPIRED"} or fault.code.startswith("OCR_PERMIT_"):
                        raise
                    raw=None;error=SafeError(code=str(fault),message_key=str(fault),retryable=False,correlation_id=ctx.request_id.root,affected_ids=(item.item_id.root,))
                except Exception:
                    raw=None;error=SafeError(code="OCR_ITEM_FAILED",message_key="OCR_ITEM_FAILED",retryable=False,correlation_id=ctx.request_id.root,affected_ids=(item.item_id.root,))
                finally:
                    if image is not None:image.close()
                reading="reading-"+uuid.uuid4().hex
                observations.append(OcrObservation(reading_id=reading,item_id=item.item_id,attempt=task.attempt,region=item.region,
                    engine_id=task.engine_id,ancestry=ReadingAncestry(origin_reading_id=reading,artifact_id=artifact.artifact_id,
                        artifact_sha256=artifact.sha256,backend_id=engine.backend_id,transform_hashes=(item.input_raster.sha256,)),
                    status=status,raw_text=raw,error=error,input_sha256=item.input_raster.sha256,detected_regions=self._detected_regions if status!='FAILED' else ()))
        finally:self.close()
        result=OcrBatchResult(task_id=task.task_id,attempt=task.attempt,observations=tuple(observations))
        self.bundle.validate_observation_refs(task,result);return result
    def close(self):
        self.runtime=None
        for stream in self.assets:stream.close()
        self.assets.clear()


class PaddleMobileAdapter(OfflineAdapter):
    def _load(self,task,lease):
        self.stage("sdk_import_start")
        imported=time.perf_counter()
        from paddleocr import PaddleOCR
        self.profile['sdk_import_ms']=(time.perf_counter()-imported)*1000
        self.stage("sdk_import_end")
        self.stage("runtime_init_start")
        initialized=time.perf_counter()
        self.runtime=PaddleOCR(text_detection_model_name="PP-OCRv5_mobile_det",text_detection_model_dir=os.path.relpath(self.root/"detector"),
            text_recognition_model_name="latin_PP-OCRv5_mobile_rec",text_recognition_model_dir=os.path.relpath(self.root/"recognizer"),
            use_doc_orientation_classify=False,use_doc_unwarping=False,use_textline_orientation=False,
            text_recognition_batch_size=1,text_rec_score_thresh=0.0,device="cpu",cpu_threads=1,enable_mkldnn=False)
        self.profile['runtime_init_ms']=(time.perf_counter()-initialized)*1000
        self.stage("runtime_init_end")
    def _recognize(self,image,task,item):
        import numpy
        # Pillow input is RGB; the Paddle image-array convention is BGR.
        results=list(self.runtime.predict(input=numpy.asarray(image)[:,:,::-1].copy()))
        text=paddle_text(results)
        self._detected_regions=detected_source_regions(results[0],item)
        return text


class TesseractAdapter(OfflineAdapter):
    def _load(self,task,lease):
        self.stage("sdk_import_start")
        imported=time.perf_counter()
        from tesserocr import PyTessBaseAPI,tesseract_version
        self.profile['sdk_import_ms']=(time.perf_counter()-imported)*1000
        self.stage("sdk_import_end")
        self.stage("runtime_init_start")
        initialized=time.perf_counter()
        if tesseract_version().splitlines()[0]!=self.installation.runtime_version:raise ContractError("TESSERACT_RUNTIME_MISMATCH")
        if not set(task.languages)<={"vie","eng"}:raise ContractError("UNSUPPORTED_OCR_LANGUAGE")
        # Tesseract's Windows narrow-path loader rejects the verified Unicode
        # workspace prefix. Cwd is the server-owned attempt directory; a relative
        # reference preserves the same locked assets without OS/path changes.
        psm=self.installation.tesseract_psm or (7 if task.kind=="cell" else 6)
        self.runtime=PyTessBaseAPI(path=os.path.relpath(self.root/"tessdata"),lang="+".join(task.languages),oem=1,psm=psm)
        self.profile['runtime_init_ms']=(time.perf_counter()-initialized)*1000
        self.stage("runtime_init_end")
    def _recognize(self,image,task,item):
        row=item.item_id.root in self.row_items
        if self.row_items:
            self.runtime.SetPageSegMode(6 if row else self.installation.tesseract_psm or 7)
        self.runtime.SetImage(image)
        raw=self.runtime.GetUTF8Text()  # preserve actual trailing whitespace/signs
        if self.symbols is not None and (self.symbol_item is None or self.symbol_item==item.item_id.root):
            self.symbols[item.item_id.root]=self._capture_symbols(image)
        if self.layout is not None and (task.kind=="region" or row):
            region=item.region.model_copy(update={"bbox":item.input_raster.source_coverage}) if row else item.region
            self._capture_words(item.model_copy(update={"region":region}))
        return raw

    def _capture_symbols(self,image):
        from tesserocr import RIL,iterate_level

        iterator=self.runtime.GetIterator()
        if iterator is None:
            return []
        symbols=[]
        line=0
        word=0
        with image.convert("L") as luminance:
            for entry in iterate_level(iterator,RIL.SYMBOL):
                if len(symbols)>=128:
                    raise ContractError("OCR_SYMBOL_LIMIT")
                line+=int(entry.IsAtBeginningOf(RIL.TEXTLINE))
                word+=int(entry.IsAtBeginningOf(RIL.WORD))
                value=entry.GetUTF8Text(RIL.SYMBOL)
                box=entry.BoundingBox(RIL.SYMBOL)
                if (not value or len(value)>8 or not box or
                        not 0<=box[0]<box[2]<=image.width or not 0<=box[1]<box[3]<=image.height):
                    raise ContractError("OCR_SYMBOL_GEOMETRY")
                baseline=entry.Baseline(RIL.TEXTLINE)
                with luminance.crop(box) as patch:
                    # A visible foreground indicator for the original crop, not character identity.
                    ink=sum(patch.histogram()[:128])
                symbols.append(dict(text=value,box=box,baseline=baseline,line=line,word=word,ink_pixels=ink))
        return symbols

    def _capture_words(self,item):
        from types import SimpleNamespace
        from tesserocr import RIL,iterate_level

        words,polygons=[],[]
        iterator=self.runtime.GetIterator()
        if iterator is None:
            return
        for entry in iterate_level(iterator,RIL.WORD):
            word=entry.GetUTF8Text(RIL.WORD)
            bounds=entry.BoundingBox(RIL.WORD)
            if not word or bounds is None:
                continue
            if len(words)>=768 or len(word)>128:
                raise ContractError("OCR_LAYOUT_LIMIT")
            left,top,right,bottom=bounds
            words.append(word)
            polygons.append(((left,top),(right,top),(right,bottom),(left,bottom)))
        body=SimpleNamespace(json={"res":{"rec_texts":words,"rec_polys":polygons}})
        regions=detected_source_regions(body,item)
        self.layout[item.item_id.root]=tuple(zip(words,regions,strict=True))
    def close(self):
        try:
            if self.runtime is not None:self.runtime.End()
        finally:super().close()
