"""One bounded FPT As-Reported execution using the existing Core."""
import argparse
from contextlib import ExitStack
from datetime import date
import json
import os
from pathlib import Path
import time
import uuid

from check_b01_checkpoint import checkpoint_bytes
from evidence_runs import new_run, save
import p0_appcontainer as ac
from profile_public_ocr import BUDGET, ROOT, cell_window, install_model, prepared_paddle, worker_profile
from run_fpt_native_window import AUTHORITY, FINANCIAL_PINS, HANDOFF, HANDOFF_SHA, RUNTIME_PINS, NativeStageAuthority, verified_input
from finagent.agent_core import LocalAgent
from finagent.agent_recovery import ScopedNativeRecovery
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import AsReportedBasis, AsReportedCell
from finagent.contracts.base import ContractError
from finagent.contracts.context import ContextBinding, StockPeriod
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext
from finagent.contracts.geometry import RegionRef
from finagent.contracts.native import LocaleProfile, NativeLimits, NativeWindowRequest
from finagent.contracts.ocr import OcrInspectionDispatch, OcrItem
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_store import FinancialStore
from finagent.local_store import BlobStore, JobStore, SyntheticCatalog, atomic_write, digest, read_bounded, safe_path
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator, normalize_observations
from finagent.ocr_permit import permit_scope
from finagent.ocr_resources import LocalOcrResources
from finagent.public_development import AS_REPORTED, AsReportedApproval, FinancialApproval
from finagent.registry import bundle_digest
from finagent.statements import fingerprint


ENGINES = ("paddle-mobile","tesseract-vie-eng")
PERIOD = StockPeriod(as_of=date(2023,12,31),fiscal_year=2023)


def millis():
    return time.monotonic_ns()//1_000_000


class AdmissionAuthority(NativeStageAuthority):
    """The operator grants exact stage resources after checking their inputs."""

    def __init__(self,ctx,source,window):
        super().__init__(ctx,source,window)
        self.extra={(source.source_id.root,"ocr-prepare")}

    def authorize(self,ctx,resource_id,operation):
        normalized=ctx.model_copy(update={"deadline":self.ctx.deadline})
        decision=super().authorize(normalized,resource_id,operation)
        if (self.active and normalized==self.ctx and ctx.deadline.clock_id=="host-monotonic"
                and millis()<ctx.deadline.monotonic_ms<=self.ctx.deadline.monotonic_ms):
            return decision.model_copy(update={"allowed":decision.allowed or (resource_id,operation) in self.extra})
        return decision.model_copy(update={"allowed":False})


def recovery_geometry(source):
    inspections=(
        ("20261207T050959Z-936a4904e3b14a6fb045681c04a218e6",
         "9f50372d1c27348835f6eb3e4c21055e7098e3a7553cc87fd13bcae051d4d854",{"b01-270-1"}),
        ("20261206T082832Z-004e123e3b274239b7ebe90324e66e6a",
         "b2c3e00997ffd1e2bc8f265614550a039833eb018d5f39d5317979c9474c4160",{"b01-400-1","b01-440-1"}),
    )
    geometries={}
    row_target=None
    for run,pin,keys in inspections:
        raw=read_bounded(ROOT/"artifacts/m7/runs"/run/"PUBLIC_OCR_PROFILE.json",128_000)
        if digest(raw)!=pin:
            raise ContractError("FPT_RECOVERY_GEOMETRY_PIN")
        report=json.loads(raw)
        files=checkpoint_bytes(report,Path(report["local_checkpoint_packet"]),set(report["ocr"]["inspection_checkpoint"]))
        dispatch=OcrInspectionDispatch.model_validate_json(files["dispatch"])
        if dispatch.task.source!=source or dispatch.task.engine_id.root!="tesseract-vie-eng" or report["render_dpi"]!=135:
            raise ContractError("FPT_RECOVERY_GEOMETRY_SCOPE")
        for item in dispatch.task.items:
            if item.item_id.root in keys and item.region.page.physical_number==report["page"]:
                geometries[item.item_id.root]=item.region
        if report["page"]==10:
            row_target=RegionRef.model_validate_json(json.dumps(report["ocr"]["row_context"][0]["target"]))
    if set(geometries)!={"b01-270-1","b01-400-1","b01-440-1"} or row_target is None:
        raise ContractError("FPT_RECOVERY_GEOMETRY_SCOPE")
    return geometries,row_target


def same_pixel_window(box):
    # Stay on the inner side of the recorded integer pixel edges under affine roundoff.
    return box.model_copy(update={"x0":box.x0+1e-7,"y0":box.y0+1e-7,"x1":box.x1-1e-7,"y1":box.y1-1e-7})


def bound_cells(result,geometries,row_target):
    raw=(ROOT/"artifacts/m7/runs"/HANDOFF/"B01_CHECKPOINT_VERIFICATION.json").read_bytes()
    if digest(raw)!=HANDOFF_SHA:
        raise ContractError("FPT_HANDOFF_PIN")
    rasters={p.geometry.page.physical_number:p.raster for p in result.pages}
    cells=[]
    paddle_crops={}
    tess_crops={}
    for page in json.loads(raw)["pages"]:
        selected=[(row["printed_code"],column) for row in page["mapped_rows"] for column in row["columns"]
                  if column["context"]["period"]["as_of"]=="2023-12-31"]
        if not selected:
            continue
        for code,column in selected:
            ctx=ContextBinding.model_validate_json(json.dumps(column["context"]))
            item="b01-"+code+"-1"
            padded=cell_window(column,rasters[page["page"]],neighbors=[entry for _,entry in selected])
            region=padded
            if item in geometries:
                area=geometries[item]
                canonical=RegionRef.model_validate_json(json.dumps(column["region"]))
                if area.page!=canonical.page or area.space!=canonical.space or not area.bbox.contains(canonical.bbox):
                    raise ContractError("FPT_RECOVERY_GEOMETRY_SCOPE")
                if item=="b01-270-1":
                    if row_target.page!=canonical.page or row_target.space!=canonical.space or not row_target.bbox.contains(canonical.bbox):
                        raise ContractError("FPT_RECOVERY_GEOMETRY_SCOPE")
                    region=row_target
                    paddle_crops[item]=padded.bbox
                    tess_crops[item]=same_pixel_window(area.bbox)
                else:
                    region=area.model_copy(update={"bbox":same_pixel_window(area.bbox)})
            region=region.model_copy(update={"region_id":"admission-"+item})
            cells.append(AsReportedCell(item_id=item,printed_code=code,region=region,context=ctx,
                reporting=AsReportedBasis(pre_presentation_precision=ctx.precision)))
    return tuple(cells),{"paddle-mobile":paddle_crops,"tesseract-vie-eng":tess_crops}


def installations(root, *, numeric_profile=None):
    candidates={engine:install_model(root,engine) for engine in ENGINES}
    base=candidates[ENGINES[0]][0].bundle
    reviewed={asset.artifact_id:asset for doc,install,_ in candidates.values()
              for asset in doc.bundle.engine_artifacts(install.engine_id.root)}
    registry=base.model_copy(update={"artifacts":tuple(reviewed.get(a.artifact_id,a) for a in base.artifacts)})
    if numeric_profile is not None:
        registry=registry.model_copy(update={"numeric_profiles":(*registry.numeric_profiles,numeric_profile)})
    pin=bundle_digest(registry)
    bound={}
    for engine,(_,original,_) in candidates.items():
        install=original.model_copy(update={"registry_sha256":pin})
        raw=install.model_dump_json().encode()
        atomic_write(root/install.installation_id/"installation.json",raw,replace=True)
        bound[engine]=(install,digest(raw))
    return registry,bound


def isolated_installation(source, destination, installation, manifest_pin):
    original=source/installation.installation_id
    target=destination/installation.installation_id
    target.mkdir(parents=True)
    expected={asset.relative_path:(asset.byte_length,asset.sha256) for asset in installation.files}
    for file in original.rglob("*"):
        ac.verify_plain(file)
        if file.is_dir():
            continue
        name=file.relative_to(original).as_posix()
        limit,pin=expected.get(name,(128000,manifest_pin if name=="installation.json" else None))
        raw=read_bounded(file,limit,expected_root=original)
        if pin is not None and digest(raw)!=pin:
            raise ContractError("FPT_MODEL_STAGE_PIN")
        path=safe_path(target,name)
        atomic_write(path,raw)
        if digest(read_bounded(path,limit,expected_root=target))!=digest(raw):
            raise ContractError("FPT_MODEL_STAGE_PIN")


def publish(ctx,authority,service,coordinator,root,parent,cells,bound,report,acquire,planner):
    approval=AsReportedApproval(source=parent.source,principal=ctx.principal_id,authorizer_ref=ctx.authorizer_ref,
        entity="FPT",period=PERIOD,root=root,parent_id=parent.job_id,jobs=(),
        registry_sha256=bundle_digest(coordinator.registry),cells=cells,financial=FinancialApproval(**FINANCIAL_PINS),
        expires_ms=ctx.deadline.monotonic_ms,owner_pinned_numeric_profile=True)
    output_scope="as-reported-"+fingerprint(approval.model_dump(mode="json"))
    authority.extra.update((output_scope,op) for op in ("execute","verify","deliver"))
    numeric=coordinator.registry.numeric_profiles[0]
    store=FinancialStore(root,service,numeric,coordinator=coordinator,
        installations={installation.installation_id:pin for installation,pin in bound.values()},
        as_reported=approval,execution=ctx)
    index=EvidenceIndex(store)
    today=date.today()
    selection=Selection(entity="FPT",scope="consolidated",periods=(PERIOD,),cutoff=today)
    recovery=ScopedNativeRecovery(store,parent,published=None,ingested=today,effective=PERIOD.as_of,evidence="owner-dev-ingestion",acquire=acquire)
    agent=LocalAgent(store,index,(),recovery=recovery,local_planner=planner)
    ratio="Xin cho biết tỷ lệ nợ kỳ này" if planner is not None else "ratio debt_ratio"
    started=time.perf_counter()
    delivery,trace=agent.execute(ctx,AgentRequest(question=f"fact Assets, fact Debt, {ratio}, evidence Debt",selection=selection))
    report["agent_wall_ms"]=(time.perf_counter()-started)*1000
    verified=time.perf_counter()
    if agent.verifier.deliver(ctx,delivery.receipt,selection)!=delivery:
        raise ContractError("FPT_RECEIPT_NOT_VERIFIED")
    report["receipt_reverification_ms"]=(time.perf_counter()-verified)*1000
    output=json.loads(delivery.artifact)
    report.update(receipt=delivery.receipt,output=output,trace=trace,verified_delivery=True)
    with store.transaction() as db:
        head=store.head(db,parent.source)
    if head is None:
        report["reason"]=next((row["reason"] for row in reversed(trace)
            if row.get("event")=="OCR_CHECKPOINT_RECOVERY" and "reason" in row),"FPT_ADMISSION_UNRESOLVED")
        return
    snapshot=store.snapshot_ref(parent.source,head["rev"],head["pin"])
    with store.transaction() as db:
        acknowledged=db.execute("SELECT 1 FROM acknowledgments WHERE pin=? AND consumer=?",
                                (snapshot.sha256,"m4-evidence-projection")).fetchone() is not None
    report.update(publication=snapshot.model_dump(mode="json"),financial_admission=True,
                  validation=store.inspect(ctx,snapshot)["rules"],outbox_acknowledged=acknowledged)
    authority.active=False
    for name,read in (
        ("receipt_after_revoke",lambda:agent.verifier.deliver(ctx,delivery.receipt,selection)),
        ("evidence_after_revoke",lambda:index.search(ctx,[snapshot])),
    ):
        try:
            read()
        except ContractError as error:
            if error.code!="AUTHORIZATION_DENIED":
                raise
            report[name]="DENIED"
        else:
            raise ContractError("FPT_REVOCATION_NOT_ENFORCED")
    claims={row["target"] for row in output["outcomes"] if "claim" in row}
    evidence_tool=any(row.get("tool")=="search_evidence" and "Debt" in row["targets"] and row.get("status")=="OK"
                      for row in trace)
    if (output["status"]=="CAVEATS" and claims=={"Assets","Debt","debt_ratio"} and evidence_tool
            and all("claim" in row for row in output["outcomes"])):
        report["status"]="DELIVERED"
    else:
        report.update(status="PARTIAL_VERIFIED",reason="FPT_TASK_PLAN_INCOMPLETE")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-planner",action="store_true")
    args=parser.parse_args()
    if not args.local_planner:
        return run_admission(local_planner=False)
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    evidence={}
    try:
        with prepared_paddle(run,evidence,followup_pins=RUNTIME_PINS) as prepared:
            return run_admission(local_planner=True,prepared=prepared)
    finally:
        save(run,"FPT_RUNTIME_PREPARATION.json",evidence)


def run_admission(*,local_planner,prepared=None):
    data,source,window=verified_input()
    geometries,row_target=recovery_geometry(source)
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    report=dict(scope="FPT-B01-2023-agent-recovery",source=source.model_dump(mode="json"),status="BLOCKED",
                financial_admission=False,verified_delivery=False,oracle_used=False,children=[])
    authority=None
    try:
        runtime,cat,native_work,ocr_work,broker=(root/p for p in ("r","c","n","o","b"))
        for folder in (cat,native_work,ocr_work,broker):
            folder.mkdir()
        model_root=broker/"installations"
        model_root.mkdir()
        atomic_write(cat/"manifest.json",json.dumps(dict(gold=False,split="development/regression",
            native_scope="as_reported_admission",ocr_scope="as_reported_admission",records=[{"sha256":source.sha256}])).encode())
        catalog=SyntheticCatalog(cat)
        registry,bound=installations(model_root)
        model_roots={engine:root/("assets-"+str(i)) for i,engine in enumerate(ENGINES)}
        for engine,(installation,pin) in bound.items():
            isolated_installation(model_root,model_roots[engine],installation,pin)
        started=time.perf_counter()
        phases={}
        report["runtime_preparation_phases_ms"]=phases
        try:
            if prepared is None:
                stage=ac.stage(runtime,verify_reopened=True,deadline=started+480,phase_ms=phases)
            else:
                runtime,_,stage,lease,pin,_=prepared
                lease.require(pin)
                report["shared_runtime_pin"]=pin
        finally:
            report["preparation_ms"]=(time.perf_counter()-started)*1000
        hashes=stage["hashes"] if prepared is not None else {row["relative"]:row["sha256"] for row in stage["files"]}
        if any(hashes.get(name)!=sha for name,sha in RUNTIME_PINS.items()):
            raise ContractError("FPT_NATIVE_RUNTIME_PIN")
        report.update(runtime_inventory_sha256=stage["runtime_inventory_sha256"] if prepared is not None else fingerprint(hashes),
                      runtime_immutable_scope="broker-sealed-read-only" if prepared is not None else "per-attempt-read-only")
        with ExitStack() as stack:
            planner=None
            if local_planner:
                from finagent.gateway import LocalIntentPlanner
                from profile_local_intent import AppContainerLocalModel, stage_model

                model_root,model_work=(root/folder for folder in ("mm","mw"))
                for folder in (model_root,model_work):
                    folder.mkdir()
                model_profile={}
                model_stage=time.perf_counter()
                bin_dir=stage_model(model_root,"0.5b",model_profile)
                tool=Path(__file__).with_name("profile_local_intent.py")
                if prepared is None:
                    atomic_write(runtime/tool.name,tool.read_bytes())
                elif stage["planner_tool_sha256"]!=digest(tool.read_bytes()):
                    raise ContractError("FPT_PLANNER_RUNTIME_PIN")
                report["local_planner"]=dict(profile=model_profile,calls=[],stage_ms=(time.perf_counter()-model_stage)*1000)
                model_active=stack.enter_context(worker_profile(root,runtime,cat,model_work,run,"planner",model_profile,
                    models=model_root))
                planner=LocalIntentPlanner(AppContainerLocalModel(
                    runtime,bin_dir,model_work,model_active,report["local_planner"]["calls"],"0.5b",True))
            active=stack.enter_context(worker_profile(root,runtime,cat,native_work,run,"native",report))
            profiles={}
            for engine,(installation,_) in bound.items():
                work=ocr_work/engine
                work.mkdir()
                profiles[engine]=stack.enter_context(worker_profile(root,runtime,cat,work,run,engine,report,
                    models=model_roots[engine]))
                ac.acl(ocr_work,"/grant:r",f"*{profiles[engine][1]}:(X)")
            ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="req-"+uuid.uuid4().hex,
                semantic_policy=AS_REPORTED,authorizer_ref=AUTHORITY,source_tier="public",
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=millis()+60000))
            authority=AdmissionAuthority(ctx,source,window)
            if planner is not None:
                authority.extra.add((planner.RESOURCE,"plan"))
            blobs=BlobStore(broker,authority,catalog)
            stored,_=blobs.put(data,ctx)
            if stored!=source:
                raise ContractError("FPT_SOURCE_PIN")
            jobs=JobStore(broker,authority)
            native=NativeService(blobs,jobs,ac.Workers(native_work,runtime,active,catalog,broker,None,report))
            request=NativeWindowRequest(source=source,execution=ctx,budget=BUDGET,limits=NativeLimits(render_dpi=135),window=window,
                attempt=AttemptRef(task_id="native-"+run.name[-12:],attempt_id="attempt-"+run.name[-12:],epoch=1,
                    lease_id="lease-"+run.name[-12:],owner_id=ctx.principal_id.root,source_revision=source.revision_id))
            parent,result,_=native.process(request,"native-"+run.name[-12:])
            report.update(native_checkpoint_sha256=parent.result_sha256,native_job_state=parent.state)
            if result is None:
                raise ContractError(parent.error_code or "FPT_NATIVE_WINDOW_FAILED")
            cells,crop_boxes=bound_cells(result,geometries,row_target)
            permits={}
            worker=ac.Workers(ocr_work,runtime,active,catalog,broker,registry,report,job_profiles=profiles,
                              model_roots=model_roots,permits=permits)
            resources=LocalOcrResources(broker/"leases",BUDGET.model_copy(update={"ram_bytes":512000000}),
                                       coordinator_ram_reserve=128000000)
            coordinator=OcrCoordinator(native,registry,resources,worker)

            def acquire(ctx,ledger,targets,planning):
                inputs=tuple(OcrItem(item_id=c.item_id,region=c.region,printed_code=c.printed_code,role="amount",
                                     locale=LocaleProfile(locale="vi-VN")) for c in targets)
                requirement=next(h for h in result.ocr_requirements if h.region.page==inputs[0].region.page)
                children=[]
                for engine in ENGINES:
                    ledger.check()
                    ledger.debit("physical")
                    ledger.debit("total")
                    cap,languages=(35000,("eng",)) if engine=="paddle-mobile" else (15000,("vie","eng"))
                    now=millis()
                    end=min(ctx.deadline.monotonic_ms,ledger.deadline)-ledger.profile["reserve_ms"]
                    remaining=6000+(15000 if engine=="paddle-mobile" else 0)
                    child_ctx=ctx.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",
                        monotonic_ms=min(end-remaining,now+cap))})
                    if child_ctx.deadline.monotonic_ms<=now:
                        raise ContractError("OCR_SHARED_DEADLINE_INSUFFICIENT")
                    installation,pin=bound[engine]
                    dispatch,crops=coordinator.prepare(parent.job_id,requirement,child_ctx,engine,
                        items=inputs,installation_id=installation.installation_id,languages=languages,
                        crop_boxes=crop_boxes[engine],row_items=("b01-270-1",) if engine=="tesseract-vie-eng" else ())
                    sha=digest(dispatch.model_dump_json().encode())
                    receipt=permit_scope(dispatch,session=worker.permit_session,host_pid=os.getpid(),
                        installation_sha256=pin,catalog_sha256=catalog.manifest_sha256,runtime_sha256=RUNTIME_PINS["python.exe"])
                    now,utc=millis(),time.time_ns()//1_000_000
                    receipt.update(owner_approval_ref=AUTHORITY,issued_monotonic_ms=now,issued_utc_ms=utc,
                        expires_monotonic_ms=ctx.deadline.monotonic_ms,expires_utc_ms=utc+ctx.deadline.monotonic_ms-now)
                    permit=json.dumps(receipt,sort_keys=True).encode()
                    permits[sha]=permit
                    authority.extra.update({("ocr-permit-"+digest(permit),"ocr-inference"),
                        ("ocr-dispatch-"+sha,"ocr-dispatch"),("ocr-dispatch-"+sha,"ocr-commit")})
                    ledger.trace.append(dict(event="OCR_DISPATCH",engine=engine,items=[i.item_id.root for i in inputs],
                        row_items=dispatch.row_items,dispatch_sha256=sha,deadline_ms=child_ctx.deadline.monotonic_ms))
                    started=time.perf_counter()
                    job,outcome,metrics=coordinator.execute(dispatch,crops,cancel=ledger)
                    if outcome.status=="OK":
                        from finagent.financial_inputs import checkpoint_row_literals
                        authority.extra.add(("ocr-dispatch-"+sha,"ocr-consume"))
                        _,_,layout=coordinator.read_checkpoint(ctx,job.job_id,fresh=True,with_layout=True)
                        recovered=checkpoint_row_literals(dispatch,outcome,layout)
                        normalized=normalize_observations(dispatch.task,outcome.result,registry,
                            registry.numeric_profiles[0].profile_id,row_literals=recovered)
                    else:
                        normalized={}
                    report["children"].append(dict(engine=engine,checkpoint=job.result_sha256,inference=outcome.inference_executed,
                        status=outcome.status,parent=parent.result_sha256,dispatch=sha,permit=digest(permit),
                        wall_ms=(time.perf_counter()-started)*1000,child_profile=outcome.profile,
                        process_reclaimed=metrics["active_processes"]==0,items=[
                            dict(id=o.item_id.root,source_crop=o.input_sha256,status=o.status,
                                 exact_literal=digest(o.raw_text.strip().encode()) if o.raw_text is not None else None,
                                 normalized=normalized[o.reading_id.root].status if o.reading_id.root in normalized else None,
                                 selected_literal=digest(normalized[o.reading_id.root].raw_text.strip().encode())
                                   if o.reading_id.root in normalized and normalized[o.reading_id.root].raw_text else None)
                            for o in (outcome.result.observations if outcome.result else ())]))
                    if not outcome.inference_executed or outcome.status!="OK":
                        raise ContractError(outcome.error_code or "FPT_OCR_INCOMPLETE")
                    children.append(job)
                ledger.check()
                approval=planning.model_copy(update={"jobs":tuple(j.job_id for j in children)})
                resource="as-reported-"+fingerprint(approval.model_dump(mode="json"))
                authority.extra.update((resource,op) for op in ("publish","read","review","consume","execute","verify","deliver"))
                return approval

            publish(ctx,authority,native,coordinator,broker,parent,cells,bound,report,acquire,planner)
    except ContractError as error:
        report["reason"]=error.code
        print(error.code,flush=True)
    except Exception as error:
        report["reason"]=type(error).__name__
        raise
    finally:
        if authority is not None:
            authority.active=False
        report["authority_revoked"]=authority is not None
        try:
            ac.purge_owned(root,temp)
            report["attempt_removed"]=not root.exists()
        finally:
            save(run,"FPT_ADMISSION_EXECUTION.json",report)
    return 0 if report["status"]=="DELIVERED" else 1


if __name__=="__main__":
    raise SystemExit(main())
