"""Run the Owner-authorized FPT native stage from the exact original bytes."""
import json
import os
from pathlib import Path
import time
import uuid

from evidence_runs import new_run, save
import p0_appcontainer as ac
from profile_public_ocr import B01_REVISION, B01_SHA, BUDGET, ROOT, load_source, worker_profile
from finagent.b01_evidence import B01_TEMPLATE, B003_DEPENDENCIES, B003_ROWS
from finagent.contracts.base import ContractError
from finagent.contracts.context import ContextBinding
from finagent.contracts.execution import AttemptRef, AuthorizationDecision, Deadline, ExecutionContext
from finagent.contracts.identity import TenantId
from finagent.contracts.native import NativeLimits, NativeWindow, NativeWindowRequest
from finagent.financial_kernel import DEFINITIONS_SHA256
from finagent.local_store import BlobStore, JobStore, SyntheticCatalog, atomic_write, digest, read_bounded, source_for
from finagent.native_service import NativeService
from finagent.public_development import AS_REPORTED
from finagent.registry import load_registry_json
from finagent.statements import fingerprint


HANDOFF = "20261206T140630Z-51d414b7dad94f70b2a4d557f95ebbe8"
HANDOFF_SHA = "9c7706c4cf883c07e687b4747cec480b6a91a2151e9f8051565532d2a516bd6d"
FINANCIAL_PINS = {
    "template":"d3d186072d887c9e0400197de9605f7e37656f5de52cba7241a45d9bf27819ec",
    "rules":"dcf4b4d72356408174bc511552fe74cae377f1b8388ad0f5f43a4034805981c0",
    "numeric_profile":"5288972b47230303fcac8b9a9547a1bf03c6ae1f377c341bc42bc6795ec99ba4",
    "definitions":"f460de5b442e795cc1f44fd13111b0e71080d2641cd0800dd20b125009391482",
}
RUNTIME_PINS = {
    "python.exe":"4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a",
    "Lib/site-packages/pypdfium2_raw/pdfium.dll":"42d87f68957d745ce9377dfb1d8d63691e19082a7ec29ff421d22779d3142b29",
}
AUTHORITY = "owner-fpt-b01-20231231-native"


class NativeStageAuthority:
    """This operator session issues source and window permissions after verification."""

    def __init__(self, ctx, source, window):
        self.ctx=ctx
        self.access=frozenset({("ingest","create"),(source.source_id.root,"read"),
            (source.source_id.root,"process"),(window.resource(source),"read"),(window.resource(source),"process")})
        self.active=True

    def authorize(self, ctx, resource_id, operation):
        current=self.ctx.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000,clock_id="host-monotonic")>0
        return AuthorizationDecision(tenant_id=ctx.tenant_id,principal_id=ctx.principal_id,
            resource_id=resource_id,operation=operation,decision_ref=self.ctx.authorizer_ref,
            allowed=self.active and ctx==self.ctx and current and (resource_id,operation) in self.access)


def verified_input():
    runs=ROOT/"artifacts/m7/runs"
    path=runs/HANDOFF/"B01_CHECKPOINT_VERIFICATION.json"
    raw=read_bounded(path,1_000_000,expected_root=path.parent)
    if digest(raw)!=HANDOFF_SHA:
        raise ContractError("FPT_HANDOFF_PIN")
    handoff=json.loads(raw)
    report=runs/handoff["source_run"]/"PUBLIC_OCR_PROFILE.json"
    original=read_bounded(report,3_000_000,expected_root=report.parent)
    if digest(original)!=handoff["profile_sha256"]:
        raise ContractError("FPT_SOURCE_MANIFEST_PIN")
    data=load_source(json.loads(original)["source_path"],B01_SHA,8_000_000)
    source=source_for(data,TenantId("public-dev-vn"))
    registry=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle
    pins=dict(template=fingerprint([B01_TEMPLATE,B003_ROWS]),rules=fingerprint(B003_DEPENDENCIES),
        numeric_profile=fingerprint(registry.numeric_profiles[0].model_dump(mode="json")),definitions=DEFINITIONS_SHA256)
    if (source.revision_id.root!=B01_REVISION or source.model_dump(mode="json")!=handoff["source"]
            or pins!=FINANCIAL_PINS or handoff["f6_handoff"]["proposed_policy_pins"]!=FINANCIAL_PINS):
        raise ContractError("FPT_OWNER_SCOPE")
    contexts=[ContextBinding.model_validate_json(json.dumps(cell["context"]))
              for page in handoff["pages"] for row in page["mapped_rows"] for cell in row["columns"]
              if cell["context"]["period"]["as_of"]=="2023-12-31"]
    if (len(contexts)!=6 or {b.concept for b in contexts}!=set(B003_ROWS)
            or any(b.source!=source or b.scope!="consolidated" or b.basis!="VAS" or b.currency!="VND"
                   or b.unit_multiplier.value!="1" for b in contexts)):
        raise ContractError("FPT_CONTEXT_SCOPE")
    pages={e.evidence.region.page.physical_index for b in contexts for e in b.evidence}
    first,last=min(pages),max(pages)
    return data,source,NativeWindow(start=first,count=last-first+1)


def main():
    data,source,window=verified_input()
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    record=dict(scope=AUTHORITY,source=source.model_dump(mode="json"),handoff_sha256=HANDOFF_SHA,
        window=window.model_dump(mode="json"),financial_pins=FINANCIAL_PINS,financial_admission=False,status="FAILED")
    auth=None
    try:
        runtime,catalog_root,work,broker=(root/p for p in ("r","c","w","b"))
        for path in (catalog_root,work,broker):
            path.mkdir()
        manifest=dict(gold=False,split="development/regression",native_scope="as_reported_admission",
            records=[{"sha256":source.sha256}])
        atomic_write(catalog_root/"manifest.json",json.dumps(manifest).encode())
        catalog=SyntheticCatalog(catalog_root)
        started=time.perf_counter()
        staged=ac.stage(runtime,native_only=True,deadline=started+180)
        actual={row["relative"]:row["sha256"] for row in staged["files"]}
        if any(actual.get(name)!=sha for name,sha in RUNTIME_PINS.items()):
            raise ContractError("FPT_NATIVE_RUNTIME_PIN")
        record.update(runtime_pins=RUNTIME_PINS,runtime_inventory_sha256=fingerprint(actual),
                      staging_ms=(time.perf_counter()-started)*1000)
        with worker_profile(root,runtime,catalog_root,work,run,"native",record) as active:
            ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="req-"+uuid.uuid4().hex,
                semantic_policy=AS_REPORTED,authorizer_ref=AUTHORITY,source_tier="public",
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+45000))
            auth=NativeStageAuthority(ctx,source,window)
            blobs=BlobStore(broker,auth,catalog)
            stored,_=blobs.put(data,ctx)
            if stored!=source:
                raise ContractError("FPT_SOURCE_PIN")
            job_store=JobStore(broker,auth)
            worker=ac.Workers(work,runtime,active,catalog,broker,None,record)
            service=NativeService(blobs,job_store,worker)
            request=NativeWindowRequest(source=source,execution=ctx,budget=BUDGET,limits=NativeLimits(),window=window,
                attempt=AttemptRef(task_id="native-"+run.name[-12:],attempt_id="attempt-"+run.name[-12:],epoch=1,
                    lease_id="lease-"+run.name[-12:],owner_id=ctx.principal_id.root,source_revision=source.revision_id))
            job,result,_=service.process(request,"real-fpt-"+run.name[-12:])
            record.update(job_state=job.state,error=job.error_code)
            if result is None:
                return 1
            committed,rasters=service.read_rasters(ctx,job)
            if committed!=result:
                raise ContractError("FPT_NATIVE_CHECKPOINT_CHANGED")
            record.update(status="COMMITTED",source_page_count=result.source_page_count,native_checkpoint_sha256=job.result_sha256,
                pages=[dict(physical_page=p.geometry.page.physical_number,route=p.route.route,raster_sha256=digest(raw))
                       for p,raw in zip(result.pages,rasters,strict=True)],
                ocr_handoff_pages=[h.region.page.physical_number for h in result.ocr_requirements])
    finally:
        if auth is not None:
            auth.active=False
        record["authority_revoked"]=auth is not None
        try:
            ac.purge_owned(root,temp)
            record["attempt_removed"]=not root.exists()
        finally:
            save(run,"FPT_NATIVE_WINDOW_EXECUTION.json",record)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
