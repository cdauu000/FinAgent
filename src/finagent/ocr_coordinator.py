"""M2 controlled coordinator, committed M1 input → exact child dispatch/checkpoint.

No financial admission, automatic model acquisition or production dispatcher.
Missing installations produce partial capability checkpoints, never fake readings.
"""
from __future__ import annotations
import io
import json
import time
import uuid

from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.identity import ItemId,TaskId
from .contracts.native import NativeWindowResult
from .contracts.ocr import OcrAdmissionDispatch,OcrDispatch,OcrItem,validate_batch_result
from .local_store import atomic_write,digest,read_bounded,safe_path
from .native_pdf import crop_raster
from .public_development import AS_REPORTED,PUBLIC_DEVELOPMENT
from .registry import bundle_digest
from .symbol_evidence import require_committed_symbols


def require_admission_isolation(evidence):
    identity=evidence.get("identity",{}) if isinstance(evidence,dict) else {}
    if (not isinstance(identity,dict) or identity.get("appcontainer") is not True or identity.get("job_member") is not True
            or type(identity.get("capabilities")) is not int or identity["capabilities"]!=0
            or type(evidence.get("active_processes")) is not int or evidence["active_processes"]!=0
            or type(evidence.get("exit_code")) is not int or evidence["exit_code"]!=0
            or type(evidence.get("process_id")) is not int or evidence["process_id"]<=0):
        raise ContractError("OCR_ADMISSION_ISOLATION_REQUIRED")
    return dict(identity=identity,process_id=evidence["process_id"],active_processes=0,exit_code=0)


class OcrCoordinator:
    def __init__(self,native_service,registry,resources,worker):
        self.native=native_service;self.registry=registry;self.resources=resources;self.worker=worker
        self.jobs=native_service.jobs;self.auth=native_service.blobs.authorizer
    def inventory(self,parent_job_id,ctx):
        result=self.native.read_result(ctx,parent_job_id)
        return tuple({"page_id":p.geometry.page.page_id.root,"route":p.route.route,
            "status":"NATIVE_BYPASS" if p.route.route=="NATIVE" else "NEEDS_OCR" if any(h.region.page==p.geometry.page for h in result.ocr_requirements) else "UNRESOLVED_REVIEW",
            "reasons":p.route.reasons} for p in result.pages)
    def parent(self,parent_job_id,requirement,ctx):
        job=self.jobs.get(ctx,parent_job_id)
        if job.stage!="NATIVE" or job.state not in ("COMPLETED","PARTIAL"):raise ContractError("NATIVE_PARENT_NOT_COMMITTED")
        require_current_authorization(ctx,job.source.source_id.root,"process",self.auth)
        self.native.blobs.read(job.source,ctx)  # original bytes/hash and trusted synthetic catalog
        result=self.native.read_result(ctx,parent_job_id)
        if requirement not in result.ocr_requirements or requirement.attempt!=job.attempt:raise ContractError("PARENT_REQUIREMENT_MISMATCH")
        if requirement.execution.semantic_policy!=ctx.semantic_policy:raise ContractError("PARENT_POLICY_MISMATCH")
        if requirement.execution.deadline.monotonic_ms<=int(time.monotonic()*1000):raise ContractError("PARENT_DEADLINE_EXPIRED")
        requirement.execution.deadline.require_child(ctx.deadline)
        return job,result
    def prepare(self,parent_job_id,requirement,ctx,engine_id,*,items=None,variant="raw",installation_id=None,retry_transient=False,
                languages=("vie","eng"),crop_boxes=None,row_items=(),symbol_item=None):
        if ctx.semantic_policy.root==PUBLIC_DEVELOPMENT or self.native.blobs.catalog.public_development is not None:
            raise ContractError("PUBLIC_DEVELOPMENT_OCR_DISABLED")
        job,result=self.parent(parent_job_id,requirement,ctx);engine=self.registry.engine(engine_id)
        admission=isinstance(result,NativeWindowResult)
        crop_boxes=crop_boxes or {}
        if (crop_boxes or row_items or symbol_item is not None) and not admission:
            raise ContractError("OCR_ADMISSION_SCOPE")
        if admission:
            require_current_authorization(ctx,job.source.source_id.root,"ocr-prepare",self.auth)
            if (ctx.semantic_policy.root!=AS_REPORTED or self.native.blobs.catalog.ocr_scope!="as_reported_admission"
                    or engine_id not in ("paddle-mobile","tesseract-vie-eng")
                    or installation_id is None or variant!="raw" or not items
                    or any(i.role!="amount" or i.locale is None or i.locale.locale!="vi-VN" for i in items)):
                raise ContractError("OCR_ADMISSION_SCOPE")
        if symbol_item is not None:
            require_current_authorization(ctx,job.source.source_id.root,"ocr-symbol-prepare",self.auth)
            selected=next((item for item in items if item.item_id.root==symbol_item),None)
            if (selected is None or engine_id!="tesseract-vie-eng" or selected.printed_code!="20"
                    or symbol_item in row_items or crop_boxes.get(symbol_item,selected.region.bbox)!=selected.region.bbox):
                raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
        if engine.status=="disabled":raise ContractError("ENGINE_DISABLED")
        items=items or (OcrItem(item_id=ItemId(requirement.item_id),region=requirement.region,printed_code=None),)
        if len(items)>requirement.budget.max_batch_items or len({i.item_id for i in items})!=len(items):raise ContractError("BATCH_ITEM_MISMATCH")
        if (set(crop_boxes)-{i.item_id.root for i in items} or not set(row_items)<=set(crop_boxes)
                or len(set(row_items))!=len(row_items) or row_items and engine_id!="tesseract-vie-eng"):
            raise ContractError("OCR_ADMISSION_SCOPE")
        if variant not in ("raw","clean"):raise ContractError("UNKNOWN_VARIANT")
        allowed=result.ocr_requirements if admission else (requirement,)
        groups={}
        for item in items:
            bounds=crop_boxes.get(item.item_id.root,item.region.bbox)
            if not bounds.contains(item.region.bbox):raise ContractError("ITEM_OUTSIDE_AUTHORIZED_REGION")
            candidates=[h for h in allowed if h.region.page==item.region.page and h.region.space==item.region.space
                        and h.region.bbox.contains(bounds) and h.attempt==requirement.attempt
                        and h.execution==requirement.execution and h.budget==requirement.budget]
            if len(candidates)!=1:raise ContractError("ITEM_OUTSIDE_AUTHORIZED_REGION")
            groups.setdefault(candidates[0],[]).append(item)
        from PIL import Image,ImageOps
        blobs={};crops={};pixels=0
        for handoff,page_items in groups.items():
            raster=handoff.raster
            source_bytes=self.native.read_raster(ctx,parent_job_id,handoff.region.page.physical_index)
            if digest(source_bytes)!=raster.sha256:raise ContractError("PARENT_RASTER_HASH_MISMATCH")
            with Image.open(io.BytesIO(source_bytes)) as source:
                if source.size!=(raster.width,raster.height):raise ContractError("PARENT_RASTER_DIMENSION_MISMATCH")
                for item in page_items:
                    bounds=crop_boxes.get(item.item_id.root,item.region.bbox)
                    if variant=="raw" and bounds==raster.source_coverage:
                        provenance=raster;data=source_bytes
                    else:
                        image,provenance=crop_raster(source,raster,bounds)
                        if variant=="clean":
                            clean=ImageOps.grayscale(image).convert("RGB");image.close();image=clean
                        encoded=io.BytesIO();image.save(encoded,format="PNG");data=encoded.getvalue();image.close()
                    provenance=provenance.model_copy(update={"sha256":digest(data)})
                    crops[item.item_id.root]=item.model_copy(update={"input_raster":provenance,"input_variant":variant})
                    blobs[item.item_id.root]=data;pixels+=provenance.width*provenance.height
        bound=tuple(crops[i.item_id.root] for i in items)
        if pixels>requirement.budget.max_inflight_pixels or sum(map(len,blobs.values()))>requirement.budget.temp_bytes:
            raise ContractError("OCR_INPUT_BUDGET_EXCEEDED")
        parent_key="parent-"+job.attempt.attempt_id.root
        self.resources.open_parent(parent_key,requirement.budget,requirement.execution.deadline)
        fingerprint=digest(json.dumps({"parent":job.result_sha256,"engine":engine_id,"registry":bundle_digest(self.registry),"installation_id":installation_id,"languages":languages,**({"row_items":row_items} if row_items else {}),
            **({"symbol_item":symbol_item} if symbol_item is not None else {}),
            "items":[{"page":i.region.page.physical_index,"bbox":i.region.bbox.model_dump(),"space":i.region.space.model_dump(),
                      "image":i.input_raster.sha256,"variant":i.input_variant,"role":i.role,"locale":i.locale.model_dump() if i.locale else None} for i in bound]},sort_keys=True).encode())
        task_id=TaskId("ocr-"+uuid.uuid5(uuid.NAMESPACE_URL,fingerprint).hex)
        lease=self.resources.acquire(parent_key,task_id.root,job.source.revision_id,fingerprint,retry_transient=retry_transient)
        from .contracts.ocr import OcrTask
        task=OcrTask(task_id=task_id,source=job.source,engine_id=engine.engine_id,attempt=lease.attempt,deadline=ctx.deadline,
            kind="cell" if admission or items[0].region!=requirement.region else "region",items=bound,languages=languages,
            parent_attempt=job.attempt,parent_result_sha256=job.result_sha256,parent_job_revision=job.revision)
        dispatch_kind=OcrAdmissionDispatch if admission else OcrDispatch
        recovery={"crop_boxes":crop_boxes,"row_items":row_items,"symbol_item":symbol_item} if admission else {}
        dispatch=dispatch_kind(task=task,lease=lease,execution=ctx,parent_job_id=parent_job_id,installation_id=installation_id,registry_sha256=bundle_digest(self.registry),**recovery)
        encoded=dispatch.model_dump_json().encode()
        self.resources.bind_dispatch(lease,digest(encoded))
        atomic_write(safe_path(self.jobs.root,f"ocr-dispatches/{ctx.tenant_id.root}/{task.attempt.attempt_id.root}.json"),encoded)
        return dispatch,blobs
    def require_permit(self,dispatch,expected=None,*,completed_context=None):
        if type(dispatch) not in (OcrDispatch,OcrAdmissionDispatch):
            raise ContractError("OCR_INSPECTION_NOT_PUBLISHABLE")
        if dispatch.installation_id is None:
            if expected is not None:
                raise ContractError("OCR_PERMIT_SCOPE")
            return None
        if self.worker is None:
            raise ContractError("OCR_PERMIT_NOT_CURRENT")
        authorization=dispatch.execution
        if completed_context is not None and isinstance(dispatch,OcrAdmissionDispatch):
            if completed_context.model_copy(update={"deadline":dispatch.execution.deadline})!=dispatch.execution:
                raise ContractError("OCR_PERMIT_SCOPE")
            dispatch.lease.expiry.require_child(completed_context.deadline)
            # The worker deadline fences dispatch and commit. Consuming a committed
            # response rechecks the same live permit grant under the parent context.
            authorization=completed_context
        _,pin=(self.worker.current_permit(dispatch,completed=True) if completed_context is not None
              else self.worker.current_permit(dispatch))
        if expected is not None and expected!=pin:
            raise ContractError("OCR_PERMIT_SCOPE")
        try:
            require_current_authorization(authorization,"ocr-permit-"+pin,"ocr-inference",self.auth)
        except ContractError as error:
            if error.code=="AUTHORIZATION_DENIED":
                raise ContractError("OCR_INFERENCE_AUTHORIZATION_DENIED") from error
            raise
        return pin
    def commit(self,dispatch,response,job_id,*,permit_sha256=None,worker_evidence=None,layout=None,symbols=None):
        if type(dispatch) not in (OcrDispatch,OcrAdmissionDispatch):
            raise ContractError("OCR_INSPECTION_NOT_PUBLISHABLE")
        ctx=dispatch.execution
        from .contracts.ocr import validate_task_context
        validate_task_context(dispatch.task,dispatch.lease,ctx,now_ms=int(time.monotonic()*1000))
        with self.jobs.lock:
            parent=self.jobs.get(ctx,dispatch.parent_job_id)
            self.resources.require_dispatch(dispatch.lease,digest(dispatch.model_dump_json().encode()))
            if (parent.attempt!=dispatch.task.parent_attempt or parent.revision!=dispatch.task.parent_job_revision or
                    parent.result_sha256!=dispatch.task.parent_result_sha256 or parent.state not in ("COMPLETED","PARTIAL")):
                raise ContractError("STALE_NATIVE_PARENT")
            require_current_authorization(ctx,parent.source.source_id.root,"process",self.auth)
            if isinstance(dispatch,OcrAdmissionDispatch):
                require_current_authorization(ctx,"ocr-dispatch-"+response.dispatch_sha256,"ocr-commit",self.auth)
                if (not isinstance(self.native.read_result(ctx,dispatch.parent_job_id),NativeWindowResult)
                        or self.native.blobs.catalog.ocr_scope!="as_reported_admission"):
                    raise ContractError("OCR_ADMISSION_SCOPE")
            engine=self.registry.engine(dispatch.task.engine_id.root)
            if engine.status=="disabled" or any(a.rights_status=="REVOKED" for a in self.registry.engine_artifacts(engine.engine_id.root)):
                raise ContractError("ARTIFACT_RIGHTS_BLOCKED")
            if dispatch.registry_sha256!=bundle_digest(self.registry):raise ContractError("DISPATCH_REGISTRY_MISMATCH")
            if response.attempt!=dispatch.task.attempt or response.dispatch_sha256!=digest(dispatch.model_dump_json().encode()):raise ContractError("STALE_OCR_RESULT")
            if response.result is not None:self.registry.validate_observation_refs(dispatch.task,response.result)
            if response.inference_executed and dispatch.installation_id is None:
                raise ContractError("OCR_PERMIT_SCOPE")
            if dispatch.installation_id is not None:
                if permit_sha256 is None:
                    raise ContractError("OCR_PERMIT_NOT_CURRENT")
                self.require_permit(dispatch,permit_sha256)
            # Local immutable checkpoint uses the same JobStore/atomic blob primitives.
            job=self.jobs.require_current(ctx,job_id,dispatch.task.attempt)
            checkpoint={"dispatch":dispatch.model_dump(mode="json"),"response":response.model_dump(mode="json")}
            if isinstance(dispatch,OcrAdmissionDispatch):
                checkpoint["isolation"]=require_admission_isolation(worker_evidence)
                if dispatch.row_items and response.status=="OK":
                    if not isinstance(layout,dict) or layout.get("dispatch_sha256")!=response.dispatch_sha256:
                        raise ContractError("OCR_LAYOUT_SCOPE")
                    checkpoint["layout"]=layout
                if dispatch.symbol_item is not None and response.status=="OK":
                    require_committed_symbols(dispatch,response,symbols)
                    checkpoint["symbols"]=symbols
                    checkpoint["symbol_response_json"]=response.model_dump_json()
                elif symbols is not None:
                    raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
            elif symbols is not None:
                raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
            if permit_sha256 is not None:
                checkpoint["permit_sha256"]=permit_sha256
            encoded=json.dumps(checkpoint,sort_keys=True).encode()
            p=safe_path(self.jobs.root,f"ocr-results/{ctx.tenant_id.root}/{job.job_id}/{dispatch.task.attempt.attempt_id.root}.json")
            if not atomic_write(p,encoded) and read_bounded(p,len(encoded))!=encoded:raise ContractError("OCR_CHECKPOINT_CONFLICT")
            if permit_sha256 is not None:
                self.require_permit(dispatch,permit_sha256)
            if isinstance(dispatch,OcrAdmissionDispatch):
                require_current_authorization(ctx,"ocr-dispatch-"+response.dispatch_sha256,"ocr-commit",self.auth)
            state="COMPLETED" if response.status=="OK" and all(o.status in ("READ","EMPTY") for o in response.result.observations) else "PARTIAL"
            return self.jobs.transition(ctx,job.job_id,job.revision,state,dispatch.task.attempt,result_sha256=digest(encoded),stage="OCR")

    def record_failure(self,dispatch,state,evidence):
        failure=safe_path(self.jobs.root,f"ocr-failures/{dispatch.execution.tenant_id.root}/{dispatch.task.attempt.attempt_id.root}.json")
        atomic_write(failure,json.dumps({'attempt':dispatch.task.attempt.model_dump(mode='json'),
                                         'state':state,'evidence':evidence},sort_keys=True).encode())

    def execute(self,dispatch,blobs,*,cancel=None):
        if dispatch.execution.semantic_policy.root==PUBLIC_DEVELOPMENT or self.native.blobs.catalog.public_development is not None:
            raise ContractError("PUBLIC_DEVELOPMENT_OCR_DISABLED")
        self.resources.require_dispatch(dispatch.lease,digest(dispatch.model_dump_json().encode()))
        from .contracts.ocr import validate_task_context
        validate_task_context(dispatch.task,dispatch.lease,dispatch.execution,now_ms=int(time.monotonic()*1000))
        parent=self.jobs.get(dispatch.execution,dispatch.parent_job_id)
        if (parent.attempt!=dispatch.task.parent_attempt or parent.revision!=dispatch.task.parent_job_revision or
                parent.result_sha256!=dispatch.task.parent_result_sha256 or parent.state not in ("COMPLETED","PARTIAL")):
            raise ContractError("STALE_NATIVE_PARENT")
        require_current_authorization(dispatch.execution,parent.source.source_id.root,"process",self.auth)
        self.native.blobs.read(parent.source,dispatch.execution)
        engine=self.registry.engine(dispatch.task.engine_id.root)
        if engine.status=="disabled" or any(a.rights_status=="REVOKED" for a in self.registry.engine_artifacts(engine.engine_id.root)):
            raise ContractError("ARTIFACT_RIGHTS_BLOCKED")
        if dispatch.registry_sha256!=bundle_digest(self.registry):raise ContractError("DISPATCH_REGISTRY_MISMATCH")
        run_worker=self.worker.run if self.worker is not None else None
        try:
            if isinstance(dispatch,OcrAdmissionDispatch):
                require_current_authorization(dispatch.execution,"ocr-dispatch-"+digest(dispatch.model_dump_json().encode()),
                                              "ocr-dispatch",self.auth)
                run_worker=getattr(self.worker,"run_admission",None)
                if run_worker is None:
                    raise ContractError("OCR_ADMISSION_ISOLATED_WORKER_REQUIRED")
            permit=self.require_permit(dispatch)
        except (ContractError,OSError):
            self.resources.finish_unstarted(dispatch.lease)
            raise
        job=self.jobs.create(dispatch.execution,dispatch.task.source,dispatch.task.task_id.root,dispatch.registry_sha256)
        job=self.jobs.transition(dispatch.execution,job.job_id,job.revision,"RUNNING",dispatch.task.attempt,stage="OCR")
        run=None;outcome="FAILED"
        try:
            self.resources.started(dispatch.lease)
            options={"permit_sha256":permit} if permit is not None else {}
            run=run_worker(dispatch,blobs,cancel=cancel,**options)
            if run.state=="CANCELLED":
                self.resources.cancel(dispatch.lease);outcome="CANCELLED"
            if run.response is not None:
                with self.jobs.lock:
                    if cancel is not None and cancel.is_set():
                        self.resources.cancel(dispatch.lease);outcome="CANCELLED"
                        current=self.jobs.get(dispatch.execution,job.job_id)
                        if current.state=="RUNNING" and current.attempt==dispatch.task.attempt:
                            self.jobs.transition(dispatch.execution,job.job_id,current.revision,"CANCELLED",dispatch.task.attempt,stage="OCR")
                        raise ContractError("OCR_WORKER_CANCELLED")
                    try:
                        job=self.commit(dispatch,run.response,job.job_id,permit_sha256=permit,worker_evidence=run.evidence,
                                        layout=getattr(run,"layout",None),symbols=getattr(run,"symbols",None))
                    except ContractError as error:
                        self.record_failure(dispatch,"COMMIT_REJECTED",run.evidence|{"checkpoint_error":error.code})
                        current=self.jobs.get(dispatch.execution,job.job_id)
                        if current.state=="RUNNING" and current.attempt==dispatch.task.attempt:
                            self.jobs.transition(dispatch.execution,job.job_id,current.revision,"FAILED",dispatch.task.attempt,
                                                 error_code=error.code,stage="OCR")
                        raise
                outcome="OK" if run.response.status=="OK" else "UNAVAILABLE" if run.response.status=="UNAVAILABLE" else "FAILED"
                run.evidence.setdefault("stages",[]).append(dict(stage="checkpoint_commit",item=None,
                                                               monotonic_ms=time.monotonic_ns()//1_000_000))
                return job,run.response,run.evidence
            if run.state in ("TIMED_OUT","CPU_LIMIT"):outcome="TRANSIENT_FAILURE"
            worker_error="OCR_WORKER_"+run.state
            try:
                current=self.jobs.get(dispatch.execution,job.job_id)
                if current.state=="RUNNING":
                    self.jobs.transition(dispatch.execution,job.job_id,current.revision,
                        "CANCELLED" if outcome=="CANCELLED" else "FAILED",dispatch.task.attempt,error_code=worker_error,stage="OCR")
            except ContractError as error:
                self.record_failure(dispatch,run.state,run.evidence|{"job_update_error":error.code})
                if outcome=="TRANSIENT_FAILURE" and error.code=="AUTHORIZATION_DENIED":
                    raise ContractError(worker_error) from error
                raise
            self.record_failure(dispatch,run.state,run.evidence)
            raise ContractError(worker_error)
        finally:
            # An exception before an OS confirmation retains the reservation.
            if run is not None:
                self.resources.finish(dispatch.lease,outcome,active_processes=run.evidence.get("active_processes"))
                self.worker.purge_attempt(run.directory)

    def cancel(self,dispatch,ctx,event):
        with self.jobs.lock:
            require_current_authorization(ctx,dispatch.task.source.source_id.root,"process",self.auth)
            self.resources.cancel(dispatch.lease)
            job=self.jobs.create(ctx,dispatch.task.source,dispatch.task.task_id.root,dispatch.registry_sha256)
            if job.state in ("QUEUED","RUNNING"):self.jobs.transition(ctx,job.job_id,job.revision,"CANCELLED",job.attempt,stage="OCR")
            event.set()

    def _committed_permit(self,ctx,dispatch,pin):
        if (ctx.principal_id,ctx.request_id,ctx.semantic_policy)!=(dispatch.execution.principal_id,
                dispatch.execution.request_id,dispatch.execution.semantic_policy):
            raise ContractError("OCR_PERMIT_SCOPE")
        self.require_permit(dispatch,pin,completed_context=ctx)

    def read_checkpoint(self,ctx,job_id,*,fresh=False,with_layout=False,with_symbols=False):
        from .contracts.ocr import OcrWorkerResponse
        from .local_store import strict_json
        job=self.jobs.get(ctx,job_id)
        if job.stage!="OCR" or job.state not in ("COMPLETED","PARTIAL"):raise ContractError("OCR_CHECKPOINT_NOT_COMMITTED")
        p=safe_path(self.jobs.root,f"ocr-results/{ctx.tenant_id.root}/{job_id}/{job.attempt.attempt_id.root}.json",must_exist=True)
        data=read_bounded(p,2_000_000,expected_root=self.jobs.root)
        if digest(data)!=job.result_sha256:raise ContractError("OCR_CHECKPOINT_HASH_MISMATCH")
        raw=strict_json(data,2_000_000)
        kind=OcrAdmissionDispatch if raw["dispatch"].get("purpose")=="as_reported_admission" else OcrDispatch
        dispatch=kind.model_validate_json(json.dumps(raw["dispatch"]))
        response=OcrWorkerResponse.model_validate_json(json.dumps(raw["response"]))
        if isinstance(dispatch,OcrAdmissionDispatch):
            require_current_authorization(ctx,"ocr-dispatch-"+response.dispatch_sha256,"ocr-consume",self.auth)
            require_admission_isolation(raw.get("isolation"))
            if dispatch.symbol_item is not None and response.status=="OK":
                if "symbol_response_json" in raw:
                    original=raw["symbol_response_json"]
                    if not isinstance(original,str) or len(original)>1_000_000:
                        raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
                    sealed=OcrWorkerResponse.model_validate_json(original)
                    if sealed!=response or sealed.model_dump_json()!=original:
                        raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
                    response=sealed
                require_committed_symbols(dispatch,response,raw.get("symbols"))
            elif "symbols" in raw or "symbol_response_json" in raw:
                raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
        elif "symbols" in raw or "symbol_response_json" in raw or with_symbols:
            raise ContractError("OCR_COMMITTED_SYMBOL_SCOPE")
        if fresh and "permit_sha256" not in raw:
            raise ContractError("OCR_FRESH_CHECKPOINT_REQUIRED")
        if "permit_sha256" in raw:
            if not isinstance(raw["permit_sha256"],str) or not raw["permit_sha256"]:
                raise ContractError("OCR_PERMIT_SCOPE")
            self._committed_permit(ctx,dispatch,raw["permit_sha256"])
        parent=self.jobs.get(ctx,dispatch.parent_job_id)
        if parent.attempt!=dispatch.task.parent_attempt or parent.result_sha256!=dispatch.task.parent_result_sha256 or parent.revision!=dispatch.task.parent_job_revision:raise ContractError("STALE_NATIVE_PARENT")
        engine=self.registry.engine(dispatch.task.engine_id.root)
        if engine.status=="disabled" or any(a.rights_status=="REVOKED" for a in self.registry.engine_artifacts(engine.engine_id.root)):raise ContractError("ARTIFACT_RIGHTS_BLOCKED")
        if response.result is not None:self.registry.validate_observation_refs(dispatch.task,response.result)
        if with_symbols:
            return dispatch,response,raw.get("layout"),raw.get("symbols")
        return (dispatch,response,raw.get("layout")) if with_layout else (dispatch,response)

    def summarize_checkpoints(self,ctx,job_ids,profile_id,bindings):
        pairs=[];missing=[]
        for job_id in job_ids:
            dispatch,response=self.read_checkpoint(ctx,job_id)
            if response.result is None:missing.append(dispatch.task.engine_id.root)
            else:pairs.append((dispatch.task,response.result))
        summary=collect_supports(pairs,self.registry,profile_id,bindings)
        return summary|{"missing_engines":tuple(missing),"financial_admission":False}


def normalize_observations(task,result,registry,profile_id,*,row_literals=None):
    """Lexical candidates only; explicit role/locale required, no context resolution."""
    from .evidence_cells import rejoin_grouped_cell
    from .native_numbers import normalize
    validate_batch_result(task,result);profile=registry.numeric_profile(profile_id);items={i.item_id:i for i in task.items};values={}
    for reading in result.observations:
        item=items[reading.item_id]
        if item.role is None or reading.status=="FAILED":continue
        if reading.status=="UNREADABLE":
            from .contracts.native import NormalizedToken
            from .contracts.numeric import SourceNumber
            values[reading.reading_id.root]=NormalizedToken(raw_text=reading.raw_text,role=item.role,status="MARK",reasons=("OCR_UNREADABLE",),
                number=SourceNumber(mark="UNREADABLE",presence="ABSENT",raw_text=reading.raw_text,value=None,precision_kind="unknown",display_increment=None))
        else:
            key=reading.reading_id.root
            literal=(row_literals or {}).get(key,reading.raw_text)
            if literal is None:
                continue
            token=normalize(literal,role=item.role,locale=item.locale,profile=profile)
            if (task.kind=="cell" and item.role=="amount" and item.locale.locale=="vi-VN"
                    and key not in (row_literals or {}) and item.input_raster is not None and token.status in ("AMBIGUOUS","INVALID")
                    and (joined:=rejoin_grouped_cell(reading,item.input_raster)) is not None):
                recovered=normalize(joined,role=item.role,locale=item.locale,profile=profile)
                if recovered.status=="NUMERIC":
                    token=recovered.model_copy(update={"reasons":(*recovered.reasons,"OCR_JOINED_GROUP_FRAGMENTS")})
            values[reading.reading_id.root]=token
    return values


def collect_supports(pairs,registry,profile_id,bindings,*,row_literals=None):
    """Preserve every candidate/sign conflict; metadata lineage is not admission."""
    from fractions import Fraction
    from .contracts.ocr import (CandidateSupport,EvidenceSupportSet,OcrCandidate,binding_digest,lineage_relation)
    groups={};unresolved=[]
    for task,result in pairs:
        registry.validate_observation_refs(task,result)
        normalized=normalize_observations(task,result,registry,profile_id,row_literals=row_literals)
        for reading in result.observations:
            value=normalized.get(reading.reading_id.root);binding=bindings.get(reading.item_id.root)
            if (value is None or value.number is None or value.status not in ("NUMERIC","MARK") or binding is None):
                unresolved.append(reading.reading_id.root);continue
            if binding.source!=task.source:raise ContractError("CANDIDATE_CONTEXT_SOURCE_MISMATCH")
            number=value.number
            key=(reading.item_id.root,binding_digest(binding),number.mark,number.presence,
                 (number.value.kind,str(Fraction(number.value.value))) if number.value else None)
            groups.setdefault(key,[]).append((reading,number,binding))
    sets=[];relations=[];by_item={}
    for key,entries in groups.items():
        reading,number,binding=entries[0]
        if any(r.region!=reading.region for r,_,_ in entries):raise ContractError("SUPPORT_REGION_MISMATCH")
        candidate=OcrCandidate(candidate_id="candidate-"+digest(repr(key).encode())[:40],region=reading.region,binding=binding,
            numeric_profile=profile_id,number=number,reading_ids=tuple(r.reading_id for r,_,_ in entries))
        support=tuple(CandidateSupport(reading_id=r.reading_id,region=r.region,binding_sha256=binding_digest(b),number=n,ancestry=r.ancestry) for r,n,b in entries)
        sets.append(EvidenceSupportSet(candidate=candidate,path="ocr",supports=support,native_evidence=(),human_evidence=None))
        by_item[key[0]]=by_item.get(key[0],0)+1
        for i,(left,_,_) in enumerate(entries):
            for right,_,_ in entries[i+1:]:relations.append(lineage_relation(left.ancestry,right.ancestry,registry.artifacts))
    return {"support_sets":tuple(sets),"conflicting_items":tuple(k for k,n in by_item.items() if n>1),
            "unresolved_readings":tuple(unresolved),"lineage_metadata":tuple(relations)}
