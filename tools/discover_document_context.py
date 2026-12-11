"""Recover context from a new exact DEV PDF through the native inspection broker."""
import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import time
import uuid
from datetime import date

from pydantic import ValidationError

from evidence_runs import new_run, save
from check_b01_checkpoint import checkpoint_bytes
from profile_m6 import BUDGET
from profile_public_native import HEADINGS, heading_kinds, printed_toc_hints, run_window
from profile_public_ocr import AUTHORITY, ROOT, cell_window, install_model, load_source, observations, prepared_paddle, worker_profile
from finagent.agent_core import LocalAgent, RunBudget
from finagent.agent_tools import FACT_CONCEPTS, intent_subgoals
from finagent.context_recovery import ContextSpan, ScopedContextRecovery, bind_annual_period
from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext, require_current_authorization
from finagent.contracts.geometry import RasterProvenance, RegionRef
from finagent.contracts.identity import TenantId
from finagent.contracts.native import LocaleProfile, NativeLimits, WorkerRequest
from finagent.contracts.ocr import OcrInspectionDispatch, OcrWorkerResponse, ReadingAncestry, lineage_relation, validate_batch_result
from finagent.financial_kernel import FLOW, REGISTRY
from finagent.local_store import ControlledAuthorizer, SyntheticCatalog, atomic_write, digest, source_for, strict_json
from finagent.native_numbers import normalize
from finagent.statements import EQUATIONS
from finagent.table_structure import GROUPED_AMOUNT, folded, reconstruct


HEADING_DPI=96
TARGET_DPI=135
PROGRESSIVE_WALL_MS=35_000
CONTINUATION_WALL_MS=60_000
CONTINUATION_ATTEMPTS=4
PADDLE_MIN_REMAINING_MS=25_000
PADDLE_CELL_WALL_MS=32_000


def target_window(windows,heading_matches,toc_hints):
    headings={match["page"] for match in heading_matches}
    if len(headings)==1:
        return min(headings)-1,1,"OCR_HEADING"
    if len(headings)>1:
        return None
    ranges={tuple(span) for entry in toc_hints for span in entry["ranges"]}
    if len(ranges)!=1 or not windows or windows[0]["status"]!="OK":
        return None
    first,last=next(iter(ranges))
    total=windows[0]["total_pages"]
    if not 1<=first<=last<=total:
        return None
    labels=windows[0].get("pdf_labels",[])
    matched=[index for index,label in enumerate(labels) if label is not None and int(label)==first]
    if len(matched)==1:
        return matched[0],min(2,total-matched[0]),"UNIQUE_PDF_PAGE_LABEL"
    # Physical candidates are provisional until title, table and a printed footer are observed.
    return first-1,min(2,total-first+1),"PRINTED_TOC_HINT"


def target_table_candidates(window,entry,packet,source,goal,dependencies,registry,*,continuation=None):
    from finagent.b01_evidence import (annual_flow_columns, link_period_columns, mapped_flow_rows,
                                      printed_flow_formula, unscaled_vnd_flow_units)

    originals=checkpoint_bytes(dict(ocr=entry,page=window["start"]+1),packet,{"dispatch","response","layout","registry"})
    dispatch=OcrInspectionDispatch.model_validate_json(originals["dispatch"])
    response=OcrWorkerResponse.model_validate_json(originals["response"])
    layout=strict_json(originals["layout"],1_000_000)
    if (dispatch.task.source!=source or dispatch.task.parent_result_sha256!=window["inspection_sha256"]
            or dispatch.registry_sha256!=registry.content_sha256 or response.result is None
            or response.dispatch_sha256!=digest(originals["dispatch"])
            or layout.get("dispatch_sha256")!=response.dispatch_sha256):
        raise ContractError("DOCUMENT_TARGET_CHECKPOINT_SCOPE")
    validate_batch_result(dispatch.task,response.result)
    registry.bundle.validate_observation_refs(dispatch.task,response.result)
    parent={page["page"]:page["raster_sha256"] for page in window["pages"]}
    pages=[]
    for item in dispatch.task.items:
        raster=item.input_raster
        page=raster.page.physical_number
        if parent.get(page) not in (raster.sha256,raster.parent_raster_hash):
            raise ContractError("DOCUMENT_TARGET_RASTER_SCOPE")
        words=[(row["text"],RegionRef.model_validate(row["region"])) for row in layout["spans"].get(item.item_id.root,())]
        if len(words)>768:
            raise ContractError("OCR_LAYOUT_LIMIT")
        lines,_,cells=reconstruct(words,item.region,raster.transform)
        text=[" ".join(word[0] for word in line) for line in lines]
        heading=heading_kinds(" ".join(text[:14]))
        contents=any("MUC LUC" in folded(line) or "TABLE OF CONTENTS" in folded(line) for line in text[:14])
        statement_match=heading==[goal] and not contents
        footers=[]
        for line,label in zip(lines,text,strict=True):
            if len(line)!=1 or not label.isascii() or not label.isdecimal() or not 0<int(label)<=999:
                continue
            ref=line[0][1]
            ys=[raster.transform.apply(x,y)[1] for x in (ref.bbox.x0,ref.bbox.x1) for y in (ref.bbox.y0,ref.bbox.y1)]
            if min(ys)>=raster.height*.88:
                footers.append(dict(printed=int(label),region=ref.model_dump(mode="json")))
        evidence=dict(page=page,statement_match=statement_match,raster_sha256=raster.sha256,
                      observed_headings=heading,mapped=[],missing=list(dependencies),header_state="UNRESOLVED",
                      footer=footers[0] if len(footers)==1 else None)
        if statement_match and goal in ("income_statement","cash_flow"):
            first=next((i for i,line in enumerate(lines) if sum(bool(GROUPED_AMOUNT.fullmatch(w[0])) for w in line)>=2),len(lines))
            header=annual_flow_columns(lines,item.region,first)
            columns=link_period_columns(header,cells,raster)
            if header and header["statement"]==("B02" if goal=="income_statement" else "B03") and len(columns)==2:
                rows=mapped_flow_rows(lines,item.region,cells,columns,header["statement"],raster.transform,
                                      inspect_lexical_defects=True)
                occurrences=Counter(row["concept"] for row in rows)
                found={name for name,count in occurrences.items() if count==1}
                required=set(dependencies)
                for rule,form,target,terms in reversed(EQUATIONS):
                    if form==header["statement"] and rule in ("B004.revenue","B004.gross") and target in required:
                        required.update((target,*(key for _,key in terms)))
                units=unscaled_vnd_flow_units(lines,header)
                locale=LocaleProfile(locale="vi-VN")
                numeric=registry.bundle.numeric_profiles[0]
                if continuation is not None and goal=="income_statement" and required<=found:
                    reading=next(o for o in response.result.observations if o.item_id==item.item_id)
                    formulas={rule:ref.model_dump(mode="json") for rule,target,literal in (
                        ("B004.revenue","Revenue","(10=01-02)"),("B004.gross","Gross","(20=10-11)"))
                        for row in rows if row["concept"]==target and
                        (ref:=printed_flow_formula(lines,item.region,row,literal)) is not None}
                    continuation[page]=(header,columns,cells,tuple(row for row in rows if row["concept"] in required),
                                        reading.reading_id.root,formulas,units)
                evidence.update(header_state="CANDIDATE",context={k:header.get(k) for k in
                    ("statement","scope","currency","current_endpoint","prior_endpoint")},
                    unit_multiplier_candidate="1" if units else None,
                    vnd_unit_regions=[ref.model_dump(mode="json") for ref in units],
                    missing=sorted(set(dependencies)-found),
                    admission_dependencies_missing=sorted(required-found),
                    mapped=[dict(concept=row["concept"],code=row["printed_code"],
                        row=row["row"].model_dump(mode="json"),columns=[
                            dict(literal_sha256=digest(raw.encode()),region=region.model_dump(mode="json"),
                                 lexical_status=normalize(raw,role="amount",locale=locale,profile=numeric).status)
                            for raw,region in row["columns"]]) for row in rows if row["concept"] in required
                            and row["concept"] in found])
        pages.append(evidence)
    return pages


def continuation_cells(raster,columns,rows,reading,pin):
    """Expand observed cell regions without crossing the other column or another row."""
    prepared={}
    for row in rows:
        neighbors=tuple({"region":ref.model_dump(mode="json")} for _,ref in row["columns"])
        for index,neighbor in enumerate(neighbors):
            logical=row["columns"][index][1]
            crop=cell_window(neighbor,raster,neighbors=neighbors)
            if not crop.bbox.contains(logical.bbox) or any(
                    min(crop.bbox.x1,ref.bbox.x1)>max(crop.bbox.x0,ref.bbox.x0) and
                    min(crop.bbox.y1,ref.bbox.y1)>max(crop.bbox.y0,ref.bbox.y0)
                    for other in rows for _,ref in other["columns"] if ref!=logical):
                raise ContractError("CONTINUATION_CELL_GEOMETRY")
            identifier=f"b02-{row['printed_code']}-{index}"
            if identifier in prepared:
                raise ContractError("CONTINUATION_CELL_GEOMETRY")
            prepared[identifier]=dict(region=crop.model_dump(mode="json"),geometry_fenced=True,
                context_region=logical.model_dump(mode="json"),row=row["row"].region_id.root,
                column=columns[index]["column_id"],reading_id=reading)
    return {raster.page.physical_number:dict(sha256=pin,rows=prepared)}


def pair_statement_cells(attempts,artifacts,expected):
    left,right=(attempts[engine] for engine in ("tesseract-vie-eng","paddle-mobile"))
    if any(attempt.get("status")!="OK" or attempt["worker"]["active_processes"]!=0
           or not attempt["permit_revoked"] for attempt in (left,right)):
        return dict(supported=0,cells=[],error="OCR_READER_UNAVAILABLE")
    a,b=({row["item_id"]:row for row in attempt["cell_verification"]} for attempt in (left,right))
    ancestry=({row["item_id"]:ReadingAncestry.model_validate_json(json.dumps(row["ancestry"])) for row in attempt["readings"]}
              for attempt in (left,right))
    left_origins,right_origins=ancestry
    if a.keys()!=b.keys() or a.keys()!=expected or left["table_profile_sha256"]!=right["table_profile_sha256"]:
        raise ContractError("CONTINUATION_CELL_SET")
    cells=[]
    for key in sorted(a):
        first,second=a[key],b[key]
        if any(first[field]!=second[field] for field in ("row","column","geometry","input_sha256","source_candidate")):
            raise ContractError("CONTINUATION_CELL_GEOMETRY")
        relation=lineage_relation(left_origins[key],right_origins[key],artifacts)
        readings=(first["literal"],second["literal"])
        numbers=[literal["locales"].get("vi-VN",{"status":literal["status"]}) for literal in readings]
        same=(all(number["status"]=="NUMERIC" for number in numbers)
              and numbers[0]["value_sha256"]==numbers[1]["value_sha256"]
              and readings[0]["literal_sha256"]==readings[1]["literal_sha256"])
        cells.append(dict(item=key,input_sha256=first["input_sha256"],ancestry=relation,
                          statuses=[num["status"] for num in numbers],literal_agreement=same,
                          supported=relation=="DISTINCT_LINEAGE_METADATA" and same))
    return dict(supported=sum(row["supported"] for row in cells),cells=cells)


def candidate_b004(rows,primary,pairs,formulas,periods):
    """Evaluate only independently supported operands under the printed subtraction convention."""
    from finagent.financial_validation import exact_sum
    from finagent.flow_policy import DEDUCTIONS, FLOW_NUMERIC_PROFILE, RULES

    supported={c["item"] for c in pairs["cells"] if c["supported"]}
    by_item={reading.item_id.root:reading for reading in primary if reading.item_id.root in supported}
    proof=[]
    for column,period in enumerate(periods):
        amounts={}
        for row in rows:
            reading=by_item.get(f"b02-{row['printed_code']}-{column}")
            if reading is None:
                continue
            token=normalize(reading.raw_text,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=FLOW_NUMERIC_PROFILE)
            if token.status=="NUMERIC" and token.number.value.kind=="integer":
                amounts[row["concept"]]=token.number.value.value
        for rule,statement,target,terms in RULES:
            if statement!="B02":
                continue
            keys={target,*(name for _,name in terms)}
            missing=sorted(keys-amounts.keys())
            outcome,reason="NOT_EVALUATED","MISSING_INDEPENDENT_SUPPORT"
            if not missing:
                if rule not in formulas or any(int(amounts[name])<0 for name in DEDUCTIONS&keys):
                    reason="PRINTED_SIGN_CONVENTION_UNRESOLVED"
                else:
                    outcome,reason=exact_sum(amounts[target],((sign,amounts[name]) for sign,name in terms),FLOW_NUMERIC_PROFILE)
            proof.append(dict(rule=rule,column=column,period=period,outcome=outcome,reason=reason,missing=missing))
    return proof


def flow_cell_binding(source,header,column,column_binding,row,cell,unit,basis,period):
    """Bind one observed cell to the source-specific header, row and note evidence."""
    from finagent.contracts.context import SourcePrecision
    from finagent.contracts.numeric import DecimalValue
    from finagent.flow_policy import bind_flow_roles
    from finagent.table_structure import assertion

    caption=RegionRef.model_validate(header["evidence"]["endpoint"])
    end=date.fromisoformat(header["current_endpoint"])
    if cell.page.source!=source or cell.page!=caption.page:
        raise ContractError("CONTINUATION_CONTEXT_SCOPE")
    binding=column_binding.model_copy(update={"row_id":row["row"].region_id.root})
    binding=bind_annual_period(binding,period,column,caption,end)
    binding=bind_flow_roles(binding,"B02",row,column,cell)
    fields={"precision":SourcePrecision(kind="unknown",display_increment=None,evidence_refs=())}
    proofs=[]
    if unit is not None:
        if unit.page!=cell.page or binding.currency not in (None,"VND") or (
                binding.unit_multiplier is not None and binding.unit_multiplier.value!="1"):
            raise ContractError("CONTINUATION_UNIT_CONFLICT")
        fields.update(currency="VND",unit_multiplier=DecimalValue(value="1",scale=0))
        proofs.extend((assertion("currency","column",unit,"VND"),assertion("unit_multiplier","column",unit,"1")))
    if basis is not None:
        if basis.page.source!=source or binding.basis not in (None,"VAS"):
            raise ContractError("CONTINUATION_BASIS_CONFLICT")
        fields["basis"]="VAS"
        proofs.append(assertion("basis","document",basis,"VAS"))
    return binding.model_copy(update=fields|dict(ambiguities=tuple(f for f in binding.ambiguities if f not in fields or f=="precision"),
        evidence=tuple(dict.fromkeys((*binding.evidence,*proofs)))))


def bound_flow_candidates(source,header,columns,layout_cells,rows,units,basis,verified,targets,pairs,engine_cells):
    """Bind each supported reading to its own row, column and same-revision evidence."""
    period=verified.get("period",{})
    if period.get("status")!="VERIFIED_DOCUMENT_METADATA":
        return []
    supported={row["item"]:row for row in pairs["cells"] if row["supported"]}
    reads={engine:{r["item_id"]:r for r in entry["readings"]} for engine,entry in engine_cells.items() if entry.get("status")=="OK"}
    resolved=[]
    for index,column in enumerate(columns):
        column_binding=next(binding for _,_,binding in layout_cells if binding.column_id==column["column_id"])
        for row in rows:
            key=f"b02-{row['printed_code']}-{index}"
            if key not in supported:
                continue
            cell=row["columns"][index][1]
            binding=flow_cell_binding(source,header,column,column_binding,row,cell,units[index] if units else None,basis,period)
            resolved.append(dict(item=key,code=row["printed_code"],printed_label=row["source_label"],ownership=targets[key],
                context=binding.model_dump(mode="json"),crop_sha256=supported[key]["input_sha256"],
                support={engine:by_id[key] for engine,by_id in reads.items()},
                reporting_variant="as-reported" if column["column_role"]=="current" and basis is not None else None))
    return resolved


def select_heading_pages(windows, goal):
    pages={p["page"]:p for window in windows if window["status"]=="OK" for p in window["pages"]}
    routed=[p for p in pages.values() if (p["route"] in {"SCANNED","HYBRID","AMBIGUOUS"}
            or p.get("composed_navigation_only")) and p["ocr_region_candidates"]]
    direct=[p["page"] for p in routed if p["heading_hints"]==[goal] and not p["contents_heading"]]
    bookmarked={entry["page"] for window in windows for entry in window.get("bookmark_candidates",[]) if entry["kind"]==goal}
    preferred=direct or [p["page"] for p in routed if p["page"] in bookmarked]
    if preferred:
        return (min(preferred),), "VISIBLE_HEADING" if direct else "BOOKMARK_CANDIDATE"
    # Discovery reads a single consecutive raster window, so all chosen crops
    # use one worker job, one attempt and one deadline.
    candidates=sorted(p["page"] for p in routed if not p["heading_hints"])
    if candidates:
        return tuple(page for page in candidates if page<candidates[0]+3), "BOUNDED_HEADER_DISCOVERY"
    return (), "NAVIGATION_UNRESOLVED"


def financial_navigation(question):
    concepts=set()
    for goal in intent_subgoals(question):
        if len(goal.actions)!=1:
            return (), ()
        (tool,target),=goal.actions
        if tool in ("get_statement","search_evidence") and target in FACT_CONCEPTS:
            concepts.add(target)
        elif tool in ("compute_ratios","compute_trend","compare_periods") and (target,"default") in REGISTRY:
            spec=REGISTRY[target,"default"]
            concepts.update(term.lstrip("-").split("@")[0] for term in spec.numerator+spec.denominator)
        else:
            return (), ()
    headings={"B01":"balance_sheet","B02":"income_statement","B03":"cash_flow"}
    return tuple(sorted({headings[FLOW.get(concept,"B01")] for concept in concepts})),tuple(sorted(concepts))


def next_statement_window(windows,goal,ocr_toc=(),*,width=3):
    if not windows:
        return 0,width,"DOCUMENT_START"
    successful=[w for w in windows if w["status"]=="OK"]
    if not successful:
        return None
    size=successful[0]["total_pages"]
    seen={p["page"] for w in successful for p in w["pages"]}
    attempted={w["start"]+1 for w in windows}

    def window(page,reason):
        if not 1<=page<=size or page in seen or page in attempted:
            return None
        count=next((n for n in range(1,width) if page+n in seen or page+n>size),width)
        return page-1,count,reason

    for evidence in successful:
        for row in evidence.get("bookmark_candidates",()):
            if row["kind"]==goal and (target:=window(row["page"],"NATIVE_BOOKMARK")):
                return target
    ranges=tuple(span for w in successful for p in w["pages"] for span in p.get("printed_toc_ranges",()))+tuple(
        span for row in ocr_toc for span in row["ranges"])
    labels=successful[0].get("pdf_labels",())
    counts=Counter(int(label) for label in labels if label is not None)
    for first,last in ranges:
        matches=[i+1 for i,label in enumerate(labels) if label is not None and first<=int(label)<=last
                 and counts[int(label)]==1]
        for page in matches:
            if target:=window(page,"TOC_PDF_LABEL"):
                return target
        if not matches:
            for page in range(max(1,first-1),min(size,last+1)+1):
                if target:=window(page,"TOC_UNCONFIRMED_PAGE_HINT"):
                    return target
    for page in range(1,size+1):
        if target:=window(page,"NEXT_UNREAD_WINDOW"):
            return target
    return None


def navigation_result(report):
    if report.get("blocker")=="AUTHORIZATION_DENIED":
        return dict(status="AUTHORIZATION_DENIED")
    windows=[w for w in report["windows"] if w["status"]=="OK"]
    read={p["page"]:p for w in windows for p in w["pages"]}
    coverage=dict(read_pages=sorted(read),total_pages=windows[0]["total_pages"] if windows else None)
    verified_targets=[target for target in report.get("target_pages",()) if target["statement_match"]]
    if verified_targets:
        closure=any(p["header_state"]=="CANDIDATE" and p["unit_multiplier_candidate"] and not p["missing"]
                    and all(c["lexical_status"]=="NUMERIC" for r in p["mapped"] for c in r["columns"])
                    for p in verified_targets)
        state=report.get("continuation",{}).get("status")
        dependency="SINGLE_READER_CANDIDATE" if closure else "UNRESOLVED"
        if state:
            dependency={"AUTHORIZATION_REQUIRED":"INDEPENDENT_SUPPORT_CANDIDATE","CANDIDATE":"UNRESOLVED",
                        "DELIVERED":"VERIFIED_ADMISSION"}.get(state,state)
        if report.get("blocker"):
            dependency="UNRESOLVED"
        return dict(status="STATEMENT_CANDIDATE_LOCATED",pages=[p["page"] for p in verified_targets],
                    dependency_closure=dependency,admission=report.get("financial_admission",False),**coverage)
    matched=set(report.get("native_heading_matches",()))
    matched.update(row["page"] for row in report.get("ocr_heading_matches",()))
    if matched:
        tables=[table for page in sorted(matched) for table in read[page].get("table_locators",())]
        return dict(status="STATEMENT_CANDIDATE_LOCATED",table_locators=tables,
                    dependency_closure="UNRESOLVED",admission=False,**coverage)
    if any(report.get(key,{}).get("error")=="TIMED_OUT" for key in ("ocr","target_ocr")):
        return dict(status="OCR_TIMEOUT",**coverage)
    if (report.get("navigation_limit") or report.get("ocr_selection",{}).get("status")=="OCR_TIME_RESERVE"
            or report.get("blocker") in (
            "AGENT_DEADLINE","AGENT_BUDGET_EXHAUSTED","PARENT_DEADLINE_EXPIRED") or
            any(w.get("error") in ("TIMED_OUT","DEADLINE_EXCEEDED") for w in report["windows"])):
        return dict(status="BUDGET_EXHAUSTED",**coverage)
    if any(p["route"]=="UNSUPPORTED" for p in read.values()):
        return dict(status="GEOMETRY_UNRESOLVED",**coverage)
    complete=bool(read) and len(read)==coverage["total_pages"] and all(p["route"]=="NATIVE" for p in read.values())
    return dict(status="HEADING_NOT_FOUND_IN_NATIVE_INVENTORY" if complete else "STATEMENT_NOT_LOCATED",**coverage)


def main(argv=None,*,prepared=None,admission=None):
    import p0_appcontainer as ac

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("sha256")
    parser.add_argument("--scope",choices=("consolidated","separate"),required=True)
    parser.add_argument("--entity",required=True)
    objective=parser.add_mutually_exclusive_group()
    objective.add_argument("--goal",choices=tuple(HEADINGS))
    objective.add_argument("--question",help="Select the target statement from existing Agent concepts and operands")
    parser.add_argument("--inspection-ocr",action="store_true",help="Allow one source-bound inspection OCR in Agent recovery")
    parser.add_argument("--progressive",action="store_true",help="Share one deadline and two OCR leases between navigation and target reading")
    parser.add_argument("--continue-cells",action="store_true",help="Use four total OCR leases to read an independently verified cell batch")
    parser.add_argument("--context-checkpoint",nargs=2,action="append",default=[],metavar=("RUN","SHA256"))
    parser.add_argument("--basis-checkpoint",nargs=2,metavar=("RUN","SHA256"))
    args=parser.parse_args(argv)
    goals,dependencies=financial_navigation(args.question) if args.question else ((args.goal or "notes",),())
    if len(goals)!=1:
        print(json.dumps(dict(status="NAVIGATION_UNRESOLVED",heading_targets=goals,dependency_concepts=dependencies)))
        return 1
    args.goal,=goals
    if args.progressive and (not args.inspection_ocr or args.goal=="notes" or not args.question):
        parser.error("progressive inspection needs a financial question and inspection OCR")
    if args.continue_cells and (not args.progressive or args.goal!="income_statement") or (
            args.context_checkpoint and (not args.continue_cells or len(args.context_checkpoint)>4)):
        parser.error("cell continuation needs progressive income navigation and at most four source-bound context checkpoints")
    if (prepared is not None or args.basis_checkpoint) and not args.continue_cells:
        parser.error("basis checkpoints and sealed reuse require cell continuation")
    if admission is not None and (not args.continue_cells or prepared is not None):
        raise ContractError("B02_EXECUTION_SCOPE")
    data=load_source(args.source,args.sha256,8_000_000)
    source=source_for(data,TenantId("public-dev-vn"))
    if admission is not None:
        admission.require(source)
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    report=dict(source=source.model_dump(mode="json"),exact_source=args.source,scope=args.scope,windows=[],
                initial_note_checkpoint=False,financial_admission=False,ocr_calls=0,navigation_goal=args.goal,
                dependency_concepts=dependencies)
    profiles=ExitStack()
    began=time.perf_counter()
    budget=BUDGET.model_copy(update={"max_attempts":CONTINUATION_ATTEMPTS}) if args.continue_cells else BUDGET
    wall=CONTINUATION_WALL_MS if args.continue_cells else PROGRESSIVE_WALL_MS
    try:
        runtime,work,catalog_root=(root/k for k in ("r","w","c"))
        work.mkdir()
        catalog_root.mkdir()
        atomic_write(catalog_root/"manifest.json",json.dumps(dict(gold=False,split="development/regression",
            ocr_scope="public_dev_inspection" if args.inspection_ocr else None,
            records=[dict(sha256=source.sha256)])).encode())
        stage=(ac.stage(runtime,native_only=not args.inspection_ocr,tesseract_only=args.inspection_ocr)
               if admission is None else admission.stage(runtime,root,profiles))
        report["parser_pins"]=[row for row in stage["files"] if row["relative"].endswith(("python.exe","pdfium.dll","native_pdf.py"))]
        path=Path(__file__).with_name("profile_public_native.py")
        if admission is None:
            atomic_write(runtime/path.name,path.read_bytes())
        catalog=SyntheticCatalog(catalog_root)
        if args.inspection_ocr:
            models,ocr_work=root/"m",root/"o"
            models.mkdir()
            ocr_work.mkdir()
            registry,installation,install_pin=install_model(models,"tesseract-vie-eng")
        with profiles:
            active=profiles.enter_context(worker_profile(root,runtime,catalog_root,work,run,"freshcontext",report))
            if args.inspection_ocr:
                ocr_active=profiles.enter_context(worker_profile(root,runtime,catalog_root,ocr_work,run,"context-ocr",
                    report.setdefault("ocr_isolation",{}),models=models))
            if admission is not None:
                admission.prepare(root,run,runtime,profiles,report)
            if args.continue_cells and admission is None:
                if prepared is None:
                    prepared_run=new_run(ROOT,"m7")
                    preparation={}
                    report["paddle_preparation_run"]=prepared_run.relative_to(ROOT).as_posix()
                    profiles.callback(save,prepared_run,"PADDLE_CONTINUATION_RUNTIME.json",preparation)
                    prepared=profiles.enter_context(prepared_paddle(prepared_run,preparation,paddle_only=True))
                checked=time.perf_counter()
                paddle_runtime,paddle_models,_,paddle_lease,paddle_pin,paddle_install=prepared
                paddle_lease.require(paddle_pin)
                report["paddle_runtime_reuse_check_ms"]=(time.perf_counter()-checked)*1000
                report["paddle_runtime_pin"]=paddle_pin
                paddle_work=root/"paddle"
                paddle_work.mkdir()
                paddle_active=profiles.enter_context(worker_profile(root,paddle_runtime,catalog_root,paddle_work,run,
                    "paddle-cells",report.setdefault("paddle_isolation",{}),models=paddle_models))
            key=uuid.uuid4().hex
            deadline=time.monotonic_ns()//1_000_000+(wall if args.progressive else 13000)
            ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="note-"+key,
                semantic_policy="public-native-development",authorizer_ref=AUTHORITY,source_tier="public",
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=deadline if admission is None else
                    min(deadline,admission.context.deadline.monotonic_ms)))
            auth=ControlledAuthorizer()
            ops=("read","review","process","ocr-context") if args.inspection_ocr else ("read","review","process")
            for op in ops:
                auth.grant(ctx,source.source_id.root,op)
            spans=[]
            worker=ac.Workers(work,runtime,active,catalog,root,None,{})
            navigation=args.goal!="notes"
            ledger=RunBudget(ctx,lambda:False,recovery=args.inspection_ocr,reported_ocr=args.progressive) if navigation else None
            if args.progressive:
                report["progressive_budget"]=dict(deadline_ms=ctx.deadline.monotonic_ms,wall_ms=wall,
                                                   ocr_attempts=budget.max_attempts,final_reserve_ms=3_000,retries=0)

            def inspect(current,start,count,reason,*,target=False):
                ledger.check()
                if admission is not None:
                    admission.require(source)
                require_current_authorization(current,source.source_id.root,"read",auth)
                now=time.monotonic_ns()//1_000_000
                reserve=3_000 if args.progressive else 1_800
                deadline=current.deadline.monotonic_ms-reserve
                if args.progressive:
                    deadline=min(deadline-(10_000 if target else 0),now+8_000)
                if deadline-time.monotonic_ns()//1_000_000<1500:
                    report["navigation_limit"]="DEADLINE_RESERVE"
                    return False
                child=current.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",monotonic_ms=deadline)})
                dpi=TARGET_DPI if target else HEADING_DPI if args.inspection_ocr and report["ocr_calls"]==0 else 36
                request=WorkerRequest(source=source,execution=child,budget=BUDGET,
                    limits=NativeLimits(render_dpi=dpi),
                    attempt=AttemptRef(task_id=f"task-{key}-{start}",attempt_id=f"attempt-{key}-{start}",epoch=1,
                        lease_id=f"lease-{key}-{start}",owner_id=current.principal_id.root,source_revision=source.revision_id))
                ledger.debit("physical")
                ledger.debit("total")
                ledger.trace.append(dict(tool="inspect_statement_window",start=start,count=count,goal=args.goal,reason=reason,dpi=dpi))
                native_worker=worker
                if target:
                    target_work=work/"target"
                    target_work.mkdir()
                    native_worker=ac.Workers(target_work,runtime,active,catalog,root,None,{})
                window=run_window(ac,native_worker,auth,request,data,start,count,note_scope=args.scope,statement=args.goal)
                window.pop("note_spans",None)
                report["windows"].append(window)
                if window["status"]!="OK":
                    return False
                report.setdefault("native_heading_matches",[]).extend(p["page"] for p in window["pages"]
                    if p["heading_hints"]==[args.goal] and not p["contents_heading"] and p["route"]=="NATIVE")
                return True

            def ocr_request(current):
                return WorkerRequest(source=source,execution=current,budget=budget,limits=NativeLimits(render_dpi=HEADING_DPI),
                    attempt=AttemptRef(task_id="ocr-page-"+key,attempt_id="ocr-attempt-"+key,epoch=1,
                        lease_id="ocr-lease-"+key,owner_id=current.principal_id.root,source_revision=source.revision_id))

            def read_target(current):
                selected=target_window(report["windows"],report.get("ocr_heading_matches",()),
                                       report.get("ocr_printed_toc_hints",()))
                if selected is None:
                    report["target_status"]="TARGET_WINDOW_UNPROVEN"
                    return
                start,count,reason=selected
                report["target_status"]="TARGET_RENDER_UNAVAILABLE"
                # The OCR lease must inherit the same parent identity and deadline as discovery.
                if report["ocr_calls"]!=1 or not inspect(current,start,count,reason,target=True):
                    return
                window=report["windows"][-1]
                if any(not page["ocr_region_candidates"] for page in window["pages"]):
                    report["target_status"]="TARGET_ROUTE_UNRESOLVED"
                    return
                require_current_authorization(current,source.source_id.root,"ocr-context",auth)
                ledger.check()
                ledger.debit("physical")
                ledger.debit("total")
                ledger.trace.append(dict(tool="read_target_statement",start=start,count=count,dpi=TARGET_DPI))
                rows={}
                for page in window["pages"]:
                    number=page["page"]
                    region=max((RegionRef.model_validate(row) for row in page["ocr_region_candidates"]),
                               key=lambda ref:ref.bbox.width*ref.bbox.height).model_dump(mode="json")
                    rows[number]=dict(sha256=window["inspection_sha256"],rows={f"target-{number}":dict(
                        region=region,context_region=region,geometry_fenced=True,
                        reading_id=f"native-{page['page_id']}")})
                packet=root/"target-checkpoint"
                packet.mkdir()
                entry=report["target_ocr"]={}
                report["ocr_calls"]+=1
                observations(root,runtime,ocr_work,catalog,models,work/"target"/f"window-{start}",
                    ocr_request(current),window,"tesseract-vie-eng",registry,installation,install_pin,ocr_active,
                    auth,start,entry,center_strip=False,cell_report=None,expanded=True,row_context=True,
                    checkpoint_root=packet,target_rows=rows,layout_only=True)
                if entry["status"]!="OK":
                    report["target_status"]=entry.get("error") or "TARGET_OCR_FAILED"
                    return
                require_current_authorization(current,source.source_id.root,"review",auth)
                continuation={}
                report["target_pages"]=target_table_candidates(window,entry,packet,source,args.goal,dependencies,registry,
                    continuation=continuation if args.continue_cells else None)
                hints={tuple(span) for evidence in report.get("ocr_printed_toc_hints",()) for span in evidence["ranges"]}
                report["printed_to_physical"]=[
                    dict(physical=p["page"],footer=p["footer"])
                    for p in report["target_pages"] if p["statement_match"] and p["footer"]
                    and any(first<=p["footer"]["printed"]<=last for first,last in hints)]
                report["target_status"]="TARGET_READ"
                if args.continue_cells and len(continuation)==1:
                    continue_statement(current,window,continuation,entry["dispatch_sha256"])

            def continue_statement(current,window,continuation,pin):
                from run_document_context import note_spans

                page,(header,columns,cells,rows,reading,formulas,units)=next(iter(continuation.items()))
                offset=page-1-window["start"]
                rasters=window["rasters"][offset:offset+1]
                raster=RasterProvenance.model_validate_json(json.dumps(rasters[0]))
                subset=window | dict(pages=window["pages"][offset:offset+1],rasters=rasters)
                targets=continuation_cells(raster,columns,rows,reading,pin)
                proof_report=report["continuation"]={"status":"CANDIDATE", "cells":{}}
                parent_periods=[None]*len(columns)
                proof_report["table_context"]=dict(currency="VND" if units else None,multiplier="1" if units else None,
                    sign_conventions=formulas,policy="REQUIRES_EXACT_SOURCE_APPROVAL")
                if admission is not None:
                    ledger.check()
                    if report["ocr_calls"]+2!=budget.max_attempts:
                        raise ContractError("B02_EXECUTION_OCR_BUDGET")
                    ledger.trace.append(dict(tool="commit_statement_cells",page=page,concepts=dependencies))
                    report["ocr_calls"]+=2
                    try:
                        admission.complete(data,source,entity,current,
                            raster,header,columns,cells,rows,units,formulas,targets[page]["rows"],ledger,proof_report)
                    finally:
                        report["financial_admission"]=proof_report.get("financial_admission",False)
                    return
                retained={}
                tesseract_cells=ocr_work/"cells"
                tesseract_cells.mkdir()
                for engine,run_runtime,run_models,run_work,access,installed in (
                        ("tesseract-vie-eng",runtime,models,tesseract_cells,ocr_active,(registry,installation,install_pin)),
                        ("paddle-mobile",paddle_runtime,paddle_models,paddle_work,paddle_active,paddle_install)):
                    ledger.check()
                    ledger.debit("physical")
                    ledger.debit("total")
                    require_current_authorization(current,source.source_id.root,"ocr-context",auth)
                    attempt=proof_report["cells"][engine]={}
                    if engine=="paddle-mobile":
                        paddle_lease.require(paddle_pin)
                        remaining=ledger.deadline-time.monotonic_ns()//1_000_000-ledger.profile["reserve_ms"]
                        attempt["remaining_before_dispatch_ms"]=remaining
                        if remaining<PADDLE_MIN_REMAINING_MS:
                            attempt.update(status="SKIPPED",error="PADDLE_STARTUP_BUDGET_INSUFFICIENT")
                            break
                    ledger.trace.append(dict(tool="read_statement_cells",engine=engine,page=page,items=len(targets[page]["rows"])))
                    checkpoint=root/("cells-"+engine)
                    checkpoint.mkdir()
                    report["ocr_calls"]+=1
                    retained[engine]=observations(root,run_runtime,run_work,catalog,run_models,work/"target"/f"window-{window['start']}",
                        ocr_request(current),subset,engine,*installed,access,auth,page-1,attempt,center_strip=False,
                        cell_report=None,expanded=True,target_rows=targets,checkpoint_root=checkpoint,
                        verification_reserve_ms=ledger.profile["reserve_ms"],
                        engine_wall_ms=PADDLE_CELL_WALL_MS if engine=="paddle-mobile" else None)
                require_current_authorization(current,source.source_id.root,"review",auth)
                plan=targets[page]["rows"]
                paired=pair_statement_cells(proof_report["cells"],registry.bundle.artifacts,plan.keys())
                proof_report["pair_status"]=paired
                verified={}
                recovered_basis=None
                if (args.context_checkpoint or args.basis_checkpoint) and ledger.deadline-time.monotonic_ns()//1_000_000>5_000:
                    from check_vas_flow import audited_vas_basis
                    from profile_b01_cells import load_run

                    recovery_started=time.perf_counter()
                    if args.context_checkpoint:
                        def notes(_ctx,_field):
                            return note_spans(args.context_checkpoint,source,entity,args.scope)
                        recovery=ScopedContextRecovery(source,entity,args.scope,auth,notes,verify_lookup=notes)
                        verified,_=LocalAgent.recover_context(current,recovery,("period","basis","currency","restatement"),
                                                              entity=entity,scope=args.scope,ledger=ledger)
                    if args.basis_checkpoint:
                        ledger.check()
                        ledger.debit("physical")
                        ledger.debit("total")
                        require_current_authorization(current,source.source_id.root,"review",auth)
                        ledger.trace.append(dict(tool="retrieve_audit_basis",field="basis",source=source.source_id.root))
                        recovered_basis=audited_vas_basis(load_run(*args.basis_checkpoint),source,entity,header["current_year"])
                        require_current_authorization(current,source.source_id.root,"review",auth)
                    proof_report["context"]=verified | {"wall_ms":(time.perf_counter()-recovery_started)*1000}
                    if recovered_basis is not None:
                        proof_report["context"]["audit_basis"]=recovered_basis.model_dump(mode="json")
                    period=verified.get("period",{})
                    if period.get("status")=="VERIFIED_DOCUMENT_METADATA":
                        caption=RegionRef.model_validate(header["evidence"]["endpoint"])
                        endpoint=date.fromisoformat(header["current_endpoint"])
                        proof_report["context"]["columns"]=[bind_annual_period(next(binding for _,_,binding in cells
                            if binding.column_id==col["column_id"]),period,col,caption,endpoint).model_dump(mode="json")
                            for col in columns]
                        parent_periods=[col["period"] for col in proof_report["context"]["columns"]]
                proof_report["bound_candidates"]=bound_flow_candidates(source,header,columns,cells,rows,units,recovered_basis,
                    verified,plan,paired,proof_report["cells"])
                proof_report["checks"]=candidate_b004(rows,retained["tesseract-vie-eng"] or (),paired,formulas,parent_periods)
                if paired["supported"]!=len(plan):
                    proof_report["status"]="INCOMPLETE_INDEPENDENT_SUPPORT"
                elif (not all(parent_periods) or not units or recovered_basis is None
                        or not all(check["outcome"]=="PASS" for check in proof_report["checks"])):
                    proof_report["status"]="DEPENDENCY_CONTEXT_UNRESOLVED"
                else:
                    proof_report["status"]="AUTHORIZATION_REQUIRED"
                proof_report["financial_admission"]=False

            def read(current,_field):
                child=current.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",
                    monotonic_ms=current.deadline.monotonic_ms-1800)})
                request=WorkerRequest(source=source,execution=current,budget=BUDGET,
                    limits=NativeLimits(render_dpi=HEADING_DPI if args.inspection_ocr else 36),
                    attempt=AttemptRef(task_id="task-"+key,attempt_id="attempt-"+key,epoch=1,
                        lease_id="lease-"+key,owner_id=current.principal_id.root,source_revision=source.revision_id))
                request=request.model_copy(update={"execution":child})
                count=2 if args.inspection_ocr else 6
                total=count
                start=0
                for _ in range(2):
                    remaining=child.deadline.monotonic_ms-time.monotonic_ns()//1_000_000
                    if start>=total or remaining<(4000 if args.inspection_ocr else 1500):
                        break
                    window=run_window(ac,worker,auth,request,data,start,min(count,total-start),note_scope=args.scope,
                                      statement=None)
                    notes=window.pop("note_spans",[])
                    report["windows"].append(window|dict(note_span_count=len(notes)))
                    if window["status"]!="OK":
                        break
                    total=window["total_pages"]
                    spans.extend(ContextSpan(n["text"],RegionRef.model_validate(n["region"]),"document",
                        RegionRef.model_validate(n["section"]),n["heading"]) for n in notes)
                    target=next((row["page"] for row in window.get("bookmark_candidates",[])
                                 if row["kind"]==args.goal and row["page"]>count),None)
                    if notes:
                        break
                    if target is not None:
                        start,count=target-1,1
                    elif not args.inspection_ocr:
                        start,count=6,6
                    else:
                        break
                return tuple(spans)

            def read_ocr(current,_field):
                if admission is not None:
                    admission.require(source)
                pages,reason=select_heading_pages(report["windows"],args.goal)
                report["ocr_selection"]=dict(pages=pages,reason=reason,engine="tesseract-vie-eng")
                if not pages:
                    return ()
                if current.deadline.monotonic_ms-time.monotonic_ns()//1_000_000<4500:
                    report["ocr_selection"]["status"]="OCR_TIME_RESERVE"
                    return ()
                start=pages[0]-1
                count=pages[-1]-pages[0]+1
                source_window=next((w for w in report["windows"] if w["status"]=="OK" and
                                    w["start"]<=start and start+count<=w["start"]+w["count"]),None)
                if source_window is None:
                    report["ocr_selection"]["status"]="NAVIGATION_WINDOWS_DISJOINT"
                    return ()
                offset=start-source_window["start"]
                native_parent=work/f"window-{source_window['start']}"
                rasters=source_window.get("rasters") or [source_window["raster"]]
                window=source_window | dict(pages=source_window["pages"][offset:offset+count],
                                            rasters=rasters[offset:offset+count])
                request=ocr_request(current)
                entry=report["ocr"]={}
                if ledger is not None:
                    ledger.check()
                    ledger.debit("physical")
                    ledger.debit("total")
                    ledger.debit("ocr")
                    ledger.trace.append(dict(tool="read_statement_headings",pages=pages,reason=reason))
                report["ocr_calls"]=1
                readings=observations(root,runtime,ocr_work,catalog,models,native_parent,request,
                    window,"tesseract-vie-eng",registry,installation,install_pin,ocr_active,auth,start,entry,
                    center_strip=False,cell_report=None,heading_pages=tuple(page-1 for page in pages),
                    engine_wall_ms=8_000 if args.progressive else None)
                heading="THUYET MINH BAO CAO TAI CHINH "+("HOP NHAT" if args.scope=="consolidated" else "RIENG")
                report["ocr_heading_matches"]=[]
                report["ocr_printed_toc_hints"]=[]
                for observation in readings or ():
                    text=(observation.raw_text or "").strip()
                    header=" ".join(text.splitlines()[:9])
                    page_header=folded(header)
                    kinds=heading_kinds(header)
                    toc="MUC LUC" in page_header or "TABLE OF CONTENTS" in page_header or len(kinds)>1
                    if toc:
                        hints=printed_toc_hints(text.splitlines(),args.goal)
                        if hints:
                            pages_by_label={}
                            for seen in report["windows"]:
                                for page in seen.get("pages",()):
                                    label=page["printed_label"]
                                    if label and label.isascii() and label.isdecimal():
                                        pages_by_label.setdefault(int(label),set()).add(page["page"])
                            candidates=sorted({next(iter(matches)) for first,last in hints
                                for number,matches in pages_by_label.items() if first<=number<=last and len(matches)==1})
                            report["ocr_printed_toc_hints"].append(dict(page=observation.region.page.physical_number,
                                ranges=hints,matching_pdf_page_labels=candidates,physical_identity="UNCONFIRMED",
                                reading_id=observation.reading_id.root))
                    if kinds==[args.goal] and not toc:
                        report["ocr_heading_matches"].append(dict(page=observation.region.page.physical_number,
                            reading_id=observation.reading_id.root,input_sha256=observation.input_sha256))
                    if args.goal=="notes" and not toc and entity in page_header and heading in page_header and len(text)<=4096:
                        spans.append(ContextSpan(text,observation.region,"document"))
                return tuple(spans)

            entity=folded(args.entity)
            recovery=ScopedContextRecovery(source,entity,args.scope,auth,lambda *_:(),native=read,
                                           verify_lookup=lambda *_:tuple(spans),ocr=read_ocr if args.inspection_ocr else None)
            try:
                if navigation:
                    ledger.trace.append(dict(tool="plan_statement_navigation",goal=args.goal,concepts=dependencies))
                    report["trace"]=ledger.trace
                    for op in ("read","review"):
                        require_current_authorization(ctx,source.source_id.root,op,auth)
                    first=next_statement_window((),args.goal,width=2 if args.inspection_ocr else 4)
                    inspect(ctx,*first)
                    jumps=0
                    if args.inspection_ocr and not report.get("native_heading_matches") and report["windows"]:
                        proposed=next_statement_window(report["windows"],args.goal,width=1)
                        if proposed and proposed[2] in ("NATIVE_BOOKMARK","TOC_PDF_LABEL"):
                            jumps+=1
                            inspect(ctx,*proposed)
                    if args.inspection_ocr and not report.get("native_heading_matches") and report["windows"]:
                        require_current_authorization(ctx,source.source_id.root,"ocr-context",auth)
                        read_ocr(ctx,None)
                    if args.progressive and not report.get("native_heading_matches"):
                        read_target(ctx)
                    elif not (report.get("native_heading_matches") or report.get("ocr_heading_matches")):
                        for _ in range(3-jumps):
                            width=1 if ctx.deadline.monotonic_ms-time.monotonic_ns()//1_000_000<5000 else 3
                            target=next_statement_window(report["windows"],args.goal,report.get("ocr_printed_toc_hints",()),width=width)
                            if target is None or not inspect(ctx,*target) or report.get("native_heading_matches"):
                                break
                        else:
                            if next_statement_window(report["windows"],args.goal,report.get("ocr_printed_toc_hints",())):
                                report["navigation_limit"]="NATIVE_WINDOW_CAP"
                    for op in ("read","review"):
                        require_current_authorization(ctx,source.source_id.root,op,auth)
                else:
                    result,trace=LocalAgent.recover_context(ctx,recovery,("period",),entity=entity,scope=args.scope)
                    report.update(result=result,trace=trace)
            finally:
                for op in ops:
                    auth.revoke(ctx,source.source_id.root,op)
                report["grants_revoked"]=True
    except (ContractError,RuntimeError) as error:
        report["blocker"]=error.code if isinstance(error,ContractError) else str(error)
    except (OSError,ValidationError) as error:
        report["blocker"]=type(error).__name__
        report["winerror"]=getattr(error,"winerror",None)
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        report["end_to_end_ms"]=(time.perf_counter()-began)*1000
        if args.goal!="notes":
            report["result"]=navigation_result(report)
        save(run,"FRESH_DOCUMENT_CONTEXT.json",report)
    if args.goal!="notes":
        if args.continue_cells:
            expected="AUTHORIZATION_REQUIRED" if admission is None else "DELIVERED"
            return 0 if report.get("continuation",{}).get("status")==expected and not report.get("blocker") else 1
        return 0 if report["result"]["status"]=="STATEMENT_CANDIDATE_LOCATED" and not report.get("blocker") else 1
    return 0 if report.get("result",{}).get("period",{}).get("status")=="VERIFIED_DOCUMENT_METADATA" else 1


if __name__=="__main__":
    raise SystemExit(main())
