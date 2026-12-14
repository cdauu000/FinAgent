"""Run one exact Owner-authorized As-Reported B02 publication and verified delivery."""
import argparse
from contextlib import ExitStack
from datetime import date
from difflib import unified_diff
import json
import os
from pathlib import Path
import time
import uuid

from check_b01_checkpoint import replay_cells
from check_vas_flow import flow_page, pinned
from evidence_runs import new_run, save
import p0_appcontainer as ac
from profile_b01_cells import load_run
from profile_public_ocr import BUDGET, ROOT, load_source, worker_profile
from run_fpt_admission import AdmissionAuthority, ENGINES, installations, isolated_installation, millis
from run_fpt_native_window import RUNTIME_PINS
from verified_runtime import RuntimeLease
from finagent.agent_core import LocalAgent
from finagent.agent_tools import intent
from finagent.b01_evidence import FLOW_ROWS
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import AsReportedBasis, PublicDevAvailability
from finagent.contracts.base import ContractError
from finagent.contracts.context import ContextBinding, FlowPeriod
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext
from finagent.contracts.geometry import Box, RegionRef
from finagent.contracts.identity import SourceRef
from finagent.contracts.native import LocaleProfile, NativeLimits, NativeWindow, NativeWindowRequest
from finagent.contracts.ocr import OcrItem, lineage_relation
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_inputs import checkpoint_row_literals
from finagent.financial_kernel import DEFINITIONS_SHA256
from finagent.financial_store import FinancialStore
from finagent.flow_policy import FLOW_NUMERIC_PROFILE, RULES, policy_manifest
from finagent.local_store import BlobStore, JobStore, SyntheticCatalog, atomic_write, digest, read_bounded, safe_path, source_for
from finagent.native_service import NativeService
from finagent.native_pdf import crop_raster
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_permit import permit_scope
from finagent.ocr_resources import LocalOcrResources
from finagent.public_development import AS_REPORTED, FinancialApproval, ReportedFlowApproval, ReportedFlowCell
from finagent.registry import bundle_digest
from finagent.statements import fingerprint
from finagent.table_structure import assertion


MANIFEST = "d2c664d96382a7db290f1eeb60647305f8cd652e89fba11102729411e6c74b5f"
CHECKPOINT = "3f88a008b3af554cfa2006f2f2c895331c7c24f07fdfc641690b225380e483ba"
POLICY = policy_manifest(FLOW_NUMERIC_PROFILE)["policy_sha256"]
AUTHORITY = "owner-vas-b02-d2c664d96382"
F6 = "src/finagent/financial_validation.py"
CURRENT_MANIFEST = "0277446f70801329bd062694aa43ee0e221635cd54f7eac1f8590977610b4001"
CURRENT_AUTHORITY = "owner-vas-b02-2025-0277446f7080"


def verify_current_inputs(path,evidence):
    manifest=pinned(path,CURRENT_MANIFEST)
    current={name:digest((ROOT/name).read_bytes()) for name in manifest["code_sha256"]}
    if current!=manifest["code_sha256"]:
        raise ContractError("VAS_B02_POLICY_CODE_DELTA")
    evidence["approved_code_pins"]=current
    return current_inputs(manifest,evidence)


def current_inputs(manifest,evidence,*,committed_symbol=None):
    period=FlowPeriod.model_validate_json(json.dumps(manifest["period"]))
    source=SourceRef.model_validate(manifest["source"])
    if (fingerprint(manifest["policy"])!=fingerprint(policy_manifest(FLOW_NUMERIC_PROFILE))
            or manifest["statement"]!="B02" or manifest["column"]["column_role"]!="current"
            or period.start!=date(2025,1,1) or period.end!=date(2025,12,31)
            or (manifest["scope"],manifest["basis"],manifest["currency"],manifest["unit_multiplier"],
                manifest["reporting_variant"])!=("consolidated","VAS","VND","1","as-reported")
            or manifest["financial_admission"] is not False or manifest["no_residual"] is not True):
        raise ContractError("VAS_B02_OWNER_MANIFEST")
    data=load_source(manifest["source_path"],source.sha256,8_000_000)
    if source_for(data,source.tenant_id)!=source or Path(manifest["source_path"]).parts[0]!="VNM":
        raise ContractError("VAS_B02_SOURCE_PIN")
    old=pinned(*manifest["evidence"]["prior_candidate"])
    primary=load_run(*old["inputs"]["primary"])
    layout=load_run(*manifest["evidence"]["layout"])
    evidence_pins={}
    for role in ("paddle","tesseract","gross_row","audit_opinion"):
        key,pin=manifest["evidence"][role]
        record=load_run(key,pin)
        if record["source"]!=manifest["source"] or not record["source_grants_revoked"] or not record["attempt_removed"]:
            raise ContractError("VAS_B02_CHECKPOINT_SCOPE")
        evidence_pins[role]=pin
    _,_,_,_,header,columns,rows=flow_page(layout,source)
    current_column,=tuple(c for c in columns if c["column_role"]=="current")
    if (current_column!=manifest["column"] or header["current_endpoint"]!=period.end.isoformat()
            or primary["source"]!=manifest["source"] or primary["page"]!=10 or primary["render_dpi"]!=180):
        raise ContractError("VAS_B02_CHECKPOINT_SCOPE")
    mapped={row["concept"]:row for row in rows}
    cells,crops,row_items={}, {}, []
    for identifier,entry in manifest["operands"].items():
        concept=entry["concept"]
        row=mapped[concept]
        context=ContextBinding.model_validate_json(json.dumps(entry["binding"]))
        left,right=entry["readings"]
        region=RegionRef.model_validate(left["region"])
        anchor=row["columns"][0][1]
        if (context.source!=source or context.period!=period or context.column_id!=current_column["column_id"]
                or context.concept!=concept or context.precision.kind!="unknown" or context.ambiguities!=("precision",)
                or entry["code"]!=row["printed_code"] or entry["label"]!=row["source_label"]
                or region.page.physical_number!=10 or region.page!=anchor.page or region.space!=anchor.space
                or not region.bbox.contains(anchor.bbox)):
            raise ContractError("VAS_B02_CHECKPOINT_IDENTITY")
        box=region.bbox
        proposed=Box(x0=box.x0+.01,y0=box.y0+.01,x1=box.x1-.01,y1=box.y1-.01)
        if committed_symbol is not None and identifier==committed_symbol.item_id.root:
            if (concept!="Gross" or committed_symbol.region.page!=anchor.page or committed_symbol.region.space!=anchor.space
                    or not committed_symbol.region.bbox.contains(anchor.bbox)):
                raise ContractError("VAS_B02_SYMBOL_CROP_SCOPE")
            region=committed_symbol.region
            box=region.bbox
            proposed=Box(x0=box.x0+.01,y0=box.y0+.01,x1=box.x1-.01,y1=box.y1-.01)
            left={"input":committed_symbol.input_raster.sha256}
        elif entry["same_crop"]:
            if left["input"]!=right["input"] or left["region"]!=right["region"]:
                raise ContractError("VAS_B02_CROP_PIN")
        else:
            if concept!="Gross":
                raise ContractError("VAS_B02_CHECKPOINT_IDENTITY")
            segment=RegionRef.model_validate(entry["context_segment"])
            if segment.page!=region.page or segment.space!=region.space or not proposed.contains(segment.bbox):
                raise ContractError("VAS_B02_CROP_INSET")
            # Keep the observed token with x padding determined by its glyph height.
            # Keep y margins from the reviewed crop and do not alter its pixels.
            margin=segment.bbox.height*.45
            proposed=Box(x0=max(proposed.x0,min(anchor.bbox.x0,segment.bbox.x0-margin)),y0=proposed.y0,
                         x1=min(proposed.x1,max(anchor.bbox.x1,segment.bbox.x1+margin)),y1=proposed.y1)
            row_items.append(identifier)
        if not proposed.contains(anchor.bbox):
            raise ContractError("VAS_B02_CROP_INSET")
        crops[identifier]=proposed
        convention=entry["sign_convention"]
        cells[identifier]=ReportedFlowCell(item_id=identifier,printed_code=entry["code"],printed_label=entry["label"],
            region=region.model_copy(update={"bbox":proposed}),context=context,literal_sha256=entry["literal_sha256"],
            input_sha256=left["input"],reporting=AsReportedBasis(version="as-reported-b02-1.0",
                pre_presentation_precision=context.precision),
            convention=assertion("row_role","row",RegionRef.model_validate(convention["region"]),
                f"{concept}:ordinary-print:positive") if convention else None)
    if (len(cells)!=5 or len(row_items)!=(0 if committed_symbol else 1)
            or {c.context.concept for c in cells.values()}!={"Sales","Returns","Revenue","Cost","Gross"}):
        raise ContractError("VAS_B02_CHECKPOINT_OPERANDS")
    window=NativeWindow(start=9,count=1)
    evidence.update(owner_manifest_sha256=CURRENT_MANIFEST,policy_sha256=POLICY,
        ocr_profile_pins=evidence_pins,source=manifest["source"],window=window.model_dump(mode="json"))
    return data,source,"VNM",window,period,tuple(cells.values()),crops,180,primary["native"]["raster"]["sha256"],tuple(row_items)


def bind_current_crops(raw,raster,cells,crops,row_items,evidence):
    from io import BytesIO
    from PIL import Image

    if digest(raw)!=raster.sha256:
        raise ContractError("VAS_B02_NATIVE_RASTER_PIN")
    bound=[]
    with Image.open(BytesIO(raw)) as image:
        if image.size!=(raster.width,raster.height):
            raise ContractError("VAS_B02_NATIVE_RASTER_PIN")
        for cell in cells:
            crop,_=crop_raster(image,raster,crops[cell.item_id])
            with crop,BytesIO() as encoded:
                crop.save(encoded,format="PNG")
                pin=digest(encoded.getvalue())
            if cell.item_id not in row_items and pin!=cell.input_sha256:
                raise ContractError("VAS_B02_CROP_PIN")
            bound.append(cell.model_copy(update={"input_sha256":pin}))
    evidence["fresh_crop_pins"]={c.item_id:c.input_sha256 for c in bound}
    return tuple(bound)


def verify_inputs(path, historical_f6, evidence):
    manifest=pinned(path,MANIFEST)
    profile=FLOW_NUMERIC_PROFILE
    if (fingerprint(manifest["policy"])!=fingerprint(policy_manifest(profile))
            or manifest["policy"]["policy_sha256"]!=POLICY or manifest["candidate_checkpoint_sha256"]!=CHECKPOINT
            or manifest["requested_statement"]!="B02" or manifest["broader_B03_activation"] is not False):
        raise ContractError("VAS_B02_OWNER_MANIFEST")
    current={name:digest((ROOT/name).read_bytes()) for name in manifest["source_code_pins"]}
    if {name for name,sha in current.items() if sha!=manifest["source_code_pins"][name]}!={F6}:
        raise ContractError("VAS_B02_POLICY_CODE_DELTA")
    old=read_bounded(safe_path(ROOT,historical_f6,must_exist=True),64_000,expected_root=ROOT)
    if digest(old)!=manifest["source_code_pins"][F6]:
        raise ContractError("VAS_B02_F6_BASELINE_PIN")
    new=(ROOT/F6).read_bytes()
    before,after=map(lambda raw:raw.decode().splitlines(keepends=True),(old,new))
    old_common="".join(before).split("\ndef evaluate(",1)[1]
    new_common="".join(after).split("\ndef evaluate(",1)[1]
    if old_common!=new_common:
        raise ContractError("VAS_B02_UNSCOPED_F6_DELTA")
    evidence.update(owner_manifest_sha256=MANIFEST,policy_sha256=POLICY,checkpoint_sha256=CHECKPOINT,
        approved_code_pins=manifest["source_code_pins"],executed_code_pins=current,
        common_f6_unchanged=True)
    diff="".join(unified_diff(before,after,fromfile="approved/"+F6,tofile="execution/"+F6))
    checkpoint=pinned(str(Path(path).with_name("VAS_FLOW_CANDIDATE_CHECKPOINT.json")),CHECKPOINT)
    source=SourceRef.model_validate(manifest["source"])
    if (checkpoint["source"]!=manifest["source"] or source.tenant_id.root!="public-dev-vn"
            or checkpoint["financial_admission"] is not False or checkpoint["executable_preflight"]!={"operands":5,"admitted":False}
            or checkpoint["variant_evidence"]["status"]!="CORRESPONDING_FIGURES_MATCH_ORIGINAL"
            or checkpoint["variant_evidence"]["proposal"]!="as-reported"):
        raise ContractError("VAS_B02_CHECKPOINT_SCOPE")
    primary,secondary=(load_run(*checkpoint["inputs"][name]) for name in ("primary","secondary"))
    if (primary["engine"],secondary["engine"])!=ENGINES:
        raise ContractError("VAS_B02_ENGINE_SCOPE")
    for record in (primary,secondary):
        if (record["source"]!=manifest["source"] or not record["source_grants_revoked"] or not record["attempt_removed"]
                or not record["ocr"]["inference"]):
            raise ContractError("VAS_B02_CHECKPOINT_SCOPE")
    data=load_source(primary["source_path"],source.sha256,8_000_000)
    if source_for(data,source.tenant_id)!=source:
        raise ContractError("VAS_B02_SOURCE_PIN")
    left,bundle=replay_cells(primary,Path(primary["local_checkpoint_packet"]),source)
    right,other=replay_cells(secondary,Path(secondary["local_checkpoint_packet"]),source)
    by_left,by_right=({o.item_id.root:o for o in side} for side in (left,right))
    crop_plan=pinned(*checkpoint["inputs"]["crop_plan"])
    cells,crops=[],{}
    scopes=checkpoint["printed_sign_conventions"]
    for row in checkpoint["bindings"]:
        identifier=row["item_id"]
        if identifier not in manifest["operands"]:
            continue
        a,b=by_left[identifier],by_right[identifier]
        checked=ContextBinding.model_validate_json(json.dumps(row["binding"]))
        crop=RegionRef.model_validate(row["crop"])
        original=RegionRef.model_validate(crop_plan["items"][identifier]["original"])
        proofs=[e.asserted_value for e in checked.evidence if e.field=="concept" and e.level=="row"]
        if not isinstance(checked.period,FlowPeriod) or checked.period.fiscal_year!=manifest["requested_year"]:
            raise ContractError("VAS_B02_CHECKPOINT_PERIOD")
        if (row["year"]!=manifest["requested_year"] or checked.source!=source or a.region!=crop or b.region!=crop
                or a.input_sha256!=row["input_sha256"] or b.input_sha256!=row["input_sha256"]
                or a.status!="READ" or b.status!="READ"
                or any(digest(o.raw_text.strip().encode())!=row["printed_literal_sha256"] for o in (a,b))
                or row["readings"]!=[dict(id=o.reading_id.root,raw_sha256=digest(o.raw_text.encode())) for o in (a,b)]
                or lineage_relation(a.ancestry,b.ancestry,(*bundle.artifacts,*other.artifacts))!="DISTINCT_LINEAGE_METADATA"
                or original.page!=crop.page or original.space!=crop.space or not crop.bbox.contains(original.bbox)
                or len(proofs)!=1 or crop_plan["items"][identifier]["column"]["column_role"]!="prior"):
            raise ContractError("VAS_B02_CHECKPOINT_IDENTITY")
        # The inspected crop edges were rounded outward. Move its request edges inside those same pixels.
        box=crop.bbox
        inset=.01
        request_box=Box(x0=box.x0+inset,y0=box.y0+inset,x1=box.x1-inset,y1=box.y1-inset)
        if not request_box.contains(original.bbox) or not a.detected_regions or any(
                not request_box.contains(region.bbox) for region in a.detected_regions):
            raise ContractError("VAS_B02_CROP_INSET")
        crops[identifier]=request_box
        concept=checked.concept
        convention=assertion("row_role","row",RegionRef.model_validate(scopes[concept]["region"]),
            f"{concept}:ordinary-print:positive") if concept in scopes else None
        cells.append(ReportedFlowCell(item_id=identifier,printed_code=crop_plan["items"][identifier]["printed_code"],
            printed_label=proofs[0],region=crop.model_copy(update={"bbox":request_box}),context=checked,
            literal_sha256=row["printed_literal_sha256"],
            input_sha256=row["input_sha256"],convention=convention,reporting=AsReportedBasis(
                version="as-reported-b02-1.0",pre_presentation_precision=checked.precision)))
    if ({c.item_id for c in cells}!=set(manifest["operands"]) or len(cells)!=5
            or len({(c.region.page,c.context.period,c.context.column_id) for c in cells})!=1):
        raise ContractError("VAS_B02_CHECKPOINT_OPERANDS")
    period=cells[0].context.period
    year=manifest["requested_year"]
    if (period.start,period.end)!=(date(year,1,1),date(year,12,31)):
        raise ContractError("VAS_B02_CHECKPOINT_PERIOD")
    window=NativeWindow(start=cells[0].region.page.physical_index,count=1)
    evidence.update(source=source.model_dump(mode="json"),window=window.model_dump(mode="json"),
        ocr_profile_pins={name:checkpoint["inputs"][name][1] for name in ("primary","secondary")})
    entity=Path(primary["source_path"]).parts[0]
    return data,source,entity,window,period,tuple(cells),crops,primary["render_dpi"],primary["native"]["raster"]["sha256"],diff


def acquire(ctx,authority,parent,result,native,worker,registry,bound,broker,catalog,cells,crops,report,*,row_items=(),
            symbol_item=None,verify_literals=False):
    resources=LocalOcrResources(broker/"leases",BUDGET.model_copy(update={"ram_bytes":512000000}),
                                coordinator_ram_reserve=128000000)
    coordinator=OcrCoordinator(native,registry,resources,worker)
    items=tuple(OcrItem(item_id=c.item_id,region=c.region,printed_code=c.printed_code,role="amount",
                        locale=LocaleProfile(locale="vi-VN")) for c in cells)
    requirements=[r for r in result.ocr_requirements if r.region.page==items[0].region.page]
    if len(requirements)!=1:
        raise ContractError("VAS_B02_NATIVE_HANDOFF")
    requirement,=requirements
    jobs=[]
    approved={cell.item_id:cell.literal_sha256 for cell in cells}
    pair=[]
    # In bounded activation runs, finish the cheaper verifier first. Paddle can
    # use its existing cap with only the financial readback reserve outstanding.
    ordered=tuple(reversed(ENGINES)) if verify_literals or symbol_item is not None else ENGINES
    for index,engine in enumerate(ordered):
        cap,reserve,languages=(33000,21000,("eng",)) if engine==ENGINES[0] else (15000,6000,("vie","eng"))
        if ordered!=ENGINES:
            reserve=21000 if index==0 else 6000
        end=min(ctx.deadline.monotonic_ms-reserve,millis()+cap)
        if end<=millis():
            raise ContractError("VAS_B02_DEADLINE")
        child=ctx.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",monotonic_ms=end)})
        installation,pin=bound[engine]
        dispatch,blobs=coordinator.prepare(parent.job_id,requirement,child,engine,items=items,
            installation_id=installation.installation_id,languages=languages,crop_boxes=crops,
            row_items=row_items if engine==ENGINES[1] else (),symbol_item=symbol_item if engine==ENGINES[1] else None)
        if {i.item_id.root:i.input_raster.sha256 for i in dispatch.task.items}!={c.item_id:c.input_sha256 for c in cells}:
            raise ContractError("VAS_B02_CROP_PIN")
        sha=digest(dispatch.model_dump_json().encode())
        payload=permit_scope(dispatch,session=worker.permit_session,host_pid=os.getpid(),installation_sha256=pin,
            catalog_sha256=catalog.manifest_sha256,runtime_sha256=RUNTIME_PINS["python.exe"])
        now,utc=millis(),time.time_ns()//1_000_000
        payload.update(owner_approval_ref=ctx.authorizer_ref,issued_monotonic_ms=now,issued_utc_ms=utc,
            expires_monotonic_ms=ctx.deadline.monotonic_ms,expires_utc_ms=utc+ctx.deadline.monotonic_ms-now)
        permit=json.dumps(payload,sort_keys=True).encode()
        worker.permits[sha]=permit
        authority.extra.update({("ocr-permit-"+digest(permit),"ocr-inference"),
                                ("ocr-dispatch-"+sha,"ocr-dispatch"),("ocr-dispatch-"+sha,"ocr-commit")})
        started=time.perf_counter()
        job,response,metrics=coordinator.execute(dispatch,blobs)
        record=dict(engine=engine,dispatch_sha256=sha,checkpoint=job.result_sha256,wall_ms=(time.perf_counter()-started)*1000,
                    status=response.status,inference=response.inference_executed,metrics=metrics,profile=response.profile)
        report["ocr"].append(record)
        if response.status!="OK" or not response.inference_executed or metrics["active_processes"]!=0:
            raise ContractError(response.error_code or "VAS_B02_INFERENCE")
        record["readings"]=[dict(item=o.item_id.root,raw_sha256=digest(o.raw_text.strip().encode()) if o.raw_text else None,
            ancestry=o.ancestry.model_dump(mode="json"),status=o.status,error=o.error.code if o.error else None)
            for o in response.result.observations]
        if any(o.status!="READ" for o in response.result.observations):
            raise ContractError(next((o.error.code for o in response.result.observations if o.error),"VAS_B02_OCR_UNREADABLE"))
        authority.extra.add(("ocr-dispatch-"+sha,"ocr-consume"))
        if dispatch.symbol_item is None:
            committed,readback,layout=coordinator.read_checkpoint(ctx,job.job_id,fresh=True,with_layout=True)
        else:
            committed,readback,layout,symbols=coordinator.read_checkpoint(ctx,job.job_id,fresh=True,with_symbols=True)
            record["symbol_sidecar_sha256"]=fingerprint(symbols)
        if verify_literals or ctx.authorizer_ref==CURRENT_AUTHORITY or symbol_item is not None:
            extracted=checkpoint_row_literals(committed,readback,layout)
            observations={}
            reading_states={state["item"]:state for state in record["readings"]}
            for o in readback.result.observations:
                literal=extracted.get(o.reading_id.root,o.raw_text)
                item=o.item_id.root
                state=reading_states[item]
                state["selected_sha256"]=digest(literal.strip().encode()) if literal else None
                # The current Tesseract glyph sidecar is independently replayed in F.6.
                if not (engine=="tesseract-vie-eng" and item==symbol_item):
                    state["matches_approved_literal"]=state["selected_sha256"]==approved[item]
                observations[item]=o
            pair.append(observations)
        jobs.append(job.job_id)
    if pair:
        left,right=pair
        if any(left[key].input_sha256!=right[key].input_sha256
               or lineage_relation(left[key].ancestry,right[key].ancestry,registry.artifacts)!="DISTINCT_LINEAGE_METADATA"
               for key in approved):
            raise ContractError("VAS_B02_INDEPENDENT_PAIR")
        if not all(row.get("matches_approved_literal",True) for entry in report["ocr"] for row in entry["readings"]):
            raise ContractError("VAS_B02_FRESH_LITERAL_DELTA")
    return coordinator,tuple(jobs)


def denied(fn,*codes):
    try:
        fn()
    except ContractError as error:
        if error.code in codes:
            return error.code
        raise
    raise ContractError("VAS_B02_NEGATIVE_CONTROL")


def deliver(store,ctx,approval,parent,questions,report):
    index=EvidenceIndex(store)
    today=date.today()
    def stop_commit():
        raise ContractError("VAS_B02_COMMIT_CONTROL")

    request_key=ctx.authorizer_ref
    report["controls"]["atomic_rollback"]=denied(
        lambda:store.publish(ctx,parent.job_id,0,request_key+"-rollback",ocr_jobs=approval.jobs,commit_guard=stop_commit),
        "VAS_B02_COMMIT_CONTROL")
    with store.transaction() as db:
        if db.execute("SELECT 1 FROM revisions UNION SELECT 1 FROM outbox").fetchone() is not None:
            raise ContractError("VAS_B02_PUBLICATION_ATOMICITY")
    ref=store.publish(ctx,parent.job_id,0,request_key,ocr_jobs=approval.jobs)
    report.update(publication=ref.model_dump(mode="json"),financial_admission=True)
    if store.publish(ctx,parent.job_id,0,request_key,ocr_jobs=approval.jobs)!=ref:
        raise ContractError("VAS_B02_DUPLICATE_PUBLICATION")
    report["controls"]["duplicate"]=denied(
        lambda:store.publish(ctx,parent.job_id,0,request_key+"-different",ocr_jobs=approval.jobs),"STALE_FINANCIAL_REVISION")
    index.apply(ctx,ref)
    with store.transaction() as db:
        if (db.execute("SELECT count(*) FROM revisions").fetchone()[0]!=1
                or db.execute("SELECT count(*) FROM outbox").fetchone()[0]!=1
                or db.execute("SELECT count(*) FROM acknowledgments WHERE pin=?",(ref.sha256,)).fetchone()[0]!=1):
            raise ContractError("VAS_B02_PUBLICATION_ATOMICITY")
    body=store.read(ctx,ref)
    report.update(validation=store.inspect(ctx,ref)["rules"],atomic_publication=True,facts=len(body["facts"]))
    report["outbox"]=dict(snapshot_sha256=ref.sha256,events=1,acknowledgments=1)
    if body.get("flow_policy")!=approval.flow_policy_evidence():
        raise ContractError("VAS_B02_RECEIPT_POLICY_PIN")
    report["flow_policy"]=body["flow_policy"]
    if {row["context"]["precision"]["kind"] for row in body["facts"]}!={"unknown"}:
        raise ContractError("VAS_B02_PRECISION_CHANGED")
    selection=Selection(entity=approval.entity,scope="consolidated",periods=(approval.period,),cutoff=today)
    release=PublicDevAvailability(snapshot=ref,published=None,effective=approval.period.end,ingested=today,evidence="owner-dev-ingestion")
    agent=LocalAgent(store,index,[release])
    delivery=None
    for question in questions:
        tasks=tuple(intent(question))
        expected={target for _,target in tasks}
        delivery,trace=agent.execute(ctx,AgentRequest(question=question,selection=selection))
        if agent.verifier.deliver(ctx,delivery.receipt,selection)!=delivery:
            raise ContractError("VAS_B02_RECEIPT_MISMATCH")
        output=json.loads(delivery.artifact)
        report["receipts"].append(dict(receipt=delivery.receipt,sha256=digest(delivery.artifact),delivery=output,trace=trace,
                                      verified=True))
        if (output["policy"]!=approval.output_policy or output["status"]!="CAVEATS"
                or {o["target"] for o in output["outcomes"]}!=expected
                or any(o["verdict"]=="ABSTAIN" or "claim" not in o or "AS_REPORTED_PRECISION_UNKNOWN"
                       not in {w["id"] for w in o["warnings"]} for o in output["outcomes"])):
            raise ContractError("VAS_B02_REQUEST_INCOMPLETE")
    if delivery is None:
        raise ContractError("VAS_B02_REQUEST_INCOMPLETE")
    report["controls"]["wrong_revision"]=denied(lambda:store.read(ctx,ref.model_copy(update={"revision":2})),
                                                "SNAPSHOT_UNAVAILABLE")
    for target in ("NetProfit","Operating","Assets"):
        report["controls"][target]=denied(lambda:agent.execute(ctx,AgentRequest(question=f"fact {target}",selection=selection)),
                                         "VAS_B02_AGENT_SCOPE")
    shifted=approval.period.model_copy(update={"fiscal_year":approval.period.fiscal_year+1,
        "start":approval.period.start.replace(year=approval.period.start.year+1),
        "end":approval.period.end.replace(year=approval.period.end.year+1)})
    report["controls"]["wrong_period"]=denied(lambda:agent.execute(ctx,AgentRequest(question="fact Revenue",
        selection=selection.model_copy(update={"periods":(shifted,)}))),"VAS_B02_AGENT_SCOPE")
    return agent,index,ref,selection,delivery


def main(argv=None,*,activation=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("historical_f6",nargs="?")
    parser.add_argument("--current-2025",action="store_true",help="Use only the separately authorized FY2025 package")
    parser.add_argument("--question",action="append",required=True)
    args=parser.parse_args(argv)
    if not 1<=len(args.question)<=5:
        parser.error("supply up to five read-only questions")
    if args.current_2025==bool(args.historical_f6):
        parser.error("choose --current-2025 or the archived F.6 baseline for the older path")
    if activation is not None and not args.current_2025:
        raise ContractError("VAS_B02_SYMBOL_ACTIVATION_SCOPE")
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    report=dict(status="BLOCKED",financial_admission=False,verified_delivery=False,ocr=[],receipts=[],controls={},oracle_used=False)
    auth=None
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    try:
        symbol_item=None
        if activation is not None:
            activation.require()
            data,source,entity,window,period,cells,crops,dpi,raster_pin,row_items=activation.inputs(report)
            symbol_item=activation.item_id
        elif args.current_2025:
            data,source,entity,window,period,cells,crops,dpi,raster_pin,row_items=verify_current_inputs(args.manifest,report)
        else:
            data,source,entity,window,period,cells,crops,dpi,raster_pin,diff=verify_inputs(args.manifest,args.historical_f6,report)
            (run/"F6_INTEGRATION.diff").write_text(diff,encoding="utf-8")
            row_items=()
        authority_ref=activation.context.authorizer_ref if activation is not None else CURRENT_AUTHORITY if args.current_2025 else AUTHORITY
        worker_sources=("agent_core","agent_tools","agent_output","financial_store","financial_inputs","financial_kernel",
                        "manifest","public_development","contracts/analytics","native_pdf","ocr_worker_main","ocr_coordinator")
        report["integration_pins"]={name:digest((ROOT/name).read_bytes()) for name in (
            *(f"src/finagent/{mod}.py" for mod in worker_sources),"tools/run_fpt_admission.py","tools/run_fpt_native_window.py",
            "tools/run_vas_b02.py")}
        runtime,cat,native_work,ocr_work,broker=(root/p for p in ("r","c","n","o","b"))
        for directory in (cat,native_work,ocr_work,broker):
            directory.mkdir()
        atomic_write(cat/"manifest.json",json.dumps(dict(gold=False,split="development/regression",
            native_scope="as_reported_admission",ocr_scope="as_reported_admission",records=[{"sha256":source.sha256}])).encode())
        catalog=SyntheticCatalog(cat)
        model_root=broker/"installations"
        model_root.mkdir()
        registry,bound=installations(model_root,numeric_profile=FLOW_NUMERIC_PROFILE)
        if activation is not None:
            activation.require_installations(registry,bound)
        model_roots={engine:root/("assets-"+str(i)) for i,engine in enumerate(ENGINES)}
        for engine,(installation,pin) in bound.items():
            isolated_installation(model_root,model_roots[engine],installation,pin)
        with ExitStack() as stack:
            began=time.perf_counter()
            shared=getattr(activation,"shared_runtime",None)
            if shared is None:
                lease=stack.enter_context(RuntimeLease(root))
                stage=ac.stage(runtime,deadline=began+480,phase_ms={},lease=lease)
                runtime_pin=lease.seal((runtime,))
                lease.files.clear()
            else:
                runtime,stage,lease,runtime_pin=shared
                lease.require(runtime_pin)
            hashes={row["relative"]:row["sha256"] for row in stage["files"]}
            if any(hashes.get(name)!=sha for name,sha in RUNTIME_PINS.items()):
                raise ContractError("VAS_B02_RUNTIME_PIN")
            if activation is not None:
                activation.require_runtime(hashes)
            report.update(staging_ms=(time.perf_counter()-began)*1000,runtime_sha256=fingerprint(hashes),
                          runtime_pins=RUNTIME_PINS,sealed_runtime=runtime_pin)
            active=stack.enter_context(worker_profile(root,runtime,cat,native_work,run,"native",{}))
            profiles={}
            for engine in ENGINES:
                work=ocr_work/engine
                work.mkdir()
                profiles[engine]=stack.enter_context(worker_profile(root,runtime,cat,work,run,engine,{},models=model_roots[engine]))
                ac.acl(ocr_work,"/grant:r",f"*{profiles[engine][1]}:(X)")
            key=uuid.uuid4().hex
            ceiling=activation.context.deadline.monotonic_ms if activation is not None else millis()+60000
            ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="vas-"+key,
                semantic_policy=AS_REPORTED,authorizer_ref=authority_ref,source_tier="public",
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=min(ceiling,millis()+60000)))
            auth=activation.stage_authority(ctx,source,window) if activation is not None else AdmissionAuthority(ctx,source,window)
            lease.require(runtime_pin)
            blobs=BlobStore(broker,auth,catalog)
            if blobs.put(data,ctx)[0]!=source:
                raise ContractError("VAS_B02_SOURCE_PIN")
            jobs=JobStore(broker,auth)
            service=NativeService(blobs,jobs,ac.Workers(native_work,runtime,active,catalog,broker,None,report))
            request=NativeWindowRequest(source=source,execution=ctx,budget=BUDGET,limits=NativeLimits(render_dpi=dpi),window=window,
                attempt=AttemptRef(task_id="native-"+key,attempt_id="attempt-"+key,epoch=1,lease_id="lease-"+key,
                                   owner_id=ctx.principal_id.root,source_revision=source.revision_id))
            parent,result,_=service.process(request,"vas-native-"+key)
            report.update(native_checkpoint=parent.result_sha256,native_state=parent.state)
            if result is None or len(result.pages)!=1 or result.pages[0].raster.sha256!=raster_pin:
                raise ContractError(parent.error_code or "VAS_B02_NATIVE_RASTER_PIN")
            if args.current_2025:
                cells=bind_current_crops(service.read_raster(ctx,parent.job_id,window.start),result.pages[0].raster,
                                         cells,crops,row_items,report)
            worker=ac.Workers(ocr_work,runtime,active,catalog,broker,registry,report,job_profiles=profiles,
                              model_roots=model_roots,permits={})
            coordinator,positions=acquire(ctx,auth,parent,result,service,worker,registry,bound,broker,catalog,cells,crops,report,
                                          row_items=row_items,symbol_item=symbol_item)
            checkpoint=(fingerprint([parent.result_sha256,*[o["checkpoint"] for o in report["ocr"]]])
                        if args.current_2025 else CHECKPOINT)
            report["checkpoint_sha256"]=checkpoint
            financial=FinancialApproval(template=fingerprint(FLOW_ROWS["B02"]),rules=fingerprint(tuple(r for r in RULES if r[1]=="B02")),
                numeric_profile=fingerprint(FLOW_NUMERIC_PROFILE.model_dump(mode="json")),definitions=DEFINITIONS_SHA256)
            approval=ReportedFlowApproval(source=source,principal=ctx.principal_id,authorizer_ref=authority_ref,
                entity=entity,period=period,root=broker,parent_id=parent.job_id,jobs=positions,
                registry_sha256=bundle_digest(registry),cells=cells,financial=financial,expires_ms=ctx.deadline.monotonic_ms,
                manifest_sha256=activation.sha256 if activation is not None else CURRENT_MANIFEST if args.current_2025 else MANIFEST,
                checkpoint_sha256=checkpoint,policy_sha256=POLICY,symbol_item=symbol_item)
            grant="as-reported-"+fingerprint(approval.model_dump(mode="json"))
            auth.extra.update((grant,op) for op in ("publish","read","review","consume","execute","verify","deliver"))
            store=FinancialStore(broker,service,FLOW_NUMERIC_PROFILE,coordinator=coordinator,
                installations={i.installation_id:sha for i,sha in bound.values()},as_reported=approval,execution=ctx)
            agent,index,ref,selection,receipt=deliver(store,ctx,approval,parent,args.question,report)
            seal_publication=getattr(activation,"seal_publication",None)
            if seal_publication is not None:
                seal_publication(store,ctx,ref,report)
            past=ctx.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",monotonic_ms=1)})
            report["controls"]["expired"]=denied(lambda:agent.verifier.deliver(past,receipt.receipt,selection),"AS_REPORTED_AUTH_SCOPE")
            auth.active=False
            report["controls"]["revoked_receipt"]=denied(lambda:agent.verifier.deliver(ctx,receipt.receipt,selection),"AUTHORIZATION_DENIED")
            report["controls"]["revoked_retrieval"]=denied(lambda:index.search(ctx,[ref]),"AUTHORIZATION_DENIED")
            lease.require(runtime_pin)
            report.update(status="DELIVERED",verified_delivery=True)
    except ContractError as error:
        report["error"]=error.code
        print(error.code,flush=True)
    except Exception as error:
        report["error"]=type(error).__name__
        raise
    finally:
        if auth is not None:
            auth.active=False
        report["authority_revoked"]=auth is not None
        try:
            ac.purge_owned(root,temp)
            report["attempt_removed"]=not root.exists()
        finally:
            save(run,"VAS_B02_EXECUTION.json",report)
    return 0 if report["status"]=="DELIVERED" else 1


if __name__=="__main__":
    raise SystemExit(main())
