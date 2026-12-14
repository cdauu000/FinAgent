"""Author an exact execution package and run the Owner-authorized B02 current column."""
import argparse
import json
from datetime import date
from io import BytesIO
from time import perf_counter

from PIL import Image

import p0_appcontainer as ac
from check_vas_flow import audited_vas_basis
from discover_document_context import flow_cell_binding, main as navigate
from evidence_runs import new_run, save
from profile_b01_cells import load_run
from profile_public_ocr import BUDGET, ROOT, bind_crop, worker_profile
from run_document_context import note_spans
from run_fpt_admission import AdmissionAuthority, ENGINES, installations, isolated_installation, millis
from run_fpt_native_window import RUNTIME_PINS
from run_vas_b02 import POLICY, acquire, deliver, denied
from run_vas_b02_symbol import SHA, artifact, code_inventory, inspect_review
from verified_runtime import RuntimeLease

from finagent.agent_core import LocalAgent
from finagent.b01_evidence import FLOW_ROWS, matches_flow_label
from finagent.context_recovery import ScopedContextRecovery
from finagent.contracts.base import ContractError
from finagent.contracts.context import FlowPeriod
from finagent.contracts.execution import AttemptRef, require_current_authorization
from finagent.contracts.geometry import RegionRef
from finagent.contracts.identity import SourceRef
from finagent.contracts.native import NativeLimits, NativeWindow, NativeWindowRequest
from finagent.financial_kernel import DEFINITIONS_SHA256
from finagent.financial_store import FinancialStore
from finagent.flow_policy import FLOW_NUMERIC_PROFILE, RULES, policy_manifest
from finagent.local_store import BlobStore, ControlledAuthorizer, JobStore, SyntheticCatalog, atomic_write, digest, strict_json
from finagent.native_service import NativeService
from finagent.public_development import AS_REPORTED, FinancialApproval, ReportedFlowApproval, ReportedFlowCell
from finagent.registry import bundle_digest
from finagent.statements import fingerprint
from finagent.table_structure import assertion


CANDIDATE = "1c2c6f42a0c98458b342d55504a20a85bc988b29d80510d2d2fdd8a2fdfa2d4a"
SOURCE = "a70f448abc8aa61f0b6d25a281a1af4bf0d46d7309083d18556129cc53620450"
OPERATION = "vas-b02-autonomous-execute"
ISSUER = "CONG TY CO PHAN SUA VIET NAM"
NOTE = ("20261208T005035Z-5b9c61763be64520a16e60f13d43d8f5", "726abe02b543415d919a1301e6f746309a0eccc1b7596caa1c0c9b90d2571b6c")
BASIS = ("20261211T114252Z-c8ad22b7a36947d69c00e65a19be40bc", "69e11bb91ef4d0be6a565924b7517d9a2c910ee28ff545706cf843880ebd9d33")


def candidate(path):
    body = strict_json(artifact(path,CANDIDATE),4_000_000)
    period = FlowPeriod.model_validate_json(json.dumps(body["period"]))
    cells = tuple(ReportedFlowCell.model_validate_json(json.dumps(row["cell"])) for row in body["operands"])
    concepts = {"Sales","Returns","Revenue","Cost","Gross"}
    if (body["source"]["sha256"]!=SOURCE or body["statement"]!="B02" or body["scope"]!="consolidated"
            or body["reporting_variant"]!="as-reported" or body["physical_page"]!=10
            or body["financial_admission"] is not False or body["printed_page"] is not None
            or (period.start,period.end)!=(date(2024,1,1),date(2024,12,31))
            or fingerprint(body["policy"])!=fingerprint(policy_manifest(FLOW_NUMERIC_PROFILE))
            or {cell.context.concept for cell in cells}!=concepts or len(cells)!=5
            or any(cell.item_id!=f"b02-{cell.printed_code}-0" or cell.context.period!=period
                   or cell.region.page.physical_number!=10 or cell.region.page.printed_label is not None
                   or cell.context.ambiguities!=("precision",) or cell.context.precision.kind!="unknown"
                   or cell.region.page.source.model_dump(mode="json")!=body["source"] for cell in cells)):
        raise ContractError("B02_EXECUTION_CANDIDATE_SCOPE")
    return body,period,cells


def executable(candidate_path,review_path,runtime_path):
    body,_,_=candidate(candidate_path)
    review=inspect_review(review_path)
    raw=artifact(runtime_path)
    staged=strict_json(raw,4_000_000)
    runtime=staged["runtime"]
    pins=code_inventory(review)
    pins["tools/run_vas_b02_autonomous.py"]=digest((ROOT/"tools/run_vas_b02_autonomous.py").read_bytes())
    if (staged["status"]!="VERIFIED_STAGING_ONLY" or staged["cleanup"] is not True
            or staged["inventory_sha256"]!=fingerprint(runtime) or not runtime
            or any(runtime.get("Lib/site-packages/"+name.removeprefix("src/"))!=pin
                   for name,pin in pins.items() if name.startswith("src/finagent/"))
            or any(runtime.get(name)!=pin for name,pin in RUNTIME_PINS.items())):
        raise ContractError("B02_EXECUTABLE_RUNTIME_PIN")
    source=SourceRef.model_validate(body["source"])
    for check in (NOTE,BASIS):
        if SourceRef.model_validate(load_run(*check)["source"])!=source:
            raise ContractError("B02_EXECUTION_CONTEXT_SCOPE")
    if audited_vas_basis(load_run(*BASIS),source,ISSUER,2024) is None:
        raise ContractError("B02_EXECUTION_CONTEXT_UNRESOLVED")
    return dict(kind="vas-b02-autonomous-current-1",status="OWNER_ACTIVATION_REQUIRED",operation=OPERATION,
        candidate=dict(path=candidate_path,sha256=CANDIDATE),review=review_path,runtime=dict(path=runtime_path,sha256=digest(raw)),
        runtime_inventory_sha256=fingerprint(runtime),registry_sha256=review["registry_sha256"],
        installations={name:record["installation_sha256"] for name,record in review["installations"].items()},
        code_sha256=pins,code_delta={name:dict(before=pin,after=pins[name]) for name,pin in body["code_sha256"].items() if pins[name]!=pin},
        source=body["source"],issuer=ISSUER,period=body["period"],physical_page=body["physical_page"],policy_sha256=POLICY,
        notes=[list(NOTE)],audit_opinion=list(BASIS),budget=dict(work_ms=60000,ocr_calls=4,retries=0),financial_admission=False)


class AutonomousExecution:
    def __init__(self,path,sha256,context,authorizer,question,*,shared_runtime=None,seal_publication=None):
        self.context,self.authorizer,self.question=context,authorizer,question
        self.shared_runtime,self.seal_publication=shared_runtime,seal_publication
        self.sha256=sha256
        self.resource="vas-b02-autonomous-"+sha256
        self.require()
        self.manifest=strict_json(artifact(path,sha256),4_000_000)
        m=self.manifest
        if m!=executable(m["candidate"]["path"],m["review"],m["runtime"]["path"]):
            raise ContractError("VAS_B02_POLICY_CODE_DELTA")
        self.candidate,self.period,self.expected=candidate(m["candidate"]["path"])
        self.source=SourceRef.model_validate(m["source"])
        self.require(self.source)

    def require(self,source=None):
        ctx=self.context
        if (not SHA.fullmatch(self.sha256) or isinstance(self.authorizer,ControlledAuthorizer) or ctx.tenant_id.root!="public-dev-vn"
                or ctx.principal_id.root!="owner-dev-operator" or ctx.source_tier!="public"
                or ctx.semantic_policy.root!=AS_REPORTED or ctx.deadline.clock_id!="host-monotonic"
                or millis()>=ctx.deadline.monotonic_ms or source is not None and source!=self.source):
            raise ContractError("B02_EXECUTION_AUTHORITY_SCOPE")
        require_current_authorization(ctx,self.resource,OPERATION,self.authorizer)

    def stage(self,runtime,root,stack):
        self.require()
        if self.shared_runtime is not None:
            selected,stage,lease,pin=self.shared_runtime
            if selected!=runtime or fingerprint({row["relative"]:row["sha256"] for row in stage["files"]})!=self.manifest["runtime_inventory_sha256"]:
                raise ContractError("B02_EXECUTABLE_RUNTIME_PIN")
            lease.require(pin)
            self.runtime_lease,self.runtime_pin=lease,pin
            return stage
        lease=stack.enter_context(RuntimeLease(root))
        stage=ac.stage(runtime,deadline=perf_counter()+480,phase_ms={},lease=lease)
        pin=fingerprint({row["relative"]:row["sha256"] for row in stage["files"]})
        if pin!=self.manifest["runtime_inventory_sha256"]:
            raise ContractError("B02_EXECUTABLE_RUNTIME_PIN")
        name="profile_public_native.py"
        atomic_write(runtime/name,(ROOT/"tools"/name).read_bytes())
        if lease.file(runtime/name)!=self.manifest["code_sha256"]["tools/"+name]:
            raise ContractError("B02_EXECUTABLE_RUNTIME_PIN")
        self.runtime_lease,self.runtime_pin=lease,lease.seal((runtime,))
        lease.files.clear()
        self.require()
        return stage

    def prepare(self,root,run,runtime,stack,report):
        self.require()
        broker,cat,work,ocr=(root/name for name in ("admit","admit-cat","admit-native","admit-ocr"))
        for folder in (broker,cat,work,ocr):
            folder.mkdir()
        atomic_write(cat/"manifest.json",json.dumps(dict(gold=False,split="development/regression",
            native_scope="as_reported_admission",ocr_scope="as_reported_admission",records=[{"sha256":self.source.sha256}])).encode())
        catalog=SyntheticCatalog(cat)
        model_root=broker/"installations"
        model_root.mkdir()
        registry,bound=installations(model_root,numeric_profile=FLOW_NUMERIC_PROFILE)
        if (bundle_digest(registry)!=self.manifest["registry_sha256"]
                or {name:pin for name,(_,pin) in bound.items()}!=self.manifest["installations"]):
            raise ContractError("B02_EXECUTABLE_INSTALLATION_PIN")
        native_profile=stack.enter_context(worker_profile(root,runtime,cat,work,run,"admission-native",{}))
        profiles,models={},{}
        for name,(install,pin) in bound.items():
            storage=root/("models-"+name)
            isolated_installation(model_root,storage,install,pin)
            models[name]=storage
            folder=ocr/name
            folder.mkdir()
            profiles[name]=stack.enter_context(worker_profile(root,runtime,cat,folder,run,"admission-"+name,{},models=storage))
            ac.acl(ocr,"/grant:r",f"*{profiles[name][1]}:(X)")
        self.broker,self.catalog,self.registry,self.installations=broker,catalog,registry,bound
        evidence=report.setdefault("admission_worker_evidence",{})
        self.native_worker=ac.Workers(work,runtime,native_profile,catalog,broker,None,evidence)
        self.ocr_worker=ac.Workers(ocr,runtime,native_profile,catalog,broker,registry,evidence,
            job_profiles=profiles,model_roots=models,permits={})

    def complete(self,data,source,entity,current,raster,header,columns,layout_cells,rows,units,formulas,targets,ledger,report):
        self.require(source)
        self.runtime_lease.require(self.runtime_pin)
        report.update(executable_sha256=self.sha256,financial_admission=False,verified_delivery=False,ocr=[],receipts=[],controls={})
        if raster.page.physical_number!=self.manifest["physical_page"] or raster.sha256!=self.candidate["raster_sha256"]:
            raise ContractError("B02_EXECUTION_DISCOVERED_RASTER_DELTA")
        window=NativeWindow(start=raster.page.physical_index,count=1)
        ctx=current.model_copy(update={"semantic_policy":self.context.semantic_policy,"authorizer_ref":self.context.authorizer_ref})
        activation=self

        class ScopedAuthority(AdmissionAuthority):
            def authorize(self,execution,resource_id,operation):
                activation.require(source)
                return super().authorize(execution,resource_id,operation)

        auth=ScopedAuthority(ctx,source,window)
        auth.extra.add((source.source_id.root,"review"))
        try:
            def notes(_ctx,_field):
                return note_spans((NOTE,),source,entity,"consolidated")

            recovery=ScopedContextRecovery(source,entity,"consolidated",auth,notes,verify_lookup=notes)
            verified,_=LocalAgent.recover_context(ctx,recovery,("period",),entity=entity,scope="consolidated",ledger=ledger)
            ledger.check()
            ledger.debit("physical")
            ledger.debit("total")
            ledger.trace.append(dict(tool="retrieve_audit_basis",field="basis",source=source.source_id.root))
            basis=audited_vas_basis(load_run(*BASIS),source,entity,self.period.fiscal_year)
            if (verified.get("period",{}).get("status")!="VERIFIED_DOCUMENT_METADATA" or basis is None or not units
                    or set(formulas)!={"B004.revenue","B004.gross"}):
                raise ContractError("B02_EXECUTION_CONTEXT_UNRESOLVED")
            ledger.check()
            blobs=BlobStore(self.broker,auth,self.catalog)
            if blobs.put(data,ctx)[0]!=source:
                raise ContractError("B02_EXECUTION_SOURCE_PIN")
            service=NativeService(blobs,JobStore(self.broker,auth),self.native_worker)
            key=ctx.request_id.root
            request=NativeWindowRequest(source=source,execution=ctx,budget=BUDGET,window=window,
                limits=NativeLimits(render_dpi=self.candidate["render_dpi"]),attempt=AttemptRef(task_id="native-"+key,
                    attempt_id="attempt-"+key,epoch=1,lease_id="lease-"+key,owner_id=ctx.principal_id.root,
                    source_revision=source.revision_id))
            ledger.debit("physical")
            ledger.debit("total")
            parent,result,_=service.process(request,"native-"+key)
            if result is None or len(result.pages)!=1 or result.pages[0].raster.sha256!=raster.sha256:
                raise ContractError(parent.error_code or "B02_EXECUTION_DISCOVERED_RASTER_DELTA")
            report["native_checkpoint"]=parent.result_sha256
            pixels=service.read_raster(ctx,parent.job_id,window.start)
            cells,crops=self.verify_discovery(source,result.pages[0].raster,pixels,header,columns,layout_cells,rows,
                                            units,basis,verified["period"],formulas,targets)
            report["discovered_crop_pins"]={cell.item_id:cell.input_sha256 for cell in cells}
            for _ in ENGINES:
                ledger.debit("physical")
                ledger.debit("total")
            coordinator,jobs=acquire(ctx,auth,parent,result,service,self.ocr_worker,self.registry,self.installations,
                self.broker,self.catalog,cells,crops,report,verify_literals=True)
            report["committed_jobs"]=jobs
            self.require(source)
            checkpoint=fingerprint([parent.result_sha256,*[entry["checkpoint"] for entry in report["ocr"]]])
            approval=ReportedFlowApproval(source=source,principal=ctx.principal_id,authorizer_ref=ctx.authorizer_ref,
                entity="VNM",period=self.period,root=self.broker,parent_id=parent.job_id,jobs=jobs,
                registry_sha256=bundle_digest(self.registry),cells=cells,financial=FinancialApproval(
                    template=fingerprint(FLOW_ROWS["B02"]),rules=fingerprint(tuple(r for r in RULES if r[1]=="B02")),
                    numeric_profile=fingerprint(FLOW_NUMERIC_PROFILE.model_dump(mode="json")),definitions=DEFINITIONS_SHA256),
                expires_ms=ctx.deadline.monotonic_ms,manifest_sha256=self.sha256,checkpoint_sha256=checkpoint,policy_sha256=POLICY)
            grant="as-reported-"+fingerprint(approval.model_dump(mode="json"))
            auth.extra.update((grant,op) for op in ("publish","read","review","consume","execute","verify","deliver"))
            store=FinancialStore(self.broker,service,FLOW_NUMERIC_PROFILE,coordinator=coordinator,
                installations={install.installation_id:pin for install,pin in self.installations.values()},as_reported=approval,execution=ctx)
            agent,index,ref,selection,receipt=deliver(store,ctx,approval,parent,(self.question,),report)
            if self.seal_publication is not None:
                self.seal_publication(store,ctx,ref,report)
            expired=ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":1})})
            report["controls"]["expired"]=denied(lambda:agent.verifier.deliver(expired,receipt.receipt,selection),
                                                 "AS_REPORTED_AUTH_SCOPE")
            auth.active=False
            report["controls"]["revoked_receipt"]=denied(lambda:agent.verifier.deliver(ctx,receipt.receipt,selection),"AUTHORIZATION_DENIED")
            report["controls"]["revoked_retrieval"]=denied(lambda:index.search(ctx,[ref]),"AUTHORIZATION_DENIED")
            report.update(status="DELIVERED",verified_delivery=True)
        finally:
            auth.active=False
            report["authority_revoked"]=True

    def verify_discovery(self,source,raster,pixels,header,columns,layout_cells,rows,units,basis,period,formulas,targets):
        current=[(i,column) for i,column in enumerate(columns) if column["column_role"]=="current"]
        if len(current)!=1 or digest(pixels)!=raster.sha256:
            raise ContractError("B02_EXECUTION_DISCOVERED_RASTER_DELTA")
        idx,column=current[0]
        column_binding=next(binding for _,_,binding in layout_cells if binding.column_id==column["column_id"])
        discovered={row["printed_code"]:row for row in rows}
        if set(discovered)!={cell.printed_code for cell in self.expected} or len(discovered)!=len(rows):
            raise ContractError("B02_EXECUTION_DISCOVERED_ROWS_DELTA")
        cells,crops=[],{}
        with Image.open(BytesIO(pixels)) as image:
            for expected in self.expected:
                row=discovered[expected.printed_code]
                key=f"b02-{row['printed_code']}-{idx}"
                evidence=row["columns"][idx][1]
                binding=flow_cell_binding(source,header,column,column_binding,row,evidence,units[idx],basis,period)
                target=RegionRef.model_validate(targets[key]["region"])
                item,_=bind_crop(image,pixels,raster,target,key)
                concept,names=FLOW_ROWS["B02"][row["printed_code"]]
                convention=None
                if concept in ("Returns","Cost"):
                    name="B004.revenue" if concept=="Returns" else "B004.gross"
                    convention=assertion("row_role","row",RegionRef.model_validate(formulas[name]),f"{concept}:ordinary-print:positive")
                if (key!=expected.item_id or binding!=expected.context or item.region!=expected.region
                        or item.input_raster.sha256!=expected.input_sha256 or convention!=expected.convention
                        or not matches_flow_label(row["source_label"],names)):
                    raise ContractError("B02_EXECUTION_DISCOVERED_SCOPE_DELTA")
                # Use the fresh requested region for dispatch. Outward pixel rounding was
                # verified above against the exact approved effective region and hash.
                cells.append(expected.model_copy(update={"context":binding,"region":target,
                    "printed_label":row["source_label"],"convention":convention}))
                crops[key]=target.bbox
        return tuple(cells),crops


def execute(path,sha256,context,authorizer,question,*,shared_runtime=None,seal_publication=None):
    activation=AutonomousExecution(path,sha256,context,authorizer,question,
                                    shared_runtime=shared_runtime,seal_publication=seal_publication)
    return navigate([activation.candidate["source_path"],activation.source.sha256,"--scope","consolidated","--entity",ISSUER,
        "--question",question,"--inspection-ocr","--progressive","--continue-cells"],admission=activation)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate")
    parser.add_argument("review")
    parser.add_argument("runtime")
    args=parser.parse_args()
    body=executable(args.candidate,args.review,args.runtime)
    run=new_run(ROOT,"m7")
    name="VNM_FY2024_B02_AUTONOMOUS_EXECUTABLE.json"
    save(run,name,body)
    print((run/name).relative_to(ROOT),digest((run/name).read_bytes()))


if __name__=="__main__":
    main()
