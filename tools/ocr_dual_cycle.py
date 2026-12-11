"""Prepare and, after a separate Owner decision, run the exact B02 recovery cycle."""
import argparse
import base64
import csv
import getpass
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from evidence_runs import check_baseline, m7_baseline, new_run, save
from ocr_recovery_preflight import check, sha
from p0_f6_verify import claim
from profile_m6 import BUDGET, ROOT, native_setup
from profile_m6_ocr import RUNTIME
from finagent.agent_core import DUAL_OCR_BUDGET, LocalAgent
from finagent.agent_recovery import DUAL_ADMISSION_MS, DUAL_CHILD_MS, DUAL_ENGINES, ScopedDualOcrRecovery
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import Availability
from finagent.contracts.base import ContractError
from finagent.contracts.ocr import OcrInstallation
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_inputs import resolve_hybrid_slots
from finagent.financial_store import FinancialStore
from finagent.local_store import SyntheticCatalog, atomic_write, digest, read_bounded, safe_path
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_permit import permit_scope, permit_time
from finagent.ocr_resources import LocalOcrResources
from finagent.ocr_worker import OcrWorker
from finagent.p0_grade_b import GradeBWindow, INSTALLATIONS, POLICY_ID, REGISTRY, SLOTS
from finagent.registry import bundle_digest, load_registry_json
from finagent.statements import fingerprint

PREVIOUS=ROOT/"artifacts/m7/runs/20261204T084552Z-52558a2e1dce465da6e07bf718554832"
PROPOSAL_SHA="a1c5ba8b6bcf5ca88ff401b10fe819b0584e33cca6cd8a35e0924cbbc408f7e2"
HOST_SOURCE=ROOT/"src/finagent"
SOURCE_OPS=("read","process","publish","consume","ocr-recover","review")
CYCLE_MS=45_000
NATIVE_PARENT_MS=60_000
PRINCIPAL="m6-profiler"  # Existing trusted synthetic native operator from native_setup.


def runtime_inventory(wheel):
    worker_root=wheel.parent.parent
    check(worker_root.parent==ROOT/"cache","Worker package must be staged under a workspace cache directory")
    env=safe_path(worker_root,"venv",must_exist=True)
    site=env/"Lib/site-packages"
    executable=env/"Scripts/python.exe"
    lock=ROOT/"artifacts/ocr/dependencies/capability-final.lock.txt"
    third=tuple(line for line in lock.read_text(encoding="utf-8").splitlines() if not line.startswith("finagent=="))
    effective=worker_root/"third-party.lock.txt"
    check(tuple(effective.read_text(encoding="ascii").splitlines())==third,"Third-party lock differs")
    report=subprocess.run([str(executable),"-I","-B","-c",
        "import importlib.metadata as m,json,sys; import finagent.ocr_worker_main as w;"
        "print(json.dumps(dict(base=sys._base_executable,version=sys.version_info[:3],worker=w.__file__,"
        "packages={i.metadata['Name'].lower().replace('_','-').replace('.','-'):i.version for i in m.distributions()},"
        "sdk_loaded=any(n in sys.modules for n in ('paddleocr','paddle','paddlex','tesserocr')))))"],
        capture_output=True,text=True,check=True)
    observed=json.loads(report.stdout)
    expected=dict(line.split()[0].split("==",1) for line in third)|{"finagent":"0.1.0"}
    check(observed["version"]==[3,12,10] and not observed["sdk_loaded"] and observed["packages"]==expected
          and Path(observed["worker"])==site/"finagent/ocr_worker_main.py","Worker interpreter or distribution closure differs")
    verified={}
    records=[]
    for record in sorted(site.glob("*.dist-info/RECORD")):
        records.append((record.parent.name,sha(record)))
        with record.open(newline="",encoding="utf-8") as handle:
            for rel,pin,size in csv.reader(handle):
                if not pin:
                    continue
                path=(site/rel).resolve(strict=True)
                expected_hash="sha256="+base64.urlsafe_b64encode(bytes.fromhex(sha(path))).decode().rstrip("=")
                check(path.is_relative_to(env) and expected_hash==pin and path.stat().st_size==int(size),"Worker RECORD mismatch: "+rel)
                if rel.startswith("finagent/") and rel.endswith(".py"):
                    installed=sha(path)
                    check(installed==sha(HOST_SOURCE/rel.removeprefix("finagent/")),"Installed worker code mismatch")
                    verified[rel.removeprefix("finagent/")]=installed
    check(len(records)==len(expected) and len(verified)==len(list(HOST_SOURCE.rglob("*.py"))),"Incomplete worker RECORD")
    return dict(executable=str(executable),executable_sha256=sha(executable),base=observed["base"],
                base_sha256=sha(Path(observed["base"])),pyvenv_sha256=sha(env/"pyvenv.cfg"),wheel=str(wheel),
                wheel_sha256=sha(wheel),third_party_lock_sha256=sha(effective),original_lock_sha256=sha(lock),
                distribution_records=records,packages=expected,code=verified)


def manifest_body(wheel):
    proposal=PREVIOUS/"OCR_RECOVERY_PROPOSAL.json"
    check(sha(proposal)==PROPOSAL_SHA,"Historical proposal pin differs")
    prior=json.loads(proposal.read_bytes())
    check(sha(PREVIOUS/"ORACLE.json")==prior["oracle_sha256"] and
          sha(PREVIOUS/"fixture/hybrid.pdf")==prior["source"]["sha256"] and
          sha(PREVIOUS/"fixture/manifest.json")==prior["catalog_sha256"],"Source or oracle pin differs")
    for entry in prior["engines"]:
        install=OcrInstallation.model_validate_json(json.dumps(entry["installation"]))
        root=Path(entry["verified_asset_root"])
        check(root.parent.parent.parent==RUNTIME and digest(install.model_dump_json().encode())==entry["sha256"],
              "Model installation pin differs")
        for asset in install.files:
            path=safe_path(root,asset.relative_path,must_exist=True)
            check(sha(path)==asset.sha256 and path.stat().st_size==asset.byte_length,"Model asset pin differs")
    baseline=m7_baseline(ROOT)
    check(len(baseline)==295 and not check_baseline(ROOT,baseline),"Historical evidence mismatch")
    return dict(status="AWAITING_OWNER_APPROVAL",prior_proposal_sha256=PROPOSAL_SHA,
                runner_sha256=sha(Path(__file__)),native_setup_sha256=sha(ROOT/"tools/profile_m6.py"),
                runtime=runtime_inventory(wheel),host_python_sha256=sha(Path(sys.executable)),
                operator=getpass.getuser(),principal=PRINCIPAL,tenant="synthetic",
                **{k:prior[k] for k in ("source","catalog_sha256","oracle_sha256","preflight_parent","raster_sha256","regions",
                                       "registry_sha256","recognizers","engines")},
                budget=dict(agent=DUAL_OCR_BUDGET,child=BUDGET.model_dump(mode="json"),child_ms=DUAL_CHILD_MS,
                            admission_ms=DUAL_ADMISSION_MS,parent_ms=NATIVE_PARENT_MS,permit_and_grade_window_ms=CYCLE_MS,
                            max_attempts=2,concurrency=1,aggregate_bytes=512_000_000,coordinator_reserve=128_000_000),
                authority=dict(source_ops=SOURCE_OPS,dispatch_op="ocr-inference",grade_op="grade-b-eligibility",
                               grade_policy=POLICY_ID,claim="CREATE_NEW once keyed by final manifest SHA-256",
                               binding="request, source, native parent, dispatch, worker session, UTC and monotonic expiry",
                               cleanup="Windows Job reclaim, purge attempt files, revoke permit, Grade B and source grants",
                               scope="One trend gross_margin on two Gross cells, with eight native operands and four B004 checks"),
                request="trend gross_margin",sink="local-verified-json",inference_started=False)


class ClaimedCycle:
    def __init__(self,decision,worker,native,ctx,parent,runtime_hash,catalog_hash):
        self.decision,self.worker,self.auth=decision,worker,native.blobs.authorizer
        self.ctx,self.parent=ctx,parent
        self.runtime_hash,self.catalog_hash=runtime_hash,catalog_hash
        self.issued_ms=time.monotonic_ns()//1_000_000
        self.issued_utc=time.time_ns()//1_000_000
        self.expires_ms=min(self.issued_ms+CYCLE_MS,ctx.deadline.monotonic_ms)
        self.expires_utc=self.issued_utc+self.expires_ms-self.issued_ms
        self.grants=[]
        self.engines=[]
        self.window=None

    def grant(self,resource,operation):
        self.auth.grant(self.ctx,resource,operation)
        self.grants.append((resource,operation))

    def require_until(self,deadline_ms=None):
        now_ms=time.monotonic_ns()//1_000_000
        if not permit_time(self.permit_window,now_ms+1 if deadline_ms is None else deadline_ms,now_ms=now_ms,
                           utc_ms=time.time_ns()//1_000_000):
            raise ContractError("OCR_PERMIT_NOT_CURRENT")

    @property
    def permit_window(self):
        return dict(issued_monotonic_ms=self.issued_ms,expires_monotonic_ms=self.expires_ms,
                    issued_utc_ms=self.issued_utc,expires_utc_ms=self.expires_utc)

    def permit(self,ctx,dispatch):
        engine=dispatch.task.engine_id.root
        if (ctx!=self.ctx or dispatch.parent_job_id!=self.parent.job_id or dispatch.task.source!=self.parent.source
                or tuple(self.engines+[engine])!=DUAL_ENGINES[:len(self.engines)+1]):
            raise ContractError("OCR_PERMIT_SCOPE")
        self.require_until(dispatch.task.deadline.monotonic_ms)
        install,installation_sha,_=INSTALLATIONS[engine]
        record=permit_scope(dispatch,session=self.worker.permit_session,host_pid=os.getpid(),
                            installation_sha256=installation_sha,catalog_sha256=self.catalog_hash,
                            runtime_sha256=self.runtime_hash)
        raw=json.dumps(dict(record,owner_approval_ref=self.decision,**self.permit_window),sort_keys=True).encode()
        if not atomic_write(safe_path(self.worker.installations,install+"/controlled-permit.json"),raw):
            raise ContractError("OCR_PERMIT_ALREADY_ISSUED")
        self.grant("ocr-permit-"+digest(raw),"ocr-inference")
        self.engines.append(engine)

    def grade_b(self,ctx,parent,jobs):
        if ctx!=self.ctx or parent!=self.parent or tuple(self.engines)!=DUAL_ENGINES or self.window is not None:
            raise ContractError("OCR_GRADE_AUTHORITY_SCOPE")
        self.require_until()
        self.window=GradeBWindow(parent.source.source_id.root,parent.job_id,jobs,self.issued_ms,self.expires_ms,
                                 self.issued_utc//1000,self.expires_utc//1000,self.decision)
        self.grant(self.window.resource,"grade-b-eligibility")
        return self.window

    def revoke(self):
        for resource,operation in reversed(self.grants):
            self.auth.revoke(self.ctx,resource,operation)
        for operation in SOURCE_OPS:
            self.auth.revoke(self.ctx,self.parent.source.source_id.root,operation)


def execute(final_path,approved_hash):
    raw=final_path.read_bytes()
    check(digest(raw)==approved_hash and len(approved_hash)==64,"Exact Owner-approved manifest SHA required")
    final=json.loads(raw)
    expected=json.loads(json.dumps(manifest_body(Path(final["runtime"]["wheel"]))))
    check(final==expected,"Final package differs")
    run=new_run(ROOT,"m7")
    # Any restart after this durable claim is consumed, including a partial run.
    claim(safe_path(ROOT,"artifacts/m7/grade-b-"+approved_hash+".json"),
          dict(state="CONSUMED",decision_sha256=approved_hash,principal=PRINCIPAL,execution=run.name))
    scratch=safe_path(ROOT,"cache/test-temp/dual-"+run.name[-8:])
    scratch.mkdir()
    runtime=safe_path(RUNTIME,"dual-"+run.name[-12:])
    runtime.mkdir()
    catalog=SyntheticCatalog(PREVIOUS/"fixture")
    bundle=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle
    check(not any(a.rights_status=="REVOKED" for a in bundle.artifacts),"Registry rights revoked")
    bundle=bundle.model_copy(update={"artifacts":tuple(a.model_copy(update={"rights_status":"DEVELOPMENT_ONLY"})
                                                    for a in bundle.artifacts)})
    check(bundle_digest(bundle)==REGISTRY,"Registry pin differs")
    worker=OcrWorker(runtime/"workers",catalog,bundle,runtime/"installations",
                     interpreter=final["runtime"]["executable"],aggregate_ram_bytes=512_000_000)
    for entry in final["engines"]:
        install=OcrInstallation.model_validate_json(json.dumps(entry["installation"]))
        dest=safe_path(worker.installations,install.installation_id)
        dest.mkdir()
        origin=Path(entry["verified_asset_root"])
        check(atomic_write(dest/"installation.json",install.model_dump_json().encode()),"Installation manifest already exists")
        for asset in install.files:
            raw=safe_path(origin,asset.relative_path,must_exist=True).read_bytes()
            check(digest(raw)==asset.sha256 and len(raw)==asset.byte_length,"Asset changed before staging")
            check(atomic_write(safe_path(dest,asset.relative_path),raw),"Asset already exists")
    native,auth,ctx,request=native_setup(runtime,catalog,"hybrid.pdf",deadline_ms=NATIVE_PARENT_MS)
    parent,native_result,native_metrics=native.process(request,"dual-approved-native")
    check(len(native_result.ocr_requirements)==1 and parent.source.model_dump(mode="json")==final["source"]
          and ctx.principal_id.root==PRINCIPAL,"Fresh native parent scope differs")
    requirement=native_result.ocr_requirements[0]
    check(requirement.raster.sha256==final["raster_sha256"],"Fresh parent raster differs")
    resources=LocalOcrResources(runtime/"ledger",BUDGET.model_copy(update={"ram_bytes":512_000_000}),
                                coordinator_ram_reserve=128_000_000)
    coordinator=OcrCoordinator(native,bundle,resources,worker)
    profile=bundle.numeric_profiles[0]
    store=FinancialStore(scratch,native,profile,coordinator=coordinator,
                         installations={row[0]:row[1] for row in INSTALLATIONS.values()},p0_hybrid=True)
    initial=store.publish(ctx,parent.job_id,0,"dual-empty")
    day=date(2026,2,1)
    release=Availability(snapshot=initial,published=day,ingested=day,effective=day,evidence="authored-hybrid-b02")
    periods=tuple(sorted((binding.period for binding,_ in resolve_hybrid_slots(native_result,profile).values()),
                         key=lambda period:period.end))
    check(len(periods)==2,"Fresh parent has missing Gross regions")
    selection=Selection(entity="Example",scope="separate",periods=periods,cutoff=day)
    authority=ClaimedCycle(approved_hash,worker,native,ctx,parent,final["runtime"]["executable_sha256"],final["catalog_sha256"])
    agent=LocalAgent(store,EvidenceIndex(store),(release,),
                     recovery=ScopedDualOcrRecovery(store,release,parent,requirement,authority))
    delivery=None
    report=dict(initial=initial.model_dump(mode="json"),native=native_metrics,decision=approved_hash)
    started=time.perf_counter()
    try:
        authority.grant(parent.source.source_id.root,"ocr-recover")
        delivery,trace=agent.execute(ctx,AgentRequest(question=final["request"],selection=selection))
        check_started=time.perf_counter()
        check(agent.verifier.deliver(ctx,delivery.receipt,selection)==delivery,"Receipt verification differs")
        report.update(answer=json.loads(delivery.artifact),trace=trace,receipt=delivery.receipt,
                      delivery_sha256=digest(delivery.artifact),receipt_recheck_ms=(time.perf_counter()-check_started)*1000)
        if authority.window is not None and report["answer"]["status"]=="ANSWER":
            ref=next(r["snapshot"] for r in trace if r.get("event")=="OCR_ADMISSION")
            recovered=store.ref(parent.source,2,ref)
            authority.grant(parent.source.source_id.root,"review")
            evidence=store.inspect(ctx,recovered)
            report["b004"]=[r for r in evidence["rules"] if r["rule"] in {"B004.gross","B004.revenue"}]
            report["admitted"]=recovered.model_dump(mode="json")
            # The oracle is read only after F.6 and verified delivery.
            oracle=json.loads((PREVIOUS/"ORACLE.json").read_bytes())
            expected={name:oracle[name]["raw"] for name in ("current","comparative")}
            literals=[{row["item_id"].removeprefix("gross-"):row["raw_text"].strip()
                       for row in child["readings"]["observations"]} for child in evidence["ocr"]]
            report["oracle_literal_match"]=len(literals)==2 and all(readings==expected for readings in literals)
    except (ContractError,OSError) as error:
        report["blocked"]=error.code if isinstance(error,ContractError) else type(error).__name__
        raise
    finally:
        authority.revoke()
        report.update(wall_ms=(time.perf_counter()-started)*1000,reservation=resources.state["active"],
                      permit_count=len(authority.engines),remaining_attempt_dirs=len(tuple(worker.root.glob("attempt-*"))))
        failure_root=safe_path(runtime,"ocr-failures/"+ctx.tenant_id.root)
        report["ocr_failures"]=[json.loads(read_bounded(path,64_000,expected_root=failure_root))
                                for path in sorted(failure_root.glob("attempt-*.json"))]
        if delivery is not None:
            try:
                agent.verifier.deliver(ctx,delivery.receipt,selection)
            except ContractError as error:
                report["post_revoke_delivery"]=error.code
            else:
                report["post_revoke_delivery"]="ALLOWED"
        if "admitted" in report:
            try:
                store.read(ctx,recovered)
            except ContractError as error:
                report["post_revoke_snapshot"]=error.code
            else:
                report["post_revoke_snapshot"]="ALLOWED"
        save(run,"OCR_EXECUTION.json",report)
        if "admitted" in report:
            check(report["post_revoke_delivery"]!="ALLOWED" and report["post_revoke_snapshot"]!="ALLOWED",
                  "Post-revocation financial access was allowed")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    prepare=sub.add_parser("prepare")
    prepare.add_argument("wheel",type=Path)
    run=sub.add_parser("execute")
    run.add_argument("manifest",type=Path)
    run.add_argument("--owner-approved-sha256",required=True)
    args=parser.parse_args()
    if args.command=="prepare":
        folder=new_run(ROOT,"m7")
        manifest=manifest_body(args.wheel.resolve(strict=True))
        save(folder,"FINAL_OCR_EXECUTION_MANIFEST.json",manifest)
        final=folder/"FINAL_OCR_EXECUTION_MANIFEST.json"
        print(final,sha(final))
    else:
        execute(args.manifest.resolve(strict=True),args.owner_approved_sha256)


if __name__=="__main__":
    main()
