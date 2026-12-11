"""Replay the authorized historical same-parent pair into a fresh synthetic M3 database."""
import json
import sys
import time
import uuid
from pathlib import Path
from evidence_runs import baseline,check_baseline,new_run,save

from finagent.contracts.execution import Deadline, ExecutionContext
from finagent.contracts.context import StockPeriod
from finagent.contracts.ocr import OcrInstallation
from finagent.financial_store import FinancialStore
from finagent.local_store import BlobStore, ControlledAuthorizer, JobStore, SyntheticCatalog, digest, safe_path
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator
from finagent.registry import bundle_digest, load_registry_json
from finagent.statements import POLICY, fingerprint


def main():
    if sys.argv[1:] not in ([],["--m4"],["--m5"]):
        raise SystemExit("usage: check_m3_checkpoint_handoff.py [--m4|--m5]")
    m5=sys.argv[1:]==["--m5"]
    m4=m5 or sys.argv[1:]==["--m4"]
    repo=Path(__file__).resolve().parents[1]
    run=new_run(repo,"m5" if m5 else "m4" if m4 else "m3")
    history=baseline(repo)
    mismatch=check_baseline(repo,history)
    if mismatch:
        save(run,"INTEGRITY_FAILURE.json",dict(stage="before",mismatches=mismatch))
        raise SystemExit("Historical evidence mismatch")
    art=repo/"artifacts/ocr"
    historical=json.loads((art/"CAPABILITY_SAME_PARENT.json").read_bytes())
    approved=Path("C:/Users/ADMIN/AppData/Local/FinAgent/M2Synthetic")
    authority=json.loads((art/"CAPABILITY_STORAGE_AUTHORITY.json").read_bytes())
    assert authority["status"]=="OWNER_APPROVED_SYNTHETIC_ONLY" and Path(authority["runtime_root"])==approved
    assert json.loads((art/"NATIVE_RIGHTS_REVIEW.json").read_bytes())["status"]=="OWNER_APPROVED_INTERNAL_SYNTHETIC_UNMODIFIED_USE"
    root=Path(historical["root"])
    assert root.parent==approved and safe_path(approved,root.name,must_exist=True)==root
    assert historical["status"]=="PASS_CONTROLLED_SAME_PARENT_ACTUAL_INTEGRATION"
    registry_bytes=(repo/"config/ocr.candidates.json").read_bytes()
    checks=json.loads((art/"CAPABILITY_HANDOFF_CHECKS.json").read_bytes())["checks"]
    assert [c["sha256"] for c in checks if c["group"]=="candidate_registry_unchanged"]==[digest(registry_bytes)]
    bundle=load_registry_json(registry_bytes).bundle
    assert not any(a.rights_status=="REVOKED" for a in bundle.artifacts)
    bundle=bundle.model_copy(update={"artifacts":tuple(a.model_copy(update={"rights_status":"DEVELOPMENT_ONLY"})
                                                      for a in bundle.artifacts)})
    pins={}
    for name in ("PADDLE","TESSERACT"):
        receipt=json.loads((art/f"CAPABILITY_{name}_batch_raw_PSMNone.json").read_bytes())
        install=OcrInstallation.model_validate_json(json.dumps(receipt["installation"]))
        pins[install.installation_id]=digest(install.model_copy(update={"registry_sha256":bundle_digest(bundle)}).model_dump_json().encode())
    auth=ControlledAuthorizer()
    native=NativeService(BlobStore(root,auth,SyntheticCatalog(repo/"tests/fixtures/ocr")),JobStore(root,auth),None)
    ctx=ExecutionContext(tenant_id="synthetic",principal_id="analyst",request_id="req-m3-ocr",semantic_policy=POLICY,
        authorizer_ref="local",source_tier="public",deadline=Deadline(clock_id="host-monotonic",monotonic_ms=int(time.monotonic()*1000)+55000))
    parent=historical["parent"]
    for op in ("read","publish","consume"):
        auth.grant(ctx,parent["source"]["source_id"],op)
    assert native.jobs.get(ctx,parent["job_id"]).result_sha256==parent["result_sha256"]
    children=[r["job"] for r in historical["records"]]
    assert all(native.jobs.get(ctx,j["job_id"]).result_sha256==j["result_sha256"] for j in children)
    directory=repo/"cache/test-temp"/("m3-replay-"+uuid.uuid4().hex)
    directory.mkdir()
    store=FinancialStore(directory,native,bundle.numeric_profiles[0],coordinator=OcrCoordinator(native,bundle,None,None),installations=pins)
    ref=store.publish(ctx,parent["job_id"],0,"replay",ocr_jobs=tuple(j["job_id"] for j in children))
    result=store.read(ctx,ref)
    auth.grant(ctx,parent["source"]["source_id"],"review")
    evidence=store.inspect(ctx,ref)
    readings={o["engine"]:len(o["readings"]["observations"]) for o in evidence["ocr"]}
    assert len(readings)==2 and all(n==2 for n in readings.values()) and result["facts"]==[]
    assert store.consume(ctx,ref)["applied"] and not store.consume(ctx,ref)["applied"]
    supports=evidence["ocr_support"]["support_sets"]
    assert len(supports)==2 and all(s["candidate"]["binding"]["state"]=="UNKNOWN" for s in supports)
    candidate=supports[0]["candidate"]
    action=dict(candidate=candidate["candidate_id"],region=candidate["region"],binding=fingerprint(candidate["binding"]),
                reason="Historical synthetic readings lack printed financial context")
    revised=store.publish(ctx,parent["job_id"],1,"review-ocr",ocr_jobs=tuple(j["job_id"] for j in children),review=action)
    assert store.inspect(ctx,revised)["review"]["outcome"]=="BLOCK_RETAINED" and not store.read(ctx,revised)["facts"]
    report=dict(status="PASS",command=[sys.executable,*sys.argv],mode="replay actual committed M2 observations",
        new_inference=False,parent=parent["result_sha256"],children=[c["result_sha256"] for c in children],
        database=str(store.path.relative_to(repo)),pin=ref.model_dump(mode="json"),readings=readings,
        installation_pins=pins,support_sets=len(supports),review="BLOCK_RETAINED",facts=0,outcome=result["status"],reason="unresolved financial context")
    if m4:
        from datetime import date
        from finagent.contracts.analytics import Availability
        from finagent.contracts.base import ContractError
        from finagent.evidence_retrieval import EvidenceIndex
        from finagent.financial_inputs import verify_variant
        from finagent.financial_kernel import calculate,operands,DEFINITIONS_SHA256
        from finagent.manifest import pin_manifest

        index=EvidenceIndex(store)
        assert index.apply(ctx,revised) and not index.apply(ctx,revised)
        assert index.search(ctx,[revised])==[]
        period=StockPeriod(as_of=date(2025,12,31),fiscal_year=2025)
        release=Availability(snapshot=revised,published=date(2026,1,2),effective=period.as_of,
                             ingested=date(2026,1,2),evidence="synthetic-checkpoint-replay")
        manifest=pin_manifest(store,ctx,operands("debt_ratio","default",period),[release],entity="Example",scope="separate",
                              cutoff=date(2026,2,1),selection="explicit-revision",knowledge_basis="publication",
                              profile=bundle.numeric_profiles[0],definitions_sha256=DEFINITIONS_SHA256)
        assert calculate(manifest,bundle.numeric_profiles[0],"debt_ratio",period)["status"]=="MISSING"
        dispatch,_=store.coordinator.read_checkpoint(ctx,children[0]["job_id"])
        result=native.read_result(ctx,parent["job_id"])
        item=dispatch.task.items[0]
        requirement=next(h for h in result.ocr_requirements if h.region.page==item.region.page)
        raw=native.read_raster(ctx,parent["job_id"],item.region.page.physical_index)
        for data,crop,expected in ((raw+b"tampered",item,"FINANCIAL_PARENT_RASTER"),
                  (raw,item.model_copy(update={"input_raster":item.input_raster.model_copy(update={"sha256":"0"*64})}),"FINANCIAL_CROP_IDENTITY")):
            try:
                verify_variant(data,requirement,crop)
            except ContractError as error:
                assert error.code==expected
            else:
                raise AssertionError(expected)
        report.update(indexed_numeric_hits=0,calculation_status="MISSING",mutation_rejections=2)
    if m5:
        from finagent.agent_core import LocalAgent
        from finagent.contracts.agent import AgentRequest,Selection
        selection=Selection(entity="Example",scope="separate",periods=(period,),cutoff=date(2026,2,1))
        agent=LocalAgent(store,index,[release])
        delivery,trace=agent.execute(ctx,AgentRequest(question="debt ratio",selection=selection,mode="Useful"))
        artifact=json.loads(delivery.artifact)
        assert artifact["status"]=="ABSTAIN" and artifact["mode"]=="Useful"
        assert all("claim" not in o and not o["citations"] for o in artifact["outcomes"])
        assert agent.verifier.deliver(ctx,delivery.receipt,selection)==delivery
        report.update(agent_artifact=artifact,agent_trace=trace,verifier_receipt="persisted_and_rechecked")
    mismatch=check_baseline(repo,history)
    if mismatch:
        save(run,"INTEGRITY_FAILURE.json",dict(stage="after",mismatches=mismatch,diagnostic=report))
        raise SystemExit("Historical evidence mismatch")
    report.update(run=run.relative_to(repo).as_posix(),baseline_hashes_checked=len(history),exit_code=0)
    save(run,"OCR_HANDOFF.json",report)
    print(json.dumps(report))


if __name__=="__main__":
    main()
