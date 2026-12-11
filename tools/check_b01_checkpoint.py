"""Recheck the pinned local B01 observation checkpoint without granting publication."""
import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re

from evidence_runs import new_run, save
from profile_public_ocr import B01_REVISION, B01_SHA, ROOT, contextual_cells, load_source
from finagent.b01_evidence import (B01_TEMPLATE, B003_DEPENDENCIES, B003_ROWS, accounting_basis, annual_flow_columns, dated_stock_columns, labelled_periods,
                                 link_period_columns, mapped_flow_rows, mapped_rows, page_header, stitch_headers)
from finagent.contracts.base import ContractError
from finagent.contracts.context import ContextBinding, SourcePrecision, StockPeriod
from finagent.contracts.numeric import DecimalValue
from finagent.contracts.geometry import RegionRef
from finagent.contracts.identity import TenantId
from finagent.contracts.ocr import OcrInspectionDispatch, OcrWorkerResponse, validate_batch_result
from finagent.evidence_cells import lexical_comparison
from finagent.financial_kernel import DEFINITIONS_SHA256
from finagent.local_store import digest, read_bounded, safe_path, source_for, strict_json
from finagent.registry import load_registry_json
from finagent.statements import EQUATIONS, fingerprint
from finagent.table_structure import GROUPED_AMOUNT, assertion, reconstruct


def checkpoint_bytes(page, packet, expected):
    entry=page["ocr"]
    checkpoint=entry["inspection_checkpoint"]
    if set(checkpoint)!=expected or entry["status"]!="OK" or not entry["permit_revoked"]:
        raise ContractError("B01_CHECKPOINT_STATUS")
    originals={}
    for key in expected:
        row=checkpoint[key]
        name=f"page-{page['page']:02}-{key}.json"
        if row["file"]!=name:
            raise ContractError("B01_CHECKPOINT_FILE")
        raw=read_bounded(safe_path(packet,name,must_exist=True),1_000_000,expected_root=packet)
        if digest(raw)!=row["sha256"]:
            raise ContractError("B01_CHECKPOINT_PIN")
        originals[key]=raw
    return originals


def replay(page, packet, source):
    entry=page["ocr"]
    originals=checkpoint_bytes(page,packet,{"dispatch","response","layout"})
    dispatch=OcrInspectionDispatch.model_validate_json(originals["dispatch"])
    response=OcrWorkerResponse.model_validate_json(originals["response"])
    layout=strict_json(originals["layout"],1_000_000)
    task=dispatch.task
    if (task.source!=source or len(task.items)!=1 or
            task.parent_result_sha256!=page["native"]["inspection_sha256"] or
            response.dispatch_sha256!=entry["dispatch_sha256"]
            or response.dispatch_sha256!=digest(originals["dispatch"])
            or response.attempt!=task.attempt or response.result is None
            or layout["dispatch_sha256"]!=response.dispatch_sha256):
        raise ContractError("B01_CHECKPOINT_BINDING")
    validate_batch_result(task,response.result)
    item=task.items[0]
    raster=item.input_raster
    parent=page["native"]["raster"]["sha256"]
    if (raster.page.physical_number!=page["page"] or raster.sha256!=entry["input_sha256"]
            or parent not in (raster.sha256,raster.parent_raster_hash)
            or set(layout["spans"])!={item.item_id.root}):
        raise ContractError("B01_CHECKPOINT_RASTER")
    words=[(word["text"],RegionRef.model_validate_json(json.dumps(word["region"])))
           for word in layout["spans"][item.item_id.root]]
    if len(words)>768 or any(type(text) is not str or len(text)>128 for text,_ in words):
        raise ContractError("OCR_LAYOUT_LIMIT")
    return item,reconstruct(words,item.region,raster.transform)


def replay_cells(page, packet, source):
    originals=checkpoint_bytes(page,packet,{"dispatch","response","registry"})
    dispatch=OcrInspectionDispatch.model_validate_json(originals["dispatch"])
    response=OcrWorkerResponse.model_validate_json(originals["response"])
    registry=load_registry_json(originals["registry"])
    task=dispatch.task
    parent=page["native"]
    parents={row["page"]["physical_number"]:row["sha256"] for row in parent.get("rasters") or (parent["raster"],)}
    if (task.kind!="cell" or task.source!=source or task.parent_result_sha256!=parent["inspection_sha256"]
            or dispatch.registry_sha256!=registry.content_sha256 or response.result is None
            or response.dispatch_sha256!=digest(originals["dispatch"])
            or response.dispatch_sha256!=page["ocr"]["dispatch_sha256"]
            or any(item.input_raster.parent_raster_hash!=parents.get(item.region.page.physical_number)
                   for item in task.items)):
        raise ContractError("B01_CHECKPOINT_BINDING")
    registry.bundle.validate_observation_refs(task,response.result)
    recorded={row["item_id"]:row for row in page["ocr"]["cell_verification"]}
    observations=response.result.observations
    if len(recorded)!=len(observations) or any(
            recorded[row.item_id.root]["literal"]!=lexical_comparison(row,registry.bundle.numeric_profiles[0])
            or recorded[row.item_id.root]["geometry"]!=row.region.model_dump(mode="json") for row in observations):
        raise ContractError("B01_CHECKPOINT_REPLAY")
    return observations,registry.bundle


def replay_row_context(page,packet,source,rows):
    tesseract=page["engine"]=="tesseract-vie-eng"
    expected={"dispatch","response","registry"} | ({"layout"} if tesseract else set())
    originals=checkpoint_bytes(page,packet,expected)
    dispatch=OcrInspectionDispatch.model_validate_json(originals["dispatch"])
    response=OcrWorkerResponse.model_validate_json(originals["response"])
    registry=load_registry_json(originals["registry"])
    task=dispatch.task
    parent=page["native"]
    hashes={r["page"]["physical_number"]:r["sha256"] for r in parent.get("rasters") or (parent["raster"],)}
    layout=strict_json(originals["layout"],1_000_000) if tesseract else None
    if (task.kind!="region" or task.source!=source or task.parent_result_sha256!=parent["inspection_sha256"]
            or task.engine_id.root!=page["engine"] or dispatch.registry_sha256!=registry.content_sha256
            or not response.inference_executed or response.result is None
            or response.dispatch_sha256!=digest(originals["dispatch"])
            or response.dispatch_sha256!=page["ocr"]["dispatch_sha256"]
            or layout is not None and layout["dispatch_sha256"]!=response.dispatch_sha256
            or {item.item_id.root for item in task.items}!=set(rows)
            or any(item.input_raster.parent_raster_hash!=hashes.get(item.region.page.physical_number)
                   for item in task.items)):
        raise ContractError("B01_CHECKPOINT_BINDING")
    registry.bundle.validate_observation_refs(task,response.result)
    observations=response.result.observations
    recorded=contextual_cells(task,observations,layout,rows,registry.bundle.numeric_profiles[0])
    saved=page["ocr"]["row_context"]
    legacy=all("boundary_conflict" not in decision for decision in saved)
    comparable=[{k:v for k,v in r.items() if k!="boundary_conflict"} for r in recorded] if legacy else recorded
    if comparable!=saved:
        raise ContractError("B01_CHECKPOINT_REPLAY")
    return recorded,observations,registry.bundle


def map_row_context(page,packet,source,rows):
    recorded,observations,_=replay_row_context(page,packet,source,rows)
    originals=checkpoint_bytes(page,packet,{"dispatch","response","registry","layout"})
    dispatch=OcrInspectionDispatch.model_validate_json(originals["dispatch"])
    layout=strict_json(originals["layout"],1_000_000)
    mapped=[]
    for item,decision in zip(dispatch.task.items,recorded,strict=True):
        key=item.item_id.root
        if decision["literal"] is None:
            continue
        words=tuple((w["text"],RegionRef.model_validate(w["region"])) for w in layout["spans"][key])
        lines,_,_ = reconstruct(words,item.region,item.input_raster.transform)
        matches=mapped_rows(lines,item.region,item.input_raster.transform,inspect_lexical_defects=True)
        if len(matches)!=1:
            continue
        row,=matches
        _,code,column=key.split("-")
        column=int(column)
        raw,ref=row["columns"][column]
        if (row["printed_code"]==code and digest(raw.encode())==decision["literal"]["literal_sha256"]
                and ref.model_dump(mode="json") in decision["segments"]):
            reading=next(o for o in observations if o.item_id==item.item_id)
            mapped.append((row,column,ref,digest(raw.encode()),reading.reading_id.root))
    return mapped


def bind_candidate(row, column, ref, header, basis=None):
    """Keep fields missing from observation explicit in the normal binding contract."""
    evidence=header["evidence"]
    year,unit=(RegionRef.model_validate_json(json.dumps(evidence[name][column]))
               for name in ("years","currencies"))
    caption,title=(RegionRef.model_validate_json(json.dumps(evidence[name])) for name in ("caption","title"))
    period=date.fromisoformat(header["periods"][column])
    source=ref.page.source
    table=f"b01-{source.revision_id.root}-p{ref.page.physical_number}"
    multiplier=header["unit_multiplier"]
    binding_proofs=[]
    if multiplier is not None:
        binding_proofs.append(assertion("unit_multiplier","column",unit,multiplier))
    if basis is not None:
        binding_proofs.append(assertion("basis","document",basis,"VAS"))
    return ContextBinding(source=source,document_id=source.document_id,statement_id="B01",
        table_id=table,subtable_id=None,header_path=(title.region_id.root,caption.region_id.root,year.region_id.root),
        row_id=row["row"].region_id.root,column_id=f"{table}-col-{column+1}",row_role="total",column_role="value",
        concept=row["concept"],period=StockPeriod(as_of=period,fiscal_year=period.year),scope=header["scope"],
        measure="amount",currency=header["currency"],
        unit_multiplier=DecimalValue(value=multiplier,scale=0) if multiplier is not None else None,
        precision=SourcePrecision(kind="unknown",display_increment=None,evidence_refs=()),
        basis="VAS" if basis is not None else None,state="AMBIGUOUS",
        ambiguities=tuple(field for field,missing in (("unit_multiplier",multiplier is None),("basis",basis is None),
                                                     ("precision",True)) if missing),evidence=(
            assertion("concept","row",row["row"],row["concept"]),
            assertion("concept","row",row["row"],row["printed_code"]),
            assertion("row_role","row",row["row"],"total"),
            assertion("period","header",caption,period.strftime("%d/%m")),
            assertion("period","column",year,str(period.year)),
            assertion("column_role","column",year,"value"),
            assertion("scope","header",title,header["scope"]),
            assertion("currency","column",unit,header["currency"]),
            assertion("measure","column",unit,"amount"),
            *binding_proofs,
        ))


def recovery_plans(rows,raster):
    from finagent.evidence_cells import resegment_cell
    from finagent.native_numbers import normalize
    from finagent.contracts.native import LocaleProfile

    profile=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle.numeric_profiles[0]
    plans=[]
    for row in rows:
        if len(row["columns"])!=2:
            continue
        for index,(literal,ref) in enumerate(row["columns"]):
            token=normalize(literal,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
            if token.status not in ("AMBIGUOUS","INVALID"):
                continue
            trim=literal.startswith("|") or literal.endswith("|")
            neighbor=row["columns"][1-index][1]
            area=resegment_cell(ref,(neighbor,),raster,edge_trim=trim)
            plans.append(dict(item_id=f"{row['row'].region_id.root}-cell-{index}",row=row["row"].region_id.root,
                column=index,concept=row["concept"],printed_code=row["printed_code"],status=token.status,
                input_literal_sha256=digest(literal.encode()),method=("TRIM_DETACHED_RULE" if trim else "RESEGMENT_CELL")
                if area is not None else "REVIEW_GEOMETRY",region=area.model_dump(mode="json") if area is not None else None,
                original_region=ref.model_dump(mode="json")))
    return plans


def statement_ranges(pages):
    groups=[]
    previous=None
    for page in pages:
        header=page.get("labelled_periods")
        if not header:
            previous=None
            continue
        signature=tuple(header.get(key) for key in ("statement","scope","current_endpoint","prior_endpoint",
            "current_year","prior_year","currency","prior_reclassified","prior_restated"))
        if header["continuation"] and previous==(page["page"]-1,signature):
            groups[-1]["pages"].append(page["page"])
        else:
            groups.append(dict(statement=header["statement"],pages=[page["page"]],
                               opening_observed=not header["continuation"]))
        previous=page["page"],signature
    return groups


def check(run_id, expected_sha, *, layout_only=False, row_context=None):
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}",run_id):
        raise ContractError("B01_CHECKPOINT_SCOPE")
    run=safe_path(ROOT/"artifacts/m7/runs",run_id,must_exist=True)
    raw=read_bounded(run/"PUBLIC_OCR_PROFILE.json",3_000_000,expected_root=run)
    if digest(raw)!=expected_sha:
        raise ContractError("B01_REPORT_PIN")
    report=strict_json(raw,3_000_000)
    source_sha=report["source_sha256"] if layout_only else B01_SHA
    source=source_for(load_source(report["source_path"],source_sha,10_000_000),TenantId("public-dev-vn"))
    if (report["source"]!=source.model_dump(mode="json") or not layout_only and source.revision_id.root!=B01_REVISION
            or not report["attempt_removed"] or not report["source_grants_revoked"]):
        raise ContractError("B01_REPORT_SCOPE")
    temp=Path(os.environ["LOCALAPPDATA"])/"Temp"
    packet=safe_path(temp,("FinAgent-DEV-OCR-" if layout_only else "FinAgent-B01-Oracle-")+run_id[-12:],must_exist=True)
    if layout_only:
        if str(packet)!=report["local_checkpoint_packet"]:
            raise ContractError("B01_REPORT_SCOPE")
        manifest={"regions":[]}
    else:
        manifest=strict_json(read_bounded(packet/"regions.json",64_000,expected_root=packet),64_000)
        if (str(packet)!=report["local_oracle_packet"] or manifest["source_sha256"]!=B01_SHA
                or manifest["revision"]!=B01_REVISION or manifest["regions"]!=report["oracle_regions"]):
            raise ContractError("B01_REGION_MANIFEST")
    pages={page["page"]:page for page in (report,*report.get("related_pages",()))}
    contextual={}
    if row_context is not None:
        from profile_b01_cells import load_run, targets

        context_id,context_pin=row_context
        supplemental=load_run(context_id,context_pin)
        supplemental_packet=safe_path(temp,"FinAgent-DEV-OCR-"+context_id[-12:],must_exist=True)
        if (layout_only or supplemental["source"]!=report["source"] or supplemental["engine"]!="tesseract-vie-eng"
                or supplemental["region_selection"]!="checkpoint-row-context" or supplemental["ocr"]["table_profile_sha256"]!=expected_sha
                or not supplemental["attempt_removed"] or not supplemental["source_grants_revoked"]
                or str(supplemental_packet)!=supplemental["local_checkpoint_packet"]):
            raise ContractError("B01_REPORT_SCOPE")
        identifiers={item["item_id"] for item in supplemental["ocr"]["row_context"]}
        if any(not re.fullmatch(r"b01-[0-9]{3}-[01]",key) for key in identifiers):
            raise ContractError("B01_RECOVERY_SCOPE")
        number=supplemental["page"]
        picked=targets(report,packet,expected_sha,{key.split("-")[1] for key in identifiers})
        rows={k:v for k,v in picked[number]["rows"].items() if k in identifiers}
        contextual[number]=map_row_context(supplemental,supplemental_packet,source,rows)
    for record in manifest["regions"]:
        raster=record["raster"]
        native=pages[raster["page"]["physical_number"]]["native"]["raster"]
        image=read_bounded(safe_path(packet,record["file"],must_exist=True),4_000_000,expected_root=packet)
        if (raster["page"]!=native["page"] or raster["parent_raster_hash"]!=native["sha256"]
                or not image.startswith(b"\x89PNG\r\n\x1a\n") or digest(image)!=raster["sha256"]):
            raise ContractError("B01_REGION_PIN")

    summaries,headers=[],[]
    periods={}
    basis_ref=None
    for number,page in sorted(pages.items()):
        if layout_only and "inspection_checkpoint" not in page["ocr"]:
            summaries.append(dict(page=number,verified_checkpoint=False,status="INSPECTION_INCOMPLETE"))
            continue
        if "inspection_checkpoint" not in page["ocr"]:
            raise ContractError("B01_CHECKPOINT_MISSING")
        item,(lines,md,cells)=replay(page,packet,source)
        if number<report["page"] and basis_ref is None:
            basis_ref=accounting_basis(lines,item.region)
        first=next((i for i,line in enumerate(lines)
                    if sum(bool(GROUPED_AMOUNT.fullmatch(word[0])) for word in line)>=2),len(lines))
        header=page_header(lines,item.region,first)
        if number>=9:
            headers.append(header)
        rows=mapped_rows(lines[first:],item.region,item.input_raster.transform,inspect_lexical_defects=True) if header else ()
        observed=[dict(concept=row["concept"],printed_code=row["printed_code"],row=row["row"].model_dump(mode="json"),
                       columns=[dict(region=ref.model_dump(mode="json"),literal_sha256=digest(raw.encode()),
                                     lexical_status="GROUPED" if GROUPED_AMOUNT.fullmatch(raw) else "UNRESOLVED",
                                     context=bind_candidate(row,column,ref,header,basis_ref).model_dump(mode="json"))
                                for column,(raw,ref) in enumerate(row["columns"])]) for row in rows]
        if header:
            for row,column,ref,value_pin,reading in contextual.get(number,()):
                binding=bind_candidate(row,column,ref,header,basis_ref)
                if any(current["concept"]==row["concept"] and cell["context"]["column_id"]==binding.column_id
                       for current in observed for cell in current["columns"]):
                    continue
                observed.append(dict(concept=row["concept"],printed_code=row["printed_code"],row=row["row"].model_dump(mode="json"),
                    columns=[dict(region=ref.model_dump(mode="json"),literal_sha256=value_pin,reading_id=reading,
                                  context_checkpoint_sha256=row_context[1],context=binding.model_dump(mode="json"))]))
        labelled=(labelled_periods(lines,item.region,first) or dated_stock_columns(lines,item.region,first)
                  or annual_flow_columns(lines,item.region,first))
        physical=link_period_columns(labelled,cells,item.input_raster)
        candidates=()
        if layout_only and not header and labelled and physical:
            candidates=(mapped_rows(lines[first:],item.region,item.input_raster.transform,inspect_lexical_defects=True)
                        if labelled["statement"]=="B01" else mapped_flow_rows(
                            lines,item.region,cells,physical,labelled["statement"],item.input_raster.transform,
                            inspect_lexical_defects=True))
            for row in candidates:
                observed.append(dict(concept=row["concept"],printed_code=row["printed_code"],row=row["row"].model_dump(mode="json"),
                    columns=[dict(region=ref.model_dump(mode="json"),literal_sha256=digest(raw.encode()),
                                  column_id=link["column_id"],period_role=link["column_role"],period_endpoint=link["endpoint"],
                                  period_evidence=link["region"],column_adjustment=link.get("adjustment"),
                                  lexical_status="GROUPED" if GROUPED_AMOUNT.fullmatch(raw) else "UNRESOLVED",
                                  binding_state="AMBIGUOUS")
                             for (raw,ref),link in zip(row["columns"],physical,strict=True)
                             if labelled["statement"]!="B01" or
                             any(cell_ref==ref and binding.column_id==link["column_id"] for _,cell_ref,binding in cells)]))
        if header:
            for row in observed:
                for column in row["columns"]:
                    context=column["context"]
                    periods.setdefault(context["period"]["as_of"],[]).append((row["concept"],context))
        summary=dict(page=number,verified_checkpoint=True,candidate_cells=len(cells),mapped_rows=observed,
            header={k:v for k,v in header.items() if k!="page"} if header else None,
            labelled_periods=labelled,physical_columns=physical)
        if layout_only:
            summary["statement_hypotheses"]=md["statement"]
            summary["reading_id"]=page["ocr"]["readings"][0]["reading_id"]
            summary["recovery_plan"]=recovery_plans(candidates,item.input_raster)
        if layout_only and labelled and labelled["statement"]=="B02":
            closure={}
            for link in physical:
                found=Counter(row["concept"] for row in observed if any(
                    cell["column_id"]==link["column_id"] and cell.get("lexical_status")=="GROUPED" for cell in row["columns"]))
                closure[link["column_id"]]={
                    name:tuple(c for c in (target,*(concept for _,concept in terms)) if found[c]!=1)
                    for name,statement,target,terms in EQUATIONS if statement=="B02" and name.startswith("B004")}
            summary["observed_dependency_gaps"]=closure
        summaries.append(summary)
    continuation="NOT_EVALUATED"
    if not layout_only:
        try:
            linked=stitch_headers(headers)
        except ContractError as error:
            continuation=error.code
        else:
            continuation=f"LINKED_{len(linked)}_PAGES"
    result=dict(profile_sha256=expected_sha,source=source.model_dump(mode="json"),template=B01_TEMPLATE,
                png_regions_verified=len(manifest["regions"]),pages=summaries,continuation=continuation,
                financial_admission=False)
    if layout_only:
        result["statement_ranges"]=statement_ranges(summaries)
    if periods and not layout_only:
        bundle=load_registry_json((ROOT/"config/ocr.candidates.json").read_bytes()).bundle
        period_closure={}
        for period,rows in periods.items():
            counts=Counter(concept for concept,_ in rows)
            period_closure[period]=dict(missing_or_duplicate={rule:tuple(concept for concept in required if counts[concept]!=1)
                for rule,required in B003_DEPENDENCIES.items()},
                unresolved_fields=sorted({field for _,context in rows for field in context["ambiguities"]}))
        result["f6_handoff"] = dict(
            checkpoint_class="INSPECTION_ONLY", policy_mapping=B01_TEMPLATE, rule_dependencies=B003_DEPENDENCIES,
            printed_codes={concept:row[0] for concept,row in B003_ROWS.items()},
            mapping_sha256=fingerprint([B01_TEMPLATE,B003_ROWS,B003_DEPENDENCIES]),
            proposed_policy_pins=dict(template=fingerprint([B01_TEMPLATE,B003_ROWS]),rules=fingerprint(B003_DEPENDENCIES),
                numeric_profile=fingerprint(bundle.numeric_profiles[0].model_dump(mode="json")),
                definitions=DEFINITIONS_SHA256),periods=period_closure,
            publication_blockers=("COMMITTED_ADMISSION_CHECKPOINT_REQUIRED","EXACT_SOURCE_PRECISION_REQUIRED",
                                  "F6_VAS_B01_TEMPLATE_AND_RULE_PIN_REQUIRED"))
    output=new_run(ROOT,"m7")
    save(output,"B01_CHECKPOINT_VERIFICATION.json",result|{"source_run":run_id})
    print(json.dumps(dict(checked_pages=sum(row["verified_checkpoint"] for row in summaries),continuation=continuation,
                          verified_regions=len(manifest["regions"]),report=output.relative_to(ROOT).as_posix())))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("report_sha256")
    parser.add_argument("--layout-only",action="store_true")
    parser.add_argument("--row-context",nargs=2,metavar=("RUN","SHA256"))
    args=parser.parse_args()
    check(args.run,args.report_sha256,layout_only=args.layout_only,row_context=args.row_context)
