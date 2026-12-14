"""Common runtime preparation and exact two-original VNM execution boundary."""
import argparse
from contextlib import contextmanager
from datetime import date
import json
import os
from pathlib import Path
from time import perf_counter

from evidence_runs import new_run, save
from finagent.agent_core import LocalAgent
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import PublicDevAvailability
from finagent.contracts.base import ContractError
from finagent.contracts.execution import require_current_authorization
from finagent.flow_policy import FLOW_NUMERIC_PROFILE, RULES, policy_manifest
from finagent.financial_kernel import DEFINITIONS_SHA256
from finagent.b01_evidence import FLOW_ROWS
from finagent.local_store import ControlledAuthorizer, atomic_write, digest, strict_json
from finagent.public_development import JointReportedRead
from finagent.statements import fingerprint
import p0_appcontainer as ac
from profile_public_ocr import ROOT
from retain_financial_evidence import JointRetainedReader, RetainedStore, VNM_B02_ROOT, VNM_B02_SOURCES, capture, now_utc
from run_vas_b02 import BUDGET, ENGINES
import run_vas_b02_autonomous as prior
import run_vas_b02_symbol as current
from verified_runtime import RuntimeLease


OPERATION="vas-b02-combined-execute"
QUESTION="Tăng trưởng doanh thu, biến động lợi nhuận gộp và giá vốn, chênh lệch điểm phần trăm biên lợi nhuận gộp FY2024 FY2025"
RETENTION_SECONDS=86400


@contextmanager
def staged_runtime(run,report):
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    runtime=root/"r"
    began=perf_counter()
    try:
        with RuntimeLease(root) as lease:
            stage=ac.stage(runtime,deadline=began+480,phase_ms={},lease=lease)
            native=ROOT/"tools/profile_public_native.py"
            target=runtime/native.name
            expected=digest(native.read_bytes())
            if not atomic_write(target,native.read_bytes()) or lease.file(target)!=expected:
                raise ContractError("VAS_B02_RUNTIME_PIN")
            pin=lease.seal((runtime,))
            lease.require(pin)
            lease.files.clear()
            inventory={row["relative"]:row["sha256"] for row in stage["files"]}
            report.update(runtime=inventory,inventory_sha256=fingerprint(inventory),seal_sha256=pin,
                native_runner_sha256=expected,files=len(inventory),bytes=sum(row["bytes"] for row in stage["files"]),
                staging_wall_ms=(perf_counter()-began)*1000)
            yield runtime,stage,lease,pin
    finally:
        ac.purge_owned(root,temp)
        report["cleanup"]=not root.exists()


def child_pin(path):
    raw=current.artifact(path,limit=4_000_000)
    body=strict_json(raw,4_000_000)
    return dict(path=path,sha256=digest(raw)),body


def activation(older,newer,storage=None):
    a,old=child_pin(older)
    b,new=child_pin(newer)
    if (old!=prior.executable(old["candidate"]["path"],old["review"],old["runtime"]["path"])
            or new!=current.executable(new["review"]["path"],new["runtime"]["path"])
            or old["runtime"]!=new["runtime"] or {old["source"]["sha256"],new["source"]["sha256"]}!=VNM_B02_SOURCES):
        raise ContractError("VAS_B02_COMBINED_CHILDREN")
    controls=sorted(("local_unsynced","backup_excluded","least_privilege_acl","source_and_retention_rights","purge_verified"))
    storage_ref=None
    if storage is not None:
        storage_ref,proof=child_pin(storage)
        ac.verify_plain(VNM_B02_ROOT)
        identity=VNM_B02_ROOT.stat()
        if (proof.get("root")!=str(VNM_B02_ROOT) or set(proof.get("sources",()))!=VNM_B02_SOURCES
                or proof.get("maximum_retention_seconds")!=RETENTION_SECONDS or not VNM_B02_ROOT.is_dir()
                or (proof.get("device"),proof.get("file_id"))!=(identity.st_dev,identity.st_ino)
                or any(proof.get("controls",{}).get(key) is not True for key in controls)):
            raise ContractError("RETENTION_STORAGE_EVIDENCE")
    policy=JointReportedRead.model_validate_json(json.dumps(dict(sources=[old["source"],new["source"]],
        periods=[old["period"],new["scope"]["period"]],entity="VNM",
        financial=dict(template=fingerprint(FLOW_ROWS["B02"]),rules=fingerprint(tuple(r for r in RULES if r[1]=="B02")),
            numeric_profile=fingerprint(FLOW_NUMERIC_PROFILE.model_dump(mode="json")),definitions=DEFINITIONS_SHA256),
        reporting=dict(version="as-reported-b02-1.0",
                       pre_presentation_precision=dict(kind="unknown",display_increment=None,evidence_refs=[])),
        flow_policy=policy_manifest(FLOW_NUMERIC_PROFILE)["policy_sha256"])))
    code={name:digest((ROOT/name).read_bytes()) for name in (
        "tools/run_vas_b02_combined.py","tools/retain_financial_evidence.py","tools/discover_document_context.py",
        "tools/run_vas_b02.py","tools/p0_appcontainer.py","tools/verified_runtime.py","tools/profile_public_ocr.py")}
    return dict(kind=OPERATION,status="OWNER_ACTIVATION_REQUIRED" if storage_ref else "BLOCKED_STORAGE_BOUNDARY",
        children=[a,b],storage=storage_ref,retention=dict(root=str(VNM_B02_ROOT),maximum_seconds=RETENTION_SECONDS,controls=controls),
        policy=policy.model_dump(mode="json"),
        runtime=old["runtime"],code_sha256=code,
        budget=BUDGET.model_dump(mode="json"),engines=list(ENGINES),question=QUESTION)


def summarize_verified_delivery(verifier, context, selection, delivery):
    if delivery!=verifier.deliver(context,delivery.receipt,selection):
        raise ContractError("VAS_B02_COMBINED_RECEIPT")
    artifact=json.loads(delivery.artifact)
    outcomes={row["target"]:row for row in artifact["outcomes"] if row.get("claim") and row.get("relation")}
    if len(artifact["outcomes"])!=4 or set(outcomes)!={"Revenue","Cost","Gross","gross_margin"}:
        raise ContractError("VAS_B02_COMBINED_INCOMPLETE")
    directions={"INCREASED":"tăng","DECREASED":"giảm","UNCHANGED":"giữ nguyên"}
    revenue,margin=(outcomes[key]["relation"] for key in ("Revenue","gross_margin"))
    if any(row["predicate"] not in directions or row["variant"]!="b02_period_comparison" for row in (revenue,margin)):
        raise ContractError("VAS_B02_COMBINED_INCOMPLETE")
    summary=dict(kind="DESCRIPTIVE_CO_MOVEMENT",revenue=revenue["predicate"],gross_margin=margin["predicate"],
        text=f"Doanh thu {directions[revenue['predicate']]}. Biên lợi nhuận gộp {directions[margin['predicate']]}.",
        receipt=delivery.receipt,artifact_sha256=digest(delivery.artifact),
        comparison_proofs=[revenue["proof"],margin["proof"]])
    return artifact,summary


def execute(path,sha256,context,authorizer,*,claim_execution,retire_execution,open_read_phase):
    """Use only trusted authorization ports. No signer or CLI grants are provided."""
    if (isinstance(authorizer,ControlledAuthorizer) or context.tenant_id.root!="public-dev-vn"
            or context.source_tier!="public"):
        raise ContractError("VAS_B02_COMBINED_AUTHORITY")
    scope=OPERATION+"-"+sha256
    require_current_authorization(context,scope,"execute",authorizer)
    body=strict_json(current.artifact(path,sha256),4_000_000)
    if body.get("status")!="OWNER_ACTIVATION_REQUIRED" or body.get("storage") is None:
        raise ContractError("RETENTION_STORAGE_EVIDENCE")
    first,second=body["children"]
    if body!=activation(first["path"],second["path"],body["storage"]["path"]):
        raise ContractError("VAS_B02_COMBINED_MANIFEST")
    if not VNM_B02_ROOT.is_dir():
        raise ContractError("RETENTION_STORAGE_SCOPE")
    require_current_authorization(context,"retention-root-"+digest(str(VNM_B02_ROOT).encode()),"retain-write",authorizer)
    runtime_plan=strict_json(current.artifact(body["runtime"]["path"],body["runtime"]["sha256"]),4_000_000)
    run=new_run(ROOT,"m7")
    report=dict(activation_sha256=sha256,seals=[],status="BLOCKED")
    timing={}
    retained=[]
    retired=False

    def retain(store,ctx,ref,child_report):
        require_current_authorization(context,scope,"execute",authorizer)
        if (ref.source.sha256 not in VNM_B02_SOURCES or len(retained)>=2
                or {item["rule"] for item in child_report["validation"]}!={"B004.revenue","B004.gross"}
                or any(item["outcome"]!="PASS" for item in child_report["validation"]) or child_report["facts"]!=5):
            raise ContractError("VAS_B02_COMBINED_PUBLICATION")
        pin=capture(store,ctx,ref,VNM_B02_ROOT,expires_utc_ms=now_utc()+RETENTION_SECONDS*1000,
            historical=dict(activation=sha256),retention_authorizer=authorizer)
        retained.append((ref,pin))
        report["seals"].append(dict(ref=ref.model_dump(mode="json"),sha256=pin))

    claim_execution(context,scope)
    try:
        require_current_authorization(context,scope,"execute",authorizer)
        with staged_runtime(run,timing) as shared:
            if timing["inventory_sha256"]!=runtime_plan["inventory_sha256"] or timing["seal_sha256"]!=runtime_plan["seal_sha256"]:
                raise ContractError("VAS_B02_COMBINED_RUNTIME")
            if prior.execute(first["path"],first["sha256"],context,authorizer,"gross margin",
                             shared_runtime=shared,seal_publication=retain)!=0 or len(retained)!=1:
                raise ContractError("VAS_B02_COMBINED_FY2024")
            if current.execute(second["path"],second["sha256"],context,authorizer,["gross margin"],
                               shared_runtime=shared,seal_publication=retain)!=0 or len(retained)!=2:
                raise ContractError("VAS_B02_COMBINED_FY2025")
        if not timing["cleanup"]:
            raise ContractError("VAS_B02_COMBINED_CLEANUP")
        retire_execution(context,scope)
        retired=True
        if authorizer.authorize(context,scope,"execute").allowed:
            raise ContractError("VAS_B02_COMBINED_EXECUTION_STILL_CURRENT")
        read_context,read_authorizer=open_read_phase(tuple(retained))
        if (isinstance(read_authorizer,ControlledAuthorizer)
                or (read_context.tenant_id,read_context.source_tier)!=(context.tenant_id,context.source_tier)
                or read_context.authorizer_ref==context.authorizer_ref or read_context.request_id==context.request_id):
            raise ContractError("VAS_B02_COMBINED_AUTHORITY")
        require_current_authorization(read_context,scope,"verify",read_authorizer)
        policy=JointReportedRead.model_validate_json(json.dumps(body["policy"]))
        stores=[RetainedStore(VNM_B02_ROOT,ref,pin,read_context,read_authorizer) for ref,pin in retained]
        today=date.today()
        releases=[PublicDevAvailability(snapshot=ref,published=None,effective=period.end,ingested=today,
                                        evidence="owner-dev-ingestion") for (ref,_),period in zip(retained,policy.periods,strict=True)]
        selection=Selection(entity=policy.entity,scope="consolidated",policy="explicit-original",periods=policy.periods,cutoff=today)
        with JointRetainedReader(*stores,reported=policy) as joint:
            agent=LocalAgent(joint,None,releases)
            delivery,trace=agent.execute(read_context,AgentRequest(question=body["question"],selection=selection))
            artifact,summary=summarize_verified_delivery(agent.verifier,read_context,selection,delivery)
            report.update(status="VERIFIED_DELIVERY",receipt=delivery.receipt,output=artifact,trace=trace,summary=summary)
    finally:
        try:
            if not retired:
                retire_execution(context,scope)
        finally:
            report["shared_runtime_removed"]=timing.get("cleanup",False)
            save(run,"VNM_B02_COMBINED_EXECUTION.json",report)
    return delivery


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage-only",action="store_true")
    parser.add_argument("--prepare",nargs=3,metavar=("FY2024","FY2025","STORAGE_PROOF"))
    parser.add_argument("--prepare-blocked",nargs=2,metavar=("FY2024","FY2025"))
    args=parser.parse_args()
    if sum(map(bool,(args.stage_only,args.prepare,args.prepare_blocked)))!=1:
        parser.error("choose one preparation mode")
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    if args.prepare or args.prepare_blocked:
        name="VNM_B02_COMBINED_ACTIVATION.json" if args.prepare else "VNM_B02_COMBINED_CANDIDATE.json"
        save(run,name,activation(*(args.prepare or args.prepare_blocked)))
    else:
        report=dict(status="BLOCKED",inference=False)
        try:
            with staged_runtime(run,report):
                pass
            report["status"]="VERIFIED_STAGING_ONLY" if report["cleanup"] else "CLEANUP_FAILED"
        finally:
            save(run,"VAS_B02_EXECUTABLE_RUNTIME_INVENTORY.json",report)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
