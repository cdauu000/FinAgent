"""Prepare one native parent and exact OCR proposal without an inference grant."""
import hashlib
import io
import json
import sys
import uuid
from datetime import date

from PIL import Image

from evidence_runs import check_baseline, m7_baseline, new_run, save
from m7_hybrid import fixture
from profile_m6 import BUDGET, ROOT, native_setup
from profile_m6_ocr import RUNTIME, historical
from finagent.agent_core import LocalAgent
from finagent.agent_recovery import ScopedOcrRecovery
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import Availability
from finagent.contracts.geometry import RegionRef
from finagent.contracts.native import LocaleProfile
from finagent.contracts.ocr import OcrInstallation, OcrItem
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_inputs import resolve_hybrid_slots
from finagent.financial_store import FinancialStore
from finagent.local_store import digest, safe_path
from finagent.native_pdf import crop_raster
from finagent.ocr_coordinator import OcrCoordinator
from finagent.p0_grade_b import INSTALLATIONS, POLICY_ID, RECOGNIZERS, REGISTRY, REVISION, SLOTS, SOURCE
from finagent.registry import bundle_digest, load_registry_json
from finagent.statements import fingerprint, map_pages


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def check(condition,message):
    if not condition:
        raise RuntimeError(message)


def blocked_agent_probe(run,native,auth,ctx,parent,requirement,bundle,regions,slots):
    """Exercise real planning with only a rejected, empty synthetic starting revision."""
    scratch=safe_path(ROOT,"cache/test-temp/pre-"+uuid.uuid4().hex[:8])
    scratch.mkdir()
    coordinator=OcrCoordinator(native,bundle,None,None)
    store=FinancialStore(scratch,native,bundle.numeric_profiles[0],coordinator=coordinator,
                         installations={row[0]:row[1] for row in INSTALLATIONS.values()},p0_hybrid=True)
    source=parent.source.source_id.root
    auth.grant(ctx,source,"publish")
    try:
        ref=store.publish(ctx,parent.job_id,0,"preflight-empty")
    finally:
        auth.revoke(ctx,source,"publish")
    check(not store.read(ctx,ref)["facts"],"Preflight admitted facts")
    items=tuple(OcrItem(item_id=r["region"]["region_id"],region=RegionRef.model_validate_json(json.dumps(r["region"])),
                        printed_code=None,role="amount",locale=LocaleProfile(locale="vi-VN")) for r in regions)
    recovery=ScopedOcrRecovery(store,ref,parent,requirement,items,engine="tesseract-vie-eng",
                              installation="tess-synthetic",languages=("vie","eng"))
    day=date(2026,2,1)
    release=Availability(snapshot=ref,effective=day,published=day,ingested=day,evidence="authored-hybrid-preflight")
    selection=Selection(entity="Example",scope="separate",periods=tuple(binding.period for binding,_ in slots.values()),
                        cutoff=day)
    agent=LocalAgent(store,EvidenceIndex(store),(release,),recovery=recovery)
    delivery,trace=agent.execute(ctx,AgentRequest(question="trend gross_margin",selection=selection))
    artifact=json.loads(delivery.artifact)
    check(artifact["status"]=="ABSTAIN" and delivery==agent.verifier.deliver(ctx,delivery.receipt,selection)
          and any(event.get("reason")=="OCR_RECOVERY_AUTHORIZATION_DENIED" for event in trace),
          "Preflight did not reach the verified recovery authorization stop")
    save(run,"BLOCKED_AGENT_TRACE.json",dict(request="trend gross_margin",trace=trace,answer=artifact,
                                            receipt_reverified=True,admitted_facts=0,model_dispatches=0))


def main():
    run=new_run(ROOT,"m7")
    print(run, flush=True)
    baseline=m7_baseline(ROOT)
    check(not check_baseline(ROOT,baseline),"Historical evidence mismatch")
    catalog,oracle,source_sha=fixture(run/"fixture")
    check(source_sha==SOURCE,"Fixture differs from the existing F.6 source pin")
    # Independent authored literals and expected equations. Product consumers never read this file.
    dependencies={"Current":{"Sales":"80","Returns":"5","Revenue":"75","Cost":"105"},
                  "Comparative":{"Sales":"60","Returns":"3","Revenue":"57","Cost":"77"}}
    save(run,"ORACLE.json",dict(oracle,dependencies=dependencies,
         mandatory_rules=["B004.revenue","B004.gross"],expected_margin={"Current":"-0.400000","Comparative":"-0.350877"}))
    native,auth,ctx,request=native_setup(run/"native",catalog,"hybrid.pdf")
    for permission in ("publish","consume"):
        auth.revoke(ctx,request.source.source_id.root,permission)
    parent,result,native_metrics=native.process(request,"autonomous-ocr-preflight")
    check(result.route=="HYBRID" and len(result.ocr_requirements)==1
          and request.source.revision_id.root==REVISION,"Native parent scope mismatch")
    bundle=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle
    check(not any(a.rights_status=="REVOKED" for a in bundle.artifacts),"Artifact rights revoked")
    bundle=bundle.model_copy(update={"artifacts":tuple(
        a.model_copy(update={"rights_status":"DEVELOPMENT_ONLY"}) for a in bundle.artifacts)})
    check(bundle_digest(bundle)==REGISTRY,"Registry differs from the existing F.6 pin")
    profile=bundle.numeric_profiles[0]
    slots=resolve_hybrid_slots(result,profile)
    check(len(slots)==2,"Expected two evidence-bound Gross regions")
    requirement=result.ocr_requirements[0]
    raster=native.read_raster(ctx,parent.job_id,0)
    regions=[]
    with Image.open(io.BytesIO(raster)) as image:
        for (page,box),(binding,occurrence) in slots.items():
            name=binding.column_id.lower()
            region=requirement.region.model_copy(update={"region_id":"gross-"+name,"bbox":box})
            crop,provenance=crop_raster(image,requirement.raster,box)
            with crop,io.BytesIO() as buffer:
                crop.save(buffer,format="PNG")
                crop_sha=digest(buffer.getvalue())
            proof=(fingerprint(region.model_dump(mode="json")),fingerprint(binding.model_dump(mode="json")),crop_sha)
            check(page==region.page and proof==SLOTS[binding.column_id],"Region, ContextBinding, or raw crop pin differs")
            regions.append(dict(column=binding.column_id,region=region.model_dump(mode="json"),image=occurrence,
                                binding_sha256=proof[1],crop_sha256=crop_sha,pixels=provenance.width*provenance.height))
    _,rows,issues=map_pages(result,profile,hybrid_slots={},hybrid_native=True)
    actual={column:{r["concept"]:r["scaled"] for r in rows if r["column"]==column and r["clean"]}
            for column in dependencies}
    check(actual==dependencies and not issues,"Printed native closure differs from oracle")
    blocked_agent_probe(run,native,auth,ctx,parent,requirement,bundle,regions,slots)
    worker=ROOT/historical("CAPABILITY_REPRODUCIBILITY.json")["environment"]/"Scripts/python.exe"
    package=worker.parent.parent/"Lib/site-packages/finagent"
    runtime_files={name:dict(installed=sha(package/name) if (package/name).is_file() else None,
                             required=sha(ROOT/"src/finagent"/name))
                   for name in ("ocr_worker_main.py","ocr_permit.py","ocr_adapters.py","contracts/ocr.py","registry.py")}
    engines=[]
    for name in ("CAPABILITY_PADDLE_batch_raw_PSMNone.json","CAPABILITY_TESSERACT_batch_raw_PSMNone.json"):
        prior=historical(name)
        install=OcrInstallation.model_validate_json(json.dumps(prior["installation"])).model_copy(update={"registry_sha256":REGISTRY})
        expected=INSTALLATIONS[install.engine_id.root]
        check(digest(install.model_dump_json().encode())==expected[1],"Normalized installation manifest differs")
        root=safe_path(RUNTIME, candidate_root(prior["root"]),must_exist=True)
        assets=safe_path(root,"installations/"+install.installation_id,must_exist=True)
        for asset in install.files:
            path=safe_path(assets,asset.relative_path,must_exist=True)
            check(path.stat().st_size==asset.byte_length and sha(path)==asset.sha256,"Installed asset integrity failed")
        engines.append(dict(installation=install.model_dump(mode="json"),sha256=expected[1],languages=expected[2],
                            verified_asset_root=str(assets)))
    check(not check_baseline(ROOT,baseline),"Historical evidence changed")
    proposal=dict(status="PENDING_OWNER_APPROVAL",command=[sys.executable,*sys.argv],source=request.source.model_dump(mode="json"),
        catalog_sha256=sha(catalog.root/"manifest.json"),oracle_sha256=sha(run/"ORACLE.json"),
        preflight_parent=parent.model_dump(mode="json"),raster_sha256=requirement.raster.sha256,
        native_metrics=native_metrics,regions=regions,engines=engines,registry_sha256=REGISTRY,recognizers=sorted(RECOGNIZERS),
        runtime=dict(interpreter=str(worker),sha256=sha(worker),modules=runtime_files,
            host_modules={name:sha(ROOT/"src/finagent"/name) for name in
                          ("agent_core.py","agent_recovery.py","ocr_coordinator.py","ocr_worker.py","ocr_resources.py",
                           "financial_inputs.py","financial_validation.py","financial_store.py","p0_grade_b.py")}),
        budget=dict(child=BUDGET.model_dump(mode="json"),aggregate_ram_bytes=512_000_000,
                    coordinator_reserved_bytes=128_000_000,worker_wall_ms=8000,parent_wall_ms=45_000,
                    cycle_window_ms=45_000,
                    sequential=True,attempts_per_engine=1,max_execution_cycles=1),
        authorization=dict(operations=["read","process","ocr-recover","ocr-inference","publish","consume","grade-b-eligibility"],
            admission=POLICY_ID,sink="verified-local-json",permit_binding="exact dispatch + UTC + controller session",
            one_shot="durable create-exclusive claim, crash consumes, revoke after cycle",
            parent_recheck="renew native job under live deadline and recheck source, raster and slot pins",
            model_dispatches=0,grade_b_windows=0,financial_facts_admitted=0,
            blocked_agent_trace_sha256=sha(run/"BLOCKED_AGENT_TRACE.json")),
        blocked=["OWNER_EXECUTION_DECISION_REQUIRED","OCR_WORKER_RUNTIME_CODE_PIN_MISMATCH",
                 "DUAL_ENGINE_AGENT_BROKER_AND_F6_HANDOFF_PENDING"],
        historical_hashes=len(baseline))
    save(run,"OCR_RECOVERY_PROPOSAL.json",proposal)
    print("Proposal SHA-256",sha(run/"OCR_RECOVERY_PROPOSAL.json"))


def candidate_root(path):
    from pathlib import Path
    root=Path(path)
    check(root.parent==RUNTIME,"Inventory artifact outside the controlled root")
    return root.name


if __name__=="__main__":
    main()
