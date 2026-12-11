"""Sequential CPU profiling of the two already authorized OCR installations."""
import json
from datetime import date
from pathlib import Path
from statistics import median
import sys
import threading
import time
import uuid

from evidence_runs import check_baseline,m6_baseline,new_run,save
from profile_m6 import BUDGET,ROOT,context,native_setup,timed
from finagent.contracts.base import ContractError
from finagent.contracts.geometry import Box
from finagent.contracts.native import LocaleProfile
from finagent.contracts.ocr import OcrInstallation,OcrItem
from finagent.financial_store import FinancialStore
from finagent.local_store import SyntheticCatalog,digest,safe_path
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_resources import LocalOcrResources
from finagent.ocr_worker import OcrWorker
from finagent.registry import bundle_digest,load_registry_json
from finagent.statements import fingerprint

ART=ROOT/"artifacts/ocr"
RUNTIME=Path("C:/Users/ADMIN/AppData/Local/FinAgent/M2Synthetic")


def historical(name):
    return json.loads(safe_path(ART,name,must_exist=True).read_bytes())


def setup(directory,catalog=None):
    storage=historical("CAPABILITY_STORAGE_AUTHORITY.json")
    limits=historical("CAPABILITY_RESOURCE_AUTHORITY.json")
    if (Path(storage["runtime_root"])!=RUNTIME or storage["status"]!="OWNER_APPROVED_SYNTHETIC_ONLY"
            or RUNTIME.resolve(strict=True)!=RUNTIME or limits["aggregate_ram_bytes"]!=512000000
            or limits["child_job_ram_bytes"]!=384000000 or limits["coordinator_reserve_bytes"]!=128000000
            or historical("NATIVE_RIGHTS_REVIEW.json")["status"]!="OWNER_APPROVED_INTERNAL_SYNTHETIC_UNMODIFIED_USE"
            or historical("PADDLE_CAPABILITY_INSTALL_GATE.json")["gate"]!="PASS_FOR_OFFLINE_INSTALL_AND_BOUNDED_QUALIFICATION_ATTEMPT"):
        raise ValueError("Controlled OCR authority mismatch")
    catalog=catalog if catalog is not None else SyntheticCatalog(ROOT/"tests/fixtures/ocr")
    bundle=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle
    if any(a.rights_status=="REVOKED" for a in bundle.artifacts):
        raise ValueError("Revoked artifact")
    bundle=bundle.model_copy(update={"artifacts":tuple(a.model_copy(update={"rights_status":"DEVELOPMENT_ONLY"}) for a in bundle.artifacts)})
    install_root=safe_path(directory,"installations")
    install_root.mkdir()
    installations={}
    for name in ("CAPABILITY_PADDLE_batch_raw_PSMNone.json","CAPABILITY_TESSERACT_batch_raw_PSMNone.json"):
        prior=historical(name)
        install=OcrInstallation.model_validate_json(json.dumps(prior["installation"])).model_copy(update={"registry_sha256":bundle_digest(bundle)})
        prior_dir=Path(prior["root"])
        if prior_dir.parent!=RUNTIME or prior_dir.resolve(strict=True)!=prior_dir:
            raise ValueError("Historical installation root mismatch")
        source=safe_path(prior_dir,"installations/"+install.installation_id,must_exist=True)
        target=safe_path(install_root,install.installation_id)
        target.mkdir()
        for asset in install.files:
            data=safe_path(source,asset.relative_path,must_exist=True).read_bytes()
            if digest(data)!=asset.sha256 or len(data)!=asset.byte_length:
                raise ValueError("Historical installation hash mismatch")
            path=safe_path(target,asset.relative_path)
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as f:
                f.write(data)
        payload=install.model_dump_json().encode()
        with safe_path(target,"installation.json").open("xb") as f:
            f.write(payload)
        save(target,"controlled-permit.json",dict(scope="controlled_synthetic_qualification",
            owner_approval_ref="m6-section-12-existing-synthetic-authority",installation_sha256=digest(payload),
            registry_sha256=bundle_digest(bundle),source_catalog_sha256=digest((catalog.root/"manifest.json").read_bytes()),
            expires_monotonic_ms=int(time.monotonic()*1000)+240000,expires_utc_ms=time.time_ns()//1_000_000+240000))
        installations[install.installation_id]=dict(sha256=digest(payload),package_versions=install.packages,
            runtime=install.runtime_version,assets={a.relative_path:a.sha256 for a in install.files})
    relative=historical("CAPABILITY_REPRODUCIBILITY.json")["environment"]
    interpreter=safe_path(ROOT,relative+"/Scripts/python.exe",must_exist=True)
    # The worker-side OCR implementation and adapter stay byte-identical to the reviewed installation.
    site=interpreter.parent.parent/"Lib/site-packages/finagent"
    for name in ("ocr_worker_main.py","ocr_adapters.py","contracts/ocr.py","registry.py"):
        if (site/name).read_bytes()!=(ROOT/"src/finagent"/name).read_bytes():
            raise ValueError("Reviewed worker code mismatch: "+name)
    worker=OcrWorker(directory/"ocr-workers",catalog,bundle,install_root,interpreter=interpreter,aggregate_ram_bytes=512000000)
    resources=LocalOcrResources(directory/"ledger",BUDGET.model_copy(update={"ram_bytes":512000000}),coordinator_ram_reserve=128000000)
    return catalog,bundle,worker,resources,installations


def workload(directory,report):
    report["records"]=[]
    cells=historical("BATCH_FIXTURE_ORACLE.json")["cells"]
    for sample in range(2):
        trial=directory/f"trial-{sample}"
        trial.mkdir()
        catalog,bundle,worker,resources,installations=setup(trial)
        report.update(installations=installations,worker_interpreter=worker.interpreter)
        native,_,ctx,req=native_setup(trial,catalog,"batch.pdf")
        parent,result,stats=native.process(req,"m6-parent")
        requirement=result.ocr_requirements[0]
        items=tuple(OcrItem(item_id=cell["id"],region=requirement.region.model_copy(update={"region_id":cell["id"],
            "bbox":Box(x0=float(cell["bbox"][0]),y0=float(cell["bbox"][1]),x1=float(cell["bbox"][2]),y1=float(cell["bbox"][3]))}),
            printed_code=None,role="amount",locale=LocaleProfile(locale="vi-VN")) for cell in cells)
        coordinator=OcrCoordinator(native,bundle,resources,worker)
        record=dict(trial=sample,source=req.source.sha256,native=stats,engines=[])
        report["records"].append(record)
        ids=[]
        for engine,installation,langs in (("paddle-mobile","paddle-numeric",("eng",)),("tesseract-vie-eng","tess-synthetic",("vie","eng"))):
            (dispatch,blobs),crop=timed(lambda:coordinator.prepare(parent.job_id,requirement,ctx,engine,items=items,
                variant="raw",installation_id=installation,languages=langs))
            entry=dict(engine=engine,crop_prepare=crop,crop_hashes=[i.input_raster.sha256 for i in dispatch.task.items])
            record["engines"].append(entry)
            (job,response,metrics),execution=timed(lambda:coordinator.execute(dispatch,blobs))
            values={o.item_id.root:o.raw_text.rstrip("\r\n") for o in response.result.observations} if response.result else {}
            entry.update(execution=execution,worker=metrics,status=response.status,inference=response.inference_executed,
                         profile=response.profile,values=values,exact=values=={c["id"]:c["raw"] for c in cells},
                         worker_directories_remaining=len(tuple(worker.root.glob("attempt-*"))))
            ids.append(job.job_id)
            if not entry["inference"] or not entry["exact"] or metrics["active_processes"]!=0:
                raise AssertionError("OCR controlled fixture outcome changed")
        scratch=safe_path(ROOT,"cache/test-temp/m6-ocr-"+uuid.uuid4().hex[:12])
        scratch.mkdir()
        store=FinancialStore(scratch,native,bundle.numeric_profiles[0],coordinator=coordinator,
            installations={k:v["sha256"] for k,v in installations.items()})
        ref=store.publish(ctx,parent.job_id,0,"m6-ocr-projection",ocr_jobs=ids)
        projection=store.read(ctx,ref)
        record.update(admitted_facts=len(projection["facts"]),publication=projection["status"])
        assert record["admitted_facts"]==0
        if report["phase"]=="paired":
            compare_scan_publication(record,native,coordinator,ctx,parent,bundle,installations,ids)
    report["wall_medians_ms"]={engine:median(e["execution"]["wall_ms"] for trial in report["records"]
         for e in trial["engines"] if e["engine"]==engine) for engine in ("paddle-mobile","tesseract-vie-eng")}


def compare_scan_publication(record,native,coordinator,ctx,parent,bundle,installations,ids):
    """Paired B3/B4 report for the same real committed OCR checkpoints and F.6 outcome."""
    verified=native.read_rasters
    original=native._read_committed_result
    rows=[]
    try:
        for repetition in range(3):
            expected=None
            arms=("B3","B4") if (repetition+record["trial"])%2==0 else ("B4","B3")
            for arm in arms:
                reads=[]
                def count(*args):
                    reads.append(1)
                    return original(*args)
                def prior(execution,pin):
                    result=native.read_result(execution,pin.job_id)
                    return result,[native.read_raster(execution,pin.job_id,i) for i in range(len(result.pages))]
                native._read_committed_result=count
                native.read_rasters=prior if arm=="B3" else verified
                scratch=safe_path(ROOT,"cache/test-temp/m6-pair-"+uuid.uuid4().hex[:10])
                scratch.mkdir()
                store=FinancialStore(scratch,native,bundle.numeric_profiles[0],coordinator=coordinator,
                                     installations={k:v["sha256"] for k,v in installations.items()})
                ref,measurement=timed(lambda:store.publish(ctx,parent.job_id,0,"m6-paired-scan",ocr_jobs=ids))
                snapshot=store.read(ctx,ref)
                output=fingerprint([snapshot["status"],snapshot["facts"],snapshot["evidence_sha256"]])
                assert snapshot["status"]=="REJECTED" and not snapshot["facts"] and output==(expected or output)
                expected=output
                rows.append(dict(repetition=repetition,arm=arm,manifest_reads=len(reads),proof=output,
                                 facts=0,status=snapshot["status"],**measurement))
    finally:
        native.read_rasters=verified
        native._read_committed_result=original
    record["paired_publication"]=rows


def recovery_workload(directory,report):
    from finagent.agent_core import DEFAULT_BUDGET,LocalAgent
    from finagent.agent_recovery import ScopedOcrRecovery
    from finagent.contracts.agent import AgentRequest,Selection
    from finagent.contracts.analytics import Availability
    from finagent.contracts.context import StockPeriod
    from finagent.contracts.ocr import EvidenceSupportSet
    from finagent.evidence_retrieval import EvidenceIndex
    from finagent.financial_inputs import checkpoint_inputs
    from finagent.financial_validation import ocr_eligibility_issue
    from finagent.statements import fingerprint

    catalog,bundle,worker,resources,installations=setup(directory)
    report["records"]=[]
    profile=DEFAULT_BUDGET|{"version":"m6-synthetic-ocr-1.0.0","ocr":1}
    report.update(profile=profile,profile_sha256=fingerprint(profile),max_child_ms=8000,installations=installations)
    root_run=worker.run
    cells=historical("BATCH_FIXTURE_ORACLE.json")["cells"]
    native,auth,_,request=native_setup(directory,catalog,"batch.pdf")
    coordinator=OcrCoordinator(native,bundle,resources,worker)
    for index,mode in enumerate(("actual","cancel","timeout","late")):
        # Separate documents/jobs for fault probes, never new parents to retry the same Agent run.
        request=request.model_copy(update={"execution":context(auth,request.source),
            "attempt":request.attempt.model_copy(update={"attempt_id":"attempt-"+uuid.uuid4().hex})})
        parent,result,_=native.process(request,"recovery-probe-"+str(index))
        requirement=result.ocr_requirements[0]
        ctx=context(auth,request.source)
        auth.grant(ctx,request.source.source_id.root,"ocr-recover")
        items=tuple(OcrItem(item_id=cell["id"],region=requirement.region.model_copy(update={"region_id":cell["id"],
            "bbox":Box(x0=float(cell["bbox"][0]),y0=float(cell["bbox"][1]),x1=float(cell["bbox"][2]),y1=float(cell["bbox"][3]))}),
            printed_code=None,role="amount",locale=LocaleProfile(locale="vi-VN")) for cell in cells)
        scratch=safe_path(ROOT,"cache/test-temp/m6-rec-"+uuid.uuid4().hex[:10])
        scratch.mkdir()
        store=FinancialStore(scratch,native,bundle.numeric_profiles[0],coordinator=coordinator,
                             installations={k:v["sha256"] for k,v in installations.items()})
        ref=store.publish(ctx,parent.job_id,0,"prior")
        before=store.read(ctx,ref)
        period=StockPeriod(as_of=date(2025,12,31),fiscal_year=2025)
        availability=Availability(snapshot=ref,published=date(2026,1,2),ingested=date(2026,1,2),
                                  effective=period.as_of,evidence="m6-recovery")
        selection=Selection(entity="Example",scope="separate",periods=(period,),cutoff=date(2026,3,1))
        event=threading.Event()
        observation={}
        def observe(dispatch,blobs,*,cancel):
            timer=threading.Timer(0.3,event.set) if mode=="cancel" else None
            if timer:
                timer.start()
            try:
                run=root_run(dispatch,blobs,cancel=cancel,fault_probe=None if mode in ("actual","late") else "startup_stall")
                observation.update(worker=run.evidence,state=run.state,dispatch=dispatch.task.task_id.root)
                if mode=="late":
                    assert run.response is not None and run.response.inference_executed
                    event.set()
                return run
            finally:
                if timer:
                    timer.cancel()
                    timer.join()
        worker.run=observe
        recovery=ScopedOcrRecovery(store,ref,parent,requirement,items,engine="tesseract-vie-eng",
            installation="tess-synthetic",languages=("vie","eng"))
        agent=LocalAgent(store,EvidenceIndex(store),[availability],recovery=recovery)
        question=AgentRequest(question="debt ratio",selection=selection,mode="Useful")
        record=dict(mode=mode,parent=parent.job_id,snapshot=ref.sha256)
        report["records"].append(record)
        try:
            (delivery,trace),timing=timed(lambda:agent.execute(ctx,question,cancel=event.is_set))
            artifact=json.loads(delivery.artifact)
            assert artifact["status"]=="ABSTAIN" and all("claim" not in o for o in artifact["outcomes"])
            assert agent.verifier.deliver(ctx,delivery.receipt,selection)==delivery
            step=next(r for r in trace if r.get("event")=="OCR_RECOVERY")
            record.update(trace=trace,timing=timing,status=artifact["status"],verified=artifact,receipt=delivery.receipt)
            if mode=="actual":
                dispatch,response=coordinator.read_checkpoint(ctx,step["checkpoint"])
                values={o.item_id.root:o.raw_text.rstrip("\r\n") for o in response.result.observations}
                assert response.inference_executed and values=={c["id"]:c["raw"] for c in cells}
                assert step["status"]=="OBSERVED" and step["observations"]==len(values)
                assert tuple(item.region for item in dispatch.task.items)==tuple(item.region for item in items)
                result,rasters=native.read_rasters(ctx,parent)
                inputs,summary=checkpoint_inputs(native,coordinator,store.installations,ctx,parent,result,rasters,
                                                 (step["checkpoint"],),store.profile)
                proofs=[EvidenceSupportSet.model_validate_json(json.dumps(p)) for p in summary["support_sets"]]
                reasons=[ocr_eligibility_issue(p,bundle) for p in proofs]
                assert len(proofs)==len(values) and all(r=="OCR_CONTEXT_UNRESOLVED" for r in reasons)
                assert store.read(ctx,ref)==before
                with store.transaction() as db:
                    assert store.head(db,ref.source)["pin"]==ref.sha256
                record.update(readings=values,admission_blockers=reasons,checkpoint_sha256=inputs[0]["checkpoint"],
                              before=dict(snapshot=ref.sha256,revision=ref.revision,admitted_facts=len(before["facts"])),
                              after=dict(snapshot=ref.sha256,revision=ref.revision,admitted_facts=len(before["facts"]),
                                         observations=len(values),candidates=len(proofs)))
                again,repeat=agent.execute(ctx,question)
                assert any(t.get("reason")=="NO_PROGRESS" for t in repeat)
                assert json.loads(again.artifact)["status"]=="ABSTAIN"
                auth.revoke(ctx,request.source.source_id.root,"ocr-recover")
                denied,denied_trace=agent.execute(ctx,question)
                assert json.loads(denied.artifact)["status"]=="ABSTAIN"
                assert agent.verifier.deliver(ctx,denied.receipt,selection)==denied
                assert any(t.get("reason")=="OCR_RECOVERY_AUTHORIZATION_DENIED" for t in denied_trace)
                record.update(no_progress=repeat,revoked_recovery=denied_trace)
                updated=store.publish(ctx,parent.job_id,1,"new-current-pin")
                try:
                    recovery.require_current(ctx)
                except ContractError as error:
                    assert error.code=="RECOVERY_STALE_SNAPSHOT"
                    record["stale_pin"]=error.code
                else:
                    raise AssertionError("Stale recovery accepted")
            else:
                assert mode=="timeout" and step["reason"]=="OCR_WORKER_TIMED_OUT"
        except ContractError as error:
            if mode not in ("cancel","late") or error.code!="RUN_CANCELLED_OR_TERMINAL":
                raise
            record.update(status=error.code,delivered=False)
        key="parent-"+parent.attempt.attempt_id.root
        assert resources.state["parents"][key]["used"]==1 and resources.state["active"] is None
        assert observation["worker"]["active_processes"]==0
        assert not tuple(worker.root.glob("attempt-*"))
        record.update(observation=observation,original_parent_attempts_used=1,worker_directory_reclaimed=True,
                      admitted_facts=len(store.read(ctx,ref)["facts"]))
        assert record["admitted_facts"]==0


def main():
    if sys.argv[1:] not in (["baseline"],["after"],["paired"],["recovery"]):
        raise SystemExit("usage: profile_m6_ocr.py baseline|after|paired|recovery")
    run=new_run(ROOT,"m6")
    history=m6_baseline(ROOT)
    mismatch=check_baseline(ROOT,history)
    directory=safe_path(RUNTIME,"m6-"+run.name[-12:])
    report=dict(command=[sys.executable,*sys.argv],phase=sys.argv[1],runtime=str(directory),baseline_hashes_checked=len(history))
    if not mismatch:
        try:
            directory.mkdir()
            (recovery_workload if sys.argv[1]=="recovery" else workload)(directory,report)
            report["exit_code"]=0
        except Exception as error:
            report.update(exit_code=1,error=type(error).__name__+":"+str(error))
        mismatch=check_baseline(ROOT,history)
    if mismatch:
        report.update(exit_code=2,mismatches=mismatch)
    save(run,"OCR_PROFILE.json",report)
    print(run.relative_to(ROOT),report["exit_code"],report.get("error",""),report.get("wall_medians_ms"))
    return report["exit_code"]


if __name__=="__main__":
    raise SystemExit(main())
