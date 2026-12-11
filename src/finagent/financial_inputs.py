"""Read-only bridge from committed synthetic native/OCR jobs to M3."""
import io
import json

from .b01_evidence import B003_ROWS, FLOW_ROWS
from .contracts.base import ContractError
from .contracts.context import ContextBinding
from .contracts.native import LocaleProfile
from .contracts.ocr import OcrInstallation, lineage_relation, validate_batch_result
from .local_store import digest, read_bounded, safe_path
from .native_numbers import normalize
from .native_pdf import crop_raster
from .ocr_coordinator import collect_supports, normalize_observations
from .registry import bundle_digest
from .statements import fingerprint, map_pages
from .financial_validation import ocr_eligibility_issue, verify_reported_symbol_evidence
from .p0_grade_b import REGISTRY, SOURCE, matches_installation
from .public_development import ReportedFlowApproval
from .symbol_evidence import rebuild_symbol_proof


P0_HYBRID_SOURCE = SOURCE


def resolve_hybrid_slots(result, profile, *, checkpoint_b01=False):
    slots = {}
    map_pages(result, profile, hybrid_slots=slots,checkpoint_b01=checkpoint_b01)
    if len(slots)!=2 or any(len(group)!=1 for group in slots.values()):
        return {}
    pairs = [group[0][0] for group in slots.values()]
    if (len({page for page,_ in slots})!=1 or len({b.row_id for b in pairs})!=1
            or {b.column_id for b in pairs}!={"Current","Comparative"}):
        return {}
    return {key:group[0] for key,group in slots.items()}


def bound_hybrid_item(item, slots):
    raster=item.input_raster
    # Native crop_raster marks even outward pixel rounding as a clipping event.
    # checkpoint_inputs has independently recomputed these exact variant bytes.
    # Only lossless containment with that specific reason can support this slot.
    if (item.role!="amount" or item.locale is None or item.locale.locale!="vi-VN"
            or raster.clipped and raster.clip_reason!="REQUESTED_REGION_PIXEL_OUTWARD_ROUNDING"
            or not raster.source_coverage.contains(item.region.bbox)):
        return None
    return slots.get((item.region.page,item.region.bbox))


def verify_variant(raw, requirement, item, *, crop_box=None):
    from PIL import Image, ImageOps
    crop_box=crop_box or item.region.bbox
    if (item.region.page != requirement.region.page or item.region.space != requirement.region.space
            or not requirement.region.bbox.contains(crop_box) or not crop_box.contains(item.region.bbox)):
        raise ContractError("FINANCIAL_CROP_SCOPE")
    expected = requirement.raster
    if digest(raw) != expected.sha256 or expected.clipped:
        raise ContractError("FINANCIAL_PARENT_RASTER")
    if item.input_variant != "raw" or crop_box != expected.source_coverage:
        with Image.open(io.BytesIO(raw)) as image:
            if image.size != (expected.width,expected.height):
                raise ContractError("FINANCIAL_RASTER_DIMENSIONS")
            crop, expected = crop_raster(image, expected, crop_box)
            with crop, io.BytesIO() as encoded:
                if item.input_variant == "clean":
                    with ImageOps.grayscale(crop).convert("RGB") as cleaned:
                        cleaned.save(encoded,format="PNG")
                else:
                    crop.save(encoded,format="PNG")
                raw=encoded.getvalue()
                expected = expected.model_copy(update={"sha256":digest(raw)})
    if expected != item.input_raster:
        raise ContractError("FINANCIAL_CROP_IDENTITY")
    return raw


def verify_checkpoint_symbol_pair(records,cell,registry,profile,ctx,authorizer):
    if set(records)!={"tesseract-vie-eng","paddle-mobile"}:
        raise ContractError("AS_REPORTED_SYMBOL_PAIR_MISSING")
    left,right=(records[engine] for engine in ("tesseract-vie-eng","paddle-mobile"))
    left_pins,right_pins=({key:digest(raw) for key,raw in packet.items()} for packet in (left,right))
    scope=dict(cell=cell.region,crop_sha256=cell.input_sha256,item_id=cell.item_id,
               registry=registry,profile=profile,committed=True)
    proof=rebuild_symbol_proof(left,left_pins,**scope)
    return verify_reported_symbol_evidence(proof,left,left_pins,independent=right,independent_pins=right_pins,
        independent_registry=registry,execution=ctx,authorizer=authorizer,**scope)


def checkpoint_row_literals(dispatch,response,layout):
    from .contracts.geometry import RegionRef
    from .evidence_cells import isolate_cell_words

    if not dispatch.row_items:
        return {}
    if (not isinstance(layout,dict) or set(layout)!={"dispatch_sha256","spans","readings"}
            or layout["dispatch_sha256"]!=response.dispatch_sha256 or not isinstance(layout["spans"],dict)
            or not isinstance(layout["readings"],dict)):
        raise ContractError("OCR_LAYOUT_SCOPE")
    items={item.item_id.root:item for item in dispatch.task.items if item.item_id.root in dispatch.row_items}
    active={o.item_id.root for o in response.result.observations if o.status=="READ" and o.item_id.root in items}
    if set(layout["spans"])!=active or set(layout["readings"])!=active:
        raise ContractError("OCR_LAYOUT_SCOPE")
    literals={}
    for reading in response.result.observations:
        key=reading.item_id.root
        if key not in active:
            continue
        spans=layout["spans"][key]
        if (not isinstance(spans,list) or len(spans)>768
                or layout["readings"][key]!={"reading_id":reading.reading_id.root,"input_sha256":reading.input_sha256}
                or reading.input_sha256!=items[key].input_raster.sha256):
            raise ContractError("OCR_LAYOUT_SCOPE")
        item=items[key]
        words=[]
        for span in spans:
            if (not isinstance(span,dict) or set(span)!={"text","region"} or type(span["text"]) is not str
                    or not 1<=len(span["text"])<=128):
                raise ContractError("OCR_LAYOUT_SCOPE")
            region=RegionRef.model_validate_json(json.dumps(span["region"]))
            if not item.input_raster.source_coverage.contains(region.bbox):
                raise ContractError("OCR_LAYOUT_SCOPE")
            words.append((span["text"],region))
        isolated=isolate_cell_words(words,item.region)
        literal=isolated[0][0] if len(isolated)==1 else None
        if literal is not None and literal not in (reading.raw_text or "").split():
            raise ContractError("OCR_LAYOUT_LITERAL_NOT_IN_READING")
        literals[reading.reading_id.root]=literal
    return literals


def checkpoint_inputs(native, coordinator, installations, ctx, parent, result, rasters, job_ids, profile, *,
                      p0_hybrid=False, authority_issue="OCR_GRADE_AUTHORITY_MISSING", fresh=False,
                      checkpoint_b01=False, reported=None):
    from .contracts.native import NativeWindowResult
    from .contracts.ocr import OcrAdmissionDispatch

    real_reported=reported is not None and result.source.tenant_id.root!="synthetic"
    if real_reported and not isinstance(result,NativeWindowResult):
        raise ContractError("AS_REPORTED_ADMISSION_CHECKPOINT_REQUIRED")
    if len(job_ids)>(4 if real_reported else 2) or len(set(job_ids))!=len(job_ids):
        raise ContractError("FINANCIAL_CHILD_SET")
    if job_ids and coordinator is None:
        raise ContractError("FINANCIAL_CHECKPOINT_READER_REQUIRED")
    controlled = p0_hybrid and result.source.sha256==P0_HYBRID_SOURCE
    slots = resolve_hybrid_slots(result,profile,checkpoint_b01=checkpoint_b01) if job_ids and (controlled or checkpoint_b01) else {}
    records = []
    pairs,bindings,row_literals=[],{},{}
    seen={}
    expected_cells={cell.item_id:cell for cell in reported.cells} if reported else {}
    flow=isinstance(reported,ReportedFlowApproval)
    symbol_item=reported.symbol_item if flow else None
    symbol_records={}
    pages={p.geometry.page.physical_index:(p,raw) for p,raw in zip(result.pages,rasters,strict=True)}
    for job_id in sorted(job_ids):
        child = native.jobs.get(ctx,job_id)
        layout=symbols=None
        if symbol_item is not None:
            dispatch,response,layout,symbols=coordinator.read_checkpoint(ctx,job_id,fresh=True,with_symbols=True)
        elif real_reported:
            dispatch,response,layout=coordinator.read_checkpoint(ctx,job_id,fresh=True,with_layout=True)
        else:
            dispatch,response = (coordinator.read_checkpoint(ctx,job_id,fresh=True) if fresh
                                 else coordinator.read_checkpoint(ctx,job_id))
        if real_reported and not isinstance(dispatch,OcrAdmissionDispatch):
            raise ContractError("AS_REPORTED_ADMISSION_CHECKPOINT_REQUIRED")
        task = dispatch.task
        registry = coordinator.registry
        if real_reported:
            expected_symbol=symbol_item if task.engine_id.root=="tesseract-vie-eng" else None
            if (dispatch.symbol_item.root if dispatch.symbol_item else None)!=expected_symbol:
                raise ContractError("AS_REPORTED_SYMBOL_APPROVAL_SCOPE")
        if (dispatch.parent_job_id!=parent.job_id or task.source!=result.source or child.source!=result.source
                or child.attempt!=task.attempt or response.attempt!=child.attempt
                or response.dispatch_sha256!=digest(dispatch.model_dump_json().encode())
                or dispatch.registry_sha256!=bundle_digest(registry)):
            raise ContractError("FINANCIAL_CHILD_IDENTITY")
        expected = installations.get(dispatch.installation_id)
        if not expected or any(a.rights_status not in ("DEVELOPMENT_ONLY","REVIEWED_SCOPE")
                               for a in registry.engine_artifacts(task.engine_id.root)):
            raise ContractError("FINANCIAL_ENGINE_PURPOSE")
        location = safe_path(native.jobs.root,"installations/"+dispatch.installation_id,must_exist=True)
        data = read_bounded(safe_path(location,"installation.json",must_exist=True),64000,expected_root=location)
        install = OcrInstallation.model_validate_json(data)
        if (digest(data)!=expected or install.engine_id!=task.engine_id or install.registry_sha256!=dispatch.registry_sha256
                or install.installation_id!=dispatch.installation_id):
            raise ContractError("FINANCIAL_INSTALLATION_IDENTITY")
        if controlled and authority_issue is None:
            if (REGISTRY!=dispatch.registry_sha256 or not matches_installation(task,dispatch.installation_id,expected)
                    or task.kind!="cell" or any(item.input_variant!="raw" for item in task.items)
                    or len(task.items)!=2 or not response.inference_executed):
                authority_issue="OCR_GRADE_RUNTIME_SCOPE"
            else:
                for asset in install.files:
                    path=safe_path(location,asset.relative_path,must_exist=True)
                    raw=read_bounded(path,asset.byte_length,expected_root=location)
                    if len(raw)!=asset.byte_length or digest(raw)!=asset.sha256:
                        raise ContractError("OCR_GRADE_ASSET_INTEGRITY")
        if reported:
            if (task.kind!="cell" or response.status!="OK" or not response.inference_executed or response.result is None
                    or not {item.item_id.root for item in task.items}<=set(expected_cells)
                    or (not real_reported or flow) and len(task.items)!=len(expected_cells)):
                raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
            for asset in install.files:
                path=safe_path(location,asset.relative_path,must_exist=True)
                raw=read_bounded(path,asset.byte_length,expected_root=location)
                if len(raw)!=asset.byte_length or digest(raw)!=asset.sha256:
                    raise ContractError("AS_REPORTED_ASSET_INTEGRITY")
        for item in task.items:
            if reported:
                cell=expected_cells[item.item_id.root]
                if (item.region!=cell.region or item.printed_code!=cell.printed_code or item.role!="amount"
                        or item.locale!=LocaleProfile(locale="vi-VN") or item.input_variant!="raw"
                        or item.input_raster.clipped and item.input_raster.clip_reason!="REQUESTED_REGION_PIXEL_OUTWARD_ROUNDING"):
                    raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
                if flow and item.input_raster.sha256!=cell.input_sha256:
                    raise ContractError("VAS_B02_CROP_PIN")
            page_input=pages.get(item.region.page.physical_index)
            matches = [h for h in result.ocr_requirements if page_input and h.region.page==item.region.page
                       and h.attempt==parent.attempt and h.region.bbox.contains(item.region.bbox)
                       and h.raster==page_input[0].raster]
            if len(matches)!=1:
                raise ContractError("FINANCIAL_REQUIREMENT_AMBIGUOUS")
            crop=verify_variant(page_input[1],matches[0],item,crop_box=dispatch.crop_boxes.get(item.item_id.root)
                                if real_reported else None)
            if symbol_item is not None and item.item_id.root==symbol_item:
                if task.engine_id.root in symbol_records or (symbols is None)!=(task.engine_id.root!="tesseract-vie-eng"):
                    raise ContractError("AS_REPORTED_SYMBOL_PAIR_MISSING")
                packet=dict(dispatch=dispatch.model_dump_json().encode(),response=response.model_dump_json().encode())
                if symbols is not None:
                    packet.update(crop=crop,symbols=json.dumps(symbols,sort_keys=True).encode())
                symbol_records[task.engine_id.root]=packet
        tokens = {}
        if response.result is not None:
            validate_batch_result(task,response.result)
            pairs.append((task,response.result))
            unknown=ContextBinding(source=task.source,document_id=task.source.document_id,statement_id=None,
                table_id=None,subtable_id=None,header_path=(),row_id=None,column_id=None,row_role=None,column_role=None,
                concept=None,period=None,scope=None,measure=None,currency=None,unit_multiplier=None,precision=None,
                basis=None,state="UNKNOWN",ambiguities=(),evidence=())
            bindings.update({i.item_id.root:expected_cells[i.item_id.root].context if reported else unknown for i in task.items})
            if slots:
                for item in task.items:
                    seen.setdefault(item.item_id.root,[]).append((task.engine_id.root,item.region,bound_hybrid_item(item,slots)))
            literals=checkpoint_row_literals(dispatch,response,layout) if real_reported else {}
            row_literals.update(literals)
            tokens = {k:v.model_dump(mode="json") for k,v in
                      normalize_observations(task,response.result,registry,profile.profile_id,row_literals=literals).items()}
        records.append(dict(job=job_id, checkpoint=child.result_sha256, engine=task.engine_id.root,
                            qualification=registry.engine(task.engine_id.root).status, installation_sha256=expected,
                            registry_sha256=dispatch.registry_sha256, attempt=child.attempt.model_dump(mode="json"),
                            items=[i.model_dump(mode="json") for i in task.items], readings=response.result.model_dump(mode="json")
                            if response.result else None, normalized=tokens, status=response.status,
                            disposition="REVIEW_UNRESOLVED_CONTEXT"))
        if real_reported:
            records[-1].update(dispatch_sha256=response.dispatch_sha256,scope=dispatch.purpose,
                parent=dispatch.task.parent_result_sha256,authority=dispatch.execution.authorizer_ref,
                crop_boxes=dispatch.model_dump(mode="json")["crop_boxes"],layout=layout)
    if not pairs:
        return records,{}
    geometry=[]
    for key,items in seen.items():
        engines={e for e,_,_ in items}
        if (len(items)==2 and (len(engines)==2 if checkpoint_b01 else engines=={"paddle-mobile","tesseract-vie-eng"})
                and items[0][1:]==items[1][1:] and items[0][2] is not None):
            _,region,(binding,occurrence)=items[0]
            bindings[key]=binding
            geometry.append(dict(item=key,image=occurrence,region=region.model_dump(mode="json"),column=binding.column_id))
    proof=None
    if symbol_item is not None:
        proof=verify_checkpoint_symbol_pair(symbol_records,expected_cells[symbol_item],coordinator.registry,profile,
                                            ctx,native.blobs.authorizer)
        row_literals[proof.reading_id]=proof.reconstructed_literal
    summary=collect_supports(pairs,coordinator.registry,profile.profile_id,bindings,row_literals=row_literals)
    if proof is not None:
        summary["symbol_proof"]=proof.model_dump(mode="json")
    if reported:
        if len({task.engine_id for task,_ in pairs})!=2 or len(pairs)!=len(job_ids):
            raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
    if controlled:
        summary["p0_hybrid"] = dict(geometry=geometry, eligibility=[
            dict(candidate=proof.candidate.candidate_id,reason=ocr_eligibility_issue(proof,coordinator.registry,authority_issue))
            for proof in summary["support_sets"]])
        for record in records:
            record["disposition"]="REVIEW_F6_OCR_POLICY" if geometry else "REVIEW_UNRESOLVED_CONTEXT"
    if checkpoint_b01:
        summary["checkpoint_b01"] = dict(geometry=geometry,eligibility=[
            dict(candidate=proof.candidate.candidate_id,reason=b01_checkpoint_issue(proof,coordinator.registry))
            for proof in summary["support_sets"]])
        for record in records:
            record["disposition"]="REVIEW_F6_OCR_POLICY"
    return records,dict(summary,support_sets=[s.model_dump(mode="json") for s in summary["support_sets"]])


def reported_rows(summary,approval,registry,profile):
    from .contracts.ocr import EvidenceSupportSet

    proofs=[EvidenceSupportSet.model_validate_json(json.dumps(row)) for row in summary.get("support_sets",())]
    real=approval.source.tenant_id.root!="synthetic"
    flow=isinstance(approval,ReportedFlowApproval)
    expected={c.context.concept:c.printed_code for c in approval.cells} if flow else {k:v[0] for k,v in B003_ROWS.items()}
    if (len(proofs)!=len(expected) or summary.get("conflicting_items")
            or (not real or flow) and summary.get("unresolved_readings")
            or len(approval.cells)!=len(expected) or len({c.item_id for c in approval.cells})!=len(expected)
            or {c.context.concept for c in approval.cells}!=set(expected)
            or len({c.reporting for c in approval.cells})!=1):
        raise ContractError("AS_REPORTED_DEPENDENCY_INCOMPLETE")
    observations,rows,allowed=[],[],set()
    for cell in approval.cells:
        context=cell.context
        if (context.source!=approval.source or context.period!=approval.period or context.basis!="VAS"
                or context.scope!="consolidated" or context.currency!="VND" or context.measure!="amount"
                or context.unit_multiplier.value!="1" or expected[context.concept]!=cell.printed_code
                or flow and FLOW_ROWS["B02"].get(cell.printed_code,(None,))[0]!=context.concept):
            raise ContractError("AS_REPORTED_CONTEXT_SCOPE")
        matches=[p for p in proofs if p.candidate.binding==context and p.candidate.region==cell.region]
        if len(matches)!=1:
            raise ContractError("AS_REPORTED_INDEPENDENCE_MISSING")
        proof,=matches
        proof=independent_reported_pair(proof,registry,allow_cumulative=real and not flow)
        literal=proof.candidate.number.raw_text
        if flow and (digest(literal.strip().encode())!=cell.literal_sha256
                     or any(digest((s.number.raw_text or "").strip().encode())!=cell.literal_sha256 for s in proof.supports)):
            raise ContractError("VAS_B02_LITERAL_PIN")
        token=normalize(literal,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
        if token.status!="NUMERIC" or token.number!=proof.candidate.number:
            raise ContractError("AS_REPORTED_LITERAL_INVALID")
        identifier=proof.candidate.candidate_id
        serialized=proof.model_dump(mode="json")
        observations.append(dict(span_id=identifier,region=cell.region.model_dump(mode="json"),raw_text=literal))
        rows.append(dict(id=identifier,statement=context.statement_id,concept=context.concept,column=context.column_id,
            code=cell.printed_code,entity=approval.entity,context=context.model_dump(mode="json"),
            reporting=cell.reporting.model_dump(mode="json"),token=token.model_dump(mode="json"),
            support=serialized,scaled=token.number.value.value,clean=True))
        allowed.add(fingerprint(serialized))
    return observations,rows,allowed


def independent_reported_pair(proof,registry,*,allow_cumulative):
    from .contracts.ocr import EvidenceSupportSet

    supports=proof.supports
    if len({(row.number.raw_text or "").strip() for row in supports})!=1:
        raise ContractError("AS_REPORTED_LITERAL_CONFLICT")
    if not allow_cumulative and len(supports)!=2:
        raise ContractError("AS_REPORTED_INDEPENDENCE_MISSING")
    for i,left in enumerate(supports):
        for right in supports[i+1:]:
            if (left.ancestry.cache_parent_reading_id or right.ancestry.cache_parent_reading_id
                    or lineage_relation(left.ancestry,right.ancestry,registry.artifacts)!="DISTINCT_LINEAGE_METADATA"):
                continue
            if len(supports)==2:
                return proof
            candidate=proof.candidate.model_copy(update={"number":left.number,"reading_ids":(left.reading_id,right.reading_id)})
            return EvidenceSupportSet(candidate=candidate,path="ocr",supports=(left,right),native_evidence=(),human_evidence=None)
    raise ContractError("AS_REPORTED_INDEPENDENCE_MISSING")


def b01_checkpoint_issue(proof,registry):
    binding=proof.candidate.binding
    if (binding.state!="RESOLVED" or binding.statement_id!="B01" or binding.concept!="Debt"
            or binding.period.kind!="stock" or binding.currency!="VND" or binding.unit_multiplier.value!="1"
            or binding.precision.kind!="exact" or binding.scope!="separate"):
        return "OCR_CONTEXT_UNRESOLVED"
    if proof.candidate.number.value is None or proof.candidate.number.mark!="NUMERIC" or len(proof.supports)!=2:
        return "OCR_SUPPORT_INCOMPLETE"
    left,right=(s.ancestry for s in proof.supports)
    if left.cache_parent_reading_id or right.cache_parent_reading_id or lineage_relation(left,right,registry.artifacts)!="DISTINCT_LINEAGE_METADATA":
        return "OCR_SUPPORT_ANCESTRY_UNPROVEN"
    return None


def grade_b_rows(summary, native_rows, profile, *, checkpoint_b01=False):
    key="checkpoint_b01" if checkpoint_b01 else "p0_hybrid"
    eligible={entry["candidate"] for entry in summary.get(key,{}).get("eligibility",()) if entry["reason"] is None}
    # The value comes from the two source readings. Entity and its evidence
    # come from the native context on that exact page and column.
    for support in summary.get("support_sets",()):
        candidate=support["candidate"]
        if candidate["candidate_id"] not in eligible:
            continue
        context=candidate["binding"]
        col=context["column_id"]
        sources=[r for r in native_rows if r["column"]==col and r["concept"]==("Assets" if checkpoint_b01 else "Revenue")
                 and r["context"]["period"]==context["period"] and r["clean"]]
        if len(sources)!=1:
            continue
        source=sources[0]
        number=candidate["number"]
        token=normalize(number["raw_text"],role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
        if token.status!="NUMERIC" or token.number.model_dump(mode="json")!=number:
            continue
        identifier=candidate["candidate_id"]
        observation=dict(span_id=identifier,region=candidate["region"],raw_text=number["raw_text"])
        row=dict(id=identifier,statement=context["statement_id"],concept=context["concept"],column=col,
                 code="300" if checkpoint_b01 else "20",entity=source["entity"],
                 entity_ref=source["entity_ref"],context=context,token=token.model_dump(mode="json"),support=support,
                 scaled=number["value"]["value"],clean=True)
        yield observation,row
