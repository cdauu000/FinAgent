"""Recover context from a new exact DEV PDF through the native inspection broker."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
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


class InterimInspectionAuthority:
    """A live broker grant scoped to one exact revision, runtime and batch objective."""

    def __init__(self,context,authorizer,source,runtime_pin,*,diagnose,decision_sha256,claim_root,window=None):
        from finagent.statements import fingerprint

        self.context,self.authorizer,self.source=context,authorizer,source
        self.deadline=context.deadline
        self.window=window
        self.runtime_pin,self.diagnose=runtime_pin,diagnose
        self.resource="interim-"+fingerprint([source.model_dump(mode="json"),runtime_pin,diagnose,decision_sha256,
                                              window.model_dump(mode="json") if window else None])
        self.claim_root=claim_root

    def require(self,source,runtime_pin,*,diagnose):
        if (source!=self.source or self.context.tenant_id!=source.tenant_id or self.context.source_tier!="public"
                or runtime_pin!=self.runtime_pin or diagnose!=self.diagnose):
            raise ContractError("INTERIM_INSPECTION_SCOPE")
        if not self.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000,clock_id="host-monotonic"):
            raise ContractError("INTERIM_INSPECTION_EXPIRED")
        require_current_authorization(self.context,self.resource,"run-interim-inspection",self.authorizer)

    def claim(self,source,runtime_pin,*,diagnose):
        from finagent.local_store import safe_path

        self.require(source,runtime_pin,diagnose=diagnose)
        if not self.claim_root.is_dir():
            raise ContractError("INTERIM_INSPECTION_CLAIM_BOUNDARY")
        path=safe_path(self.claim_root,self.resource+".json")
        if not atomic_write(path,json.dumps(dict(resource=self.resource,source=source.model_dump(mode="json"),
                runtime_pin=runtime_pin,diagnose=diagnose,claimed=True)).encode()):
            raise ContractError("INTERIM_INSPECTION_ALREADY_CLAIMED")


def target_window(windows,heading_matches,toc_hints,*,adjacent=False):
    headings={match["page"] for match in heading_matches}
    if len(headings)==1:
        return min(headings)-1,1,"OCR_HEADING"
    if len(headings)>1:
        if adjacent and len(headings)==2 and max(headings)-min(headings)==1:
            return min(headings)-1,2,"ADJACENT_CONFIRMED_HEADINGS"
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


def target_table_candidates(window,entry,packet,source,goal,dependencies,registry,*,scope,continuation=None):
    from finagent.b01_evidence import (annual_flow_columns, interim_cash_flow_columns, interim_cash_flow_rows,
                                      link_period_columns, mapped_flow_rows,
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
    parent_rasters={r.page.physical_number:r for r in (RasterProvenance.model_validate_json(json.dumps(row))
                                                       for row in window["rasters"])}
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
            first=next((i for i,line in enumerate(lines) if sum(bool(GROUPED_AMOUNT.fullmatch(w[0].strip())) for w in line)>=2),len(lines))
            header=annual_flow_columns(lines,item.region,first)
            if not header and goal=="cash_flow" and scope=="consolidated":
                interim=interim_cash_flow_columns(lines,item.region,first)
                evidence["interim_binding"]=interim
                if interim["status"]=="INTERIM_COLUMN_CANDIDATES":
                    found=interim_cash_flow_rows(lines,item.region,interim["columns"],raster.transform)
                    unique=Counter(row["concept"] for row in found)
                    numeric=registry.bundle.numeric_profiles[0]
                    reading=next(o for o in response.result.observations if o.item_id==item.item_id)
                    try:
                        parent_raster=parent_rasters[page]
                        if parent_raster.sha256!=parent[page] or parent_raster.page!=raster.page:
                            raise ContractError("DOCUMENT_TARGET_RASTER_SCOPE")
                        required=interim_dependencies(dependencies)[1] if continuation is not None else ("Operating",)
                        planned=interim_recovery_targets(parent_raster,found,reading.reading_id.root,
                                                         response.dispatch_sha256,numeric,required=required)
                        evidence["recovery_plan"]=dict(status="OBSERVATION_TARGETS" if planned else "NO_OWNED_TARGETS",
                                                       items=planned)
                    except ContractError as error:
                        evidence["recovery_plan"]=dict(status="GEOMETRY_BLOCKED",reason=error.code)
                    evidence.update(header_state="CANDIDATE",unit_multiplier_candidate="1",
                        closing_form=interim_closing_form(lines,item.region),
                        missing=sorted(set(dependencies)-{name for name,count in unique.items() if count==1}),
                        mapped=[dict(concept=row["concept"],code=row["printed_code"],source_label=row["source_label"],
                            code_region=row["code_region"].model_dump(mode="json"),row=row["row"].model_dump(mode="json"),
                            columns=[dict(literal_sha256=digest(raw.encode()),region=region.model_dump(mode="json"),
                                period=column["period"],context=interim_cell_context(interim,row,index,region),
                                lexical_status=normalize(raw,role="amount",
                                    locale=LocaleProfile(locale="vi-VN"),profile=numeric).status)
                                for index,((raw,region),column) in enumerate(zip(row["columns"],interim["columns"],strict=True))])
                            for row in found if unique[row["concept"]]==1])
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
    link_interim_continuations(pages)
    return pages


def link_interim_continuations(pages):
    """Link an immediately adjacent, source-bound B03 pair without transferring amounts."""
    prior=None
    for page in pages:
        binding=page.get("interim_binding",{})
        binding.pop("continues_physical_page",None)
        if binding.get("status")!="INTERIM_COLUMN_CANDIDATES":
            prior=None
            continue
        title=RegionRef.model_validate(binding["evidence"]["title"])
        signature=(title.page.source,binding["statement"],binding["scope"],
                   tuple((entry["period"],entry["column_role"],entry["currency"],entry["unit_multiplier"])
                                          for entry in binding["columns"]))
        if title.page.physical_number!=page["page"]:
            raise ContractError("INTERIM_CONTINUATION_PAGE_SCOPE")
        if binding["continuation"] and prior and page["page"]==prior[0]+1 and signature==prior[1]:
            binding["continues_physical_page"]=prior[0]
        prior=(page["page"],signature) if not binding["continuation"] or "continues_physical_page" in binding else None


def interim_cell_context(header,row,index,region):
    from finagent.contracts.context import ContextBinding,FlowPeriod
    from finagent.contracts.numeric import DecimalValue
    from finagent.table_structure import assertion

    column=header["columns"][index]
    title,caption,unit=map(RegionRef.model_validate,(
        header["evidence"]["title"],header["evidence"]["caption"],column["unit"]))
    leaf=RegionRef.model_validate(column["leaf"]) if column["leaf"] else None
    if any(ref.page!=region.page or ref.space!=region.space
           for ref in (title,caption,unit,row["row"],row["code_region"], *((leaf,) if leaf else ()))):
        raise ContractError("INTERIM_CELL_CONTEXT_SCOPE")
    if leaf and leaf.bbox==unit.bbox:
        raise ContractError("INTERIM_LEAF_UNIT_REGION_COLLISION")
    if index and leaf is None:
        raise ContractError("INTERIM_COMPARATIVE_PERIOD_EVIDENCE")
    identifier=region.page.page_id.root
    period=column["period"]
    proofs=(assertion("scope","table",title,"consolidated"),
        assertion("period","table",caption,":".join(header["caption_range"])),
        assertion("currency","column",unit,column["currency"]),
        assertion("unit_multiplier","column",unit,column["unit_multiplier"]),
        assertion("concept","row",row["row"],row["concept"]),
        assertion("column_role","column",unit,"value"))
    if leaf:
        proofs+=(assertion("period","column",leaf,period["start"]+":"+period["end"]),)
    header_path=(caption.region_id.root,)+((leaf.region_id.root,) if leaf else ())
    return ContextBinding(source=region.page.source,document_id=region.page.source.document_id,statement_id="b03-"+identifier,
        table_id="table-"+identifier,subtable_id=None,header_path=header_path,
        row_id=row["row"].region_id.root,column_id=f"col-{identifier}-{index}",row_role="unknown",column_role="value",
        concept=row["concept"],period=FlowPeriod.model_validate_json(json.dumps(period)),scope="consolidated",measure="amount",currency=column["currency"],
        unit_multiplier=DecimalValue(value=column["unit_multiplier"],scale=0),precision=None,basis=None,state="AMBIGUOUS",
        ambiguities=("basis","precision","row_role"),evidence=proofs).model_dump(mode="json")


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


def interim_recovery_targets(raster,rows,reading,pin,numeric,*,required=("Operating",)):
    """Select independent row-20 reads and observed lexical failures within disjoint amount boxes."""
    from math import ceil,floor
    from finagent.contracts.geometry import Box

    def display(box):
        points=[raster.transform.apply(x,y) for x in (box.x0,box.x1) for y in (box.y0,box.y1)]
        return (min(x for x,_ in points),min(y for _,y in points),max(x for x,_ in points),max(y for _,y in points))
    if raster.transform.b!=0 or raster.transform.c!=0:
        raise ContractError("INTERIM_RECOVERY_ROTATION_UNSUPPORTED")
    occupied=[ref for row in rows for _,ref in row["columns"]]
    if (len({r.region_id for r in occupied})!=len(occupied)
            or any(r.page!=raster.page or r.space.space_id!=raster.source_space
                   or not raster.source_coverage.contains(r.bbox) for r in occupied)):
        raise ContractError("INTERIM_RECOVERY_SOURCE_GEOMETRY")
    observed={}
    locale=LocaleProfile(locale="vi-VN")
    for row in rows:
        anchors=(row["row"],row["code_region"])
        if any(ref.page!=raster.page or ref.space.space_id!=raster.source_space for ref in anchors):
            raise ContractError("INTERIM_RECOVERY_ROW_SCOPE")
        first,second=(display(ref.bbox) for _,ref in row["columns"])
        code=display(row["code_region"].bbox)
        if (code[2]>=first[0] or first[2]>=second[0] or
                any(not box[1]<code[3] or not code[1]<box[3] for box in (first,second))):
            raise ContractError("INTERIM_RECOVERY_COLUMN_OWNERSHIP")
        for index,(raw,region) in enumerate(row["columns"]):
            normalized=normalize(raw,role="amount",locale=locale,profile=numeric)
            token=raw.strip()
            reasons=list(normalized.reasons)
            if token.count("(")!=token.count(")") or ("(" in token or ")" in token) and not (
                    token.startswith("(") and token.endswith(")")):
                reasons.append("UNMATCHED_PARENTHESIS")
            if row["concept"] not in required and normalized.status=="NUMERIC" and not reasons:
                continue
            x0,y0,x1,y1=display(region.bbox)
            margin=2 if reasons else 0
            pixels=(floor(x0)-margin,floor(y0)-margin,ceil(x1)+margin,ceil(y1)+margin)
            if not (0<pixels[0]<pixels[2]<raster.width and 0<pixels[1]<pixels[3]<raster.height):
                reasons.append("TOUCHES_RASTER_BOUNDARY")
                crop=None
            else:
                points=[raster.inverse_transform.apply(x,y) for x in (pixels[0],pixels[2]) for y in (pixels[1],pixels[3])]
                bounds=Box(x0=min(x for x,_ in points),y0=min(y for _,y in points),
                           x1=max(x for x,_ in points),y1=max(y for _,y in points))
                if any(r!=region and max(r.bbox.x0,bounds.x0)<min(r.bbox.x1,bounds.x1)
                       and max(r.bbox.y0,bounds.y0)<min(r.bbox.y1,bounds.y1) for r in occupied):
                    raise ContractError("INTERIM_RECOVERY_OVERLAPPING_CELLS")
                crop=region.model_copy(update={"bbox":bounds}).model_dump(mode="json")
            key=f"b03-{row['printed_code']}-{index}"
            if key in observed:
                raise ContractError("INTERIM_RECOVERY_DUPLICATE_CELL")
            observed[key]=dict(concept=row["concept"],role="amount",row=row["row"].region_id.root,column=index,
                previous_reading=reading,source_checkpoint=pin,region=region.model_dump(mode="json"),
                proposed_region=crop,parent_raster_sha256=raster.sha256,pixel_bounds=pixels,
                action="INDEPENDENT_CELL_READ" if crop and not reasons else "VERIFY_GLYPH_COMPLETENESS_THEN_REREAD",
                observed_status=normalized.status,defects=reasons)
    return observed


def interim_dependencies(concepts):
    """Use the B03 equation's affected group, even when a child was requested."""
    if tuple(concepts)!=("Operating",):
        raise ContractError("INTERIM_COMPARISON_SCOPE")
    rule,_,total,terms=next(row for row in EQUATIONS if row[0]=="B008.net")
    return rule,(total,*(concept for _,concept in terms))


def interim_closing_form(lines,table):
    from finagent.context_recovery import observed_metadata
    from finagent.table_structure import line_region

    formulas=[]
    for index,line in enumerate(lines):
        text=" ".join(word[0] for word in line)
        if "70" not in text or not any(word in text for word in ("+","-")):
            continue
        region=line_region(table,[word[1] for word in line],f"interim-closing-{index}")
        span=ContextSpan(text,region,"statement",heading="BAO CAO LUU CHUYEN TIEN TE")
        observed=observed_metadata("closing_cash_formula",span,"consolidated")
        if observed and observed[0]=="70":
            formulas.append(dict(terms=observed[1],region=region.model_dump(mode="json")))
    return formulas


def interim_batch(pages,window,concepts,*,diagnose=False):
    """Bind a two-reader batch to a single fresh layout and its composed window."""
    from finagent.statements import fingerprint

    rule,required=interim_dependencies(concepts)
    target_rows={}
    pending=[]
    blocked=[]
    seen=Counter()
    by_page={r.page.physical_number:r for r in (RasterProvenance.model_validate_json(json.dumps(row))
                                               for row in window["rasters"])}
    for page in pages:
        header=page.get("interim_binding",{})
        if header.get("status")!="INTERIM_COLUMN_CANDIDATES" or (
                header["continuation"] and "continues_physical_page" not in header):
            continue
        raster=by_page.get(page["page"])
        if raster is None:
            raise ContractError("INTERIM_BATCH_RASTER")
        rows={}
        for key,target in page["recovery_plan"].get("items",{}).items():
            concept=target["concept"]
            wanted=(concept in ("InventoryAndBiologicalAssetsMovement","PayablesAndOtherLiabilitiesMovement")
                    and bool(target["defects"])) if diagnose else concept in required
            if not wanted:
                continue
            seen[key]+=1
            if target["proposed_region"] is None:
                blocked.append(key)
                continue
            crop=RegionRef.model_validate(target["proposed_region"])
            logical=RegionRef.model_validate(target["region"])
            if (target["parent_raster_sha256"]!=raster.sha256
                    or crop.page!=raster.page or logical.page!=raster.page or crop.space!=logical.space
                    or crop.space.space_id!=raster.source_space or not crop.bbox.contains(logical.bbox)
                    or not raster.source_coverage.contains(crop.bbox)):
                raise ContractError("INTERIM_BATCH_RASTER")
            column=header["columns"][target["column"]]
            rows[key]=dict(region=target["proposed_region"],context_region=target["region"],geometry_fenced=True,
                           row=target["row"],column=column["column_role"],reading_id=target["previous_reading"],
                           parent_raster_sha256=raster.sha256,verify_ink_border=bool(target["defects"]))
            pending.append(dict(item=key,concept=concept,period=column["period"],action=target["action"],
                                defects=target["defects"]))
        if rows:
            target_rows[page["page"]]=rows
    available=Counter((item["concept"],item["period"]["fiscal_year"]) for item in pending)
    periods=next((tuple(c["period"] for c in p["interim_binding"]["columns"]) for p in pages
                  if p.get("interim_binding",{}).get("status")=="INTERIM_COLUMN_CANDIDATES"
                  and not p["interim_binding"]["continuation"]),())
    missing=[dict(concept=concept,period=period) for concept in required for period in periods
             if available[concept,period["fiscal_year"]]!=1] if not diagnose else []
    status=("AMBIGUOUS_ITEM_OWNERSHIP" if any(n>1 for n in seen.values()) else
            "GEOMETRY_BLOCKED" if blocked else "MISSING_RULE_OPERANDS" if not diagnose and (missing or len(periods)!=2) else
            "NO_OBSERVED_DEFECT" if not target_rows else "READY_FOR_INDEPENDENT_SUPPORT")
    pin=fingerprint([window["inspection_sha256"],pending,target_rows])
    plan={number:dict(sha256=pin,rows=rows) for number,rows in target_rows.items()}
    closing=[form for page in pages for form in page.get("closing_form",())]
    evidence=dict(status=status,objective="glyph_recovery" if diagnose else "financial_evidence",
                  rule=rule,required=required,missing=missing,geometry_blocked=blocked,items=pending,
                  other_rules={"B008.close":dict(status="EXACT_FORM_AND_IMPACT_REVIEW_REQUIRED",observed_forms=closing),
                      "C001":dict(status="EXACT_B01_PAIR_AND_IMPACT_REVIEW_REQUIRED",required=[
                          dict(statement="B01",concept="Cash",as_of=p["end"],fiscal_year=p["fiscal_year"]) for p in periods])})
    return plan,evidence


def pair_statement_cells(attempts,artifacts,expected):
    left,right=(attempts.get(engine,{}) for engine in ("tesseract-vie-eng","paddle-mobile"))
    if any(attempt.get("status")!="OK" or attempt["worker"]["active_processes"]!=0
           or not attempt["permit_revoked"] for attempt in (left,right)):
        return dict(supported=0,cells=[],error="OCR_READER_UNAVAILABLE",partial=[dict(item=key,
            outcome="MISSING_INDEPENDENT_SUPPORT",reader_status=[a.get("status","NOT_DISPATCHED") for a in (left,right)])
            for key in sorted(expected)])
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
                          outcome=("SUPPORTED" if relation=="DISTINCT_LINEAGE_METADATA" and same else
                                   "READING_CONFLICT" if all(n["status"]=="NUMERIC" for n in numbers) and not same else
                                   "INDEPENDENT_SUPPORT_UNRESOLVED"),
                          supported=relation=="DISTINCT_LINEAGE_METADATA" and same))
    return dict(supported=sum(row["supported"] for row in cells),cells=cells)


def consume_interim_batch(entry,checkpoint,page,source,registry,targets,parent_pin):
    """Consume the immutable dispatch and response through the same checkpoint format."""
    from finagent.evidence_cells import lexical_comparison

    files=set(entry["inspection_checkpoint"])
    required={"dispatch","response","registry"}
    if not required<=files<=required|{"layout","symbols"} or entry["worker"]["active_processes"]!=0:
        raise ContractError("INTERIM_CELL_CHECKPOINT_SCOPE")
    raw=checkpoint_bytes(dict(ocr=entry,page=page),checkpoint,files)
    dispatch=OcrInspectionDispatch.model_validate_json(raw["dispatch"])
    response=OcrWorkerResponse.model_validate_json(raw["response"])
    task=dispatch.task
    expected={key:target for binding in targets.values() for key,target in binding["rows"].items()}
    if (task.source!=source or task.parent_result_sha256!=parent_pin or task.kind!="cell"
            or response.dispatch_sha256!=entry["dispatch_sha256"] or response.dispatch_sha256!=digest(raw["dispatch"])
            or response.attempt!=task.attempt or response.status!="OK" or response.result is None
            or dispatch.registry_sha256!=registry.content_sha256 or raw["registry"]!=registry.model_dump_json().encode()
            or len(task.items)!=len(expected) or {item.item_id.root for item in task.items}!=set(expected)):
        raise ContractError("INTERIM_CELL_CHECKPOINT_SCOPE")
    validate_batch_result(task,response.result)
    registry.bundle.validate_observation_refs(task,response.result)
    for item in task.items:
        target=expected[item.item_id.root]
        region,logical=map(RegionRef.model_validate,(target["region"],target["context_region"]))
        if (item.input_raster.parent_raster_hash!=target["parent_raster_sha256"] or item.region.page!=region.page
                or item.region.space!=region.space or item.region.region_id!=region.region_id
                or not item.region.bbox.contains(logical.bbox)):
            raise ContractError("INTERIM_CELL_CHECKPOINT_GEOMETRY")
    entry["cell_verification"]=[dict(item_id=o.item_id.root,input_sha256=o.input_sha256,
        row=expected[o.item_id.root]["row"],column=expected[o.item_id.root]["column"],geometry=o.region.model_dump(mode="json"),
        source_candidate=expected[o.item_id.root]["reading_id"],
        literal=lexical_comparison(o,registry.bundle.numeric_profiles[0])) for o in response.result.observations]
    entry["committed_items"]=[item.model_dump(mode="json") for item in task.items]
    entry["readings"]=[o.model_dump(mode="json") for o in response.result.observations]
    entry["response_sha256"]=digest(raw["response"])
    entry["committed_checkpoint_consumed"]=True
    return response.result.observations


def interim_net_checks(plan,pairs,observations):
    from finagent.financial_validation import exact_sum
    from finagent.flow_policy import FLOW_NUMERIC_PROFILE

    rule,_,total,terms=next(row for row in EQUATIONS if row[0]==plan["rule"])
    supported={p["item"] for p in pairs["cells"] if p["supported"]}
    readings={o.item_id.root:o for o in observations if o.item_id.root in supported}
    periods={row["period"]["fiscal_year"]:row["period"] for row in plan["items"]}
    results=[]
    for year,period in sorted(periods.items()):
        amounts={}
        for item in plan["items"]:
            if item["period"]!=period or item["item"] not in readings:
                continue
            token=normalize(readings[item["item"]].raw_text,role="amount",locale=LocaleProfile(locale="vi-VN"),
                            profile=FLOW_NUMERIC_PROFILE)
            if token.status=="NUMERIC" and token.number.value.kind=="integer":
                amounts[item["concept"]]=token.number.value.value
        missing=sorted(set(plan["required"])-amounts.keys())
        outcome,reason=("NOT_EVALUATED","MISSING_INDEPENDENT_SUPPORT") if missing else exact_sum(
            amounts[total],((sign,amounts[key]) for sign,key in terms),FLOW_NUMERIC_PROFILE)
        results.append(dict(rule=rule,period=period,outcome=outcome,reason=reason,missing=missing))
    return results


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


def plan_b004_recovery(rows,formulas):
    """Choose affected rule dependencies from the current readings only."""
    from finagent.financial_validation import exact_sum
    from finagent.flow_policy import DEDUCTIONS,FLOW_NUMERIC_PROFILE,RULES

    locale=LocaleProfile(locale="vi-VN")
    diagnostics=[]
    selected=set()
    readings={}
    for index in range(2):
        amounts={}
        for row in rows:
            raw,region=row["columns"][index]
            token=normalize(raw,role="amount",locale=locale,profile=FLOW_NUMERIC_PROFILE)
            key=f"b02-{row['printed_code']}-{index}"
            value=token.number.value.value if token.status=="NUMERIC" and token.number.value.kind=="integer" else None
            readings[key]=dict(raw=raw,normalized=value,status=token.status,region=region.model_dump(mode="json"))
            if value is not None:
                amounts[row["concept"]]=value
        for rule,statement,target,terms in RULES:
            if statement!="B02":
                continue
            keys={target,*(concept for _,concept in terms)}
            missing=sorted(keys-amounts.keys())
            if rule not in formulas:
                verdict,reason="NOT_EVALUATED","PRINTED_SIGN_CONVENTION_UNRESOLVED"
            elif missing:
                verdict,reason="NOT_EVALUATED","MISSING_OR_UNREADABLE_OPERAND"
            elif any(int(amounts[key])<0 for key in keys&DEDUCTIONS):
                verdict,reason="NOT_EVALUATED","PRINTED_SIGN_CONVENTION_CONFLICT"
            else:
                verdict,reason=exact_sum(amounts[target],((sign,amounts[key]) for sign,key in terms),FLOW_NUMERIC_PROFILE)
            if verdict=="FAIL" or reason in ("MISSING_OR_UNREADABLE_OPERAND","PRINTED_SIGN_CONVENTION_CONFLICT"):
                # The rule identifies suspect observations. It cannot supply a fact.
                selected.update(f"b02-{row['printed_code']}-{index}" for row in rows if row["concept"] in keys)
            diagnostics.append(dict(rule=rule,column=index,verdict=verdict,reason=reason,missing=missing))
    return selected,diagnostics,readings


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


def select_heading_pages(windows, goal, *, latest=False):
    if latest:
        windows=windows[-1:]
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
    from finagent.agent_tools import b02_comparison_intent,financial_change_objectives

    comparisons,_=b02_comparison_intent(question)
    if comparisons==(("compare_periods","Operating"),) or (
            len(objectives:=financial_change_objectives(question))==1 and objectives[0][:2]==("compare_periods","Operating")):
        return ("cash_flow",),("Operating",)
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


def ranked_navigation_pages(inventory,goal,*,toc_hints=(),excluded=()):
    """Rank navigation hints without accepting them as statement evidence."""
    labels=inventory["pdf_labels"]
    counts=Counter(label for label in labels if label is not None)
    score={}
    def offer(page,points,why):
        if page not in excluded and (page not in score or points>score[page]["score"]):
            score[page]=dict(page=page,score=points,reason=why)
    for match in inventory["bookmark_candidates"]:
        if match["kind"]==goal:
            offer(match["page"],100,"NATIVE_BOOKMARK")
    for page in inventory["inventory"]:
        if page["heading_hints"]==[goal] and not page["contents_hint"]:
            offer(page["page"],80 if page["early_headings"]==[goal] else 55,"UNVERIFIED_TEXT_HEADING")
        elif page.get("compact_headings")==[goal] and not page["contents_hint"]:
            offer(page["page"],50,"UNVERIFIED_COMPACT_TEXT_HEADING")
    ranges=list(toc_hints)
    ranges.extend(span for page in inventory["inventory"] for span in page["toc_hints"].get(goal,()))
    for first,last in ranges:
        for page,label in enumerate(labels,start=1):
            if label is not None and counts[label]==1 and first<=int(label)<=last:
                offer(page,70,"TOC_UNIQUE_PDF_LABEL")
        if not any(label is not None and counts[label]==1 and first<=int(label)<=last for label in labels):
            for page in range(max(1,first),min(last,inventory["total_pages"],first+2)+1):
                offer(page,45,"TOC_PRINTED_HINT")
    return sorted(score.values(),key=lambda row:(-row["score"],row["page"]))


def rank_layout_pages(inventory,goal,*,toc_hints=(),excluded=()):
    hints={row["page"]:row for row in ranked_navigation_pages(inventory,goal,toc_hints=toc_hints,excluded=excluded)}
    rows=inventory["inventory"]
    numeric=[row.get("numeric_chars",0)/max(1,row.get("text_chars",0)) for row in rows]
    ranked=[]
    for index,row in enumerate(rows):
        page=row["page"]
        if page in excluded:
            continue
        hint=hints.get(page,{})
        roles=row["lexical_roles"]
        thumb=row["thumbnail"]
        density=thumb["ink"]/thumb["pixels"]
        prior=numeric[max(0,index-2):index+1]
        after=numeric[index+1:index+4]
        # Look for a sustained transition from number-dense statements to notes.
        # A hidden text layer can propose this boundary, but cannot verify it.
        boundary=35 if (goal=="cash_flow" and len(prior)==len(after)==3 and
                        all(d>=.18 for d in prior) and all(0<d<.11 for d in after)) else 0
        features=dict(heading_or_toc=hint.get("score",0),financial_terms=20*roles.get(goal,0),
                      column_layout=min(thumb["paired_rows"],24),statement_to_notes=boundary,
                      low_ink=-12 if density<.012 else 0,
                      audit=-35*min(1,roles["audit"]),notes=-18*min(1,roles["notes"]),
                      other_statement=-10*max((roles[name] for name in HEADINGS if name not in (goal,"notes")),default=0))
        score=sum(features.values())
        ranked.append(dict(page=page,score=score,features=features,reason=hint.get("reason","PAGE_LAYOUT") if score>0
                           else "NO_POSITIVE_CUES",rotation=row["rotation"]))
    return sorted(ranked,key=lambda item:(-item["score"],item["page"]))


def layout_window(ranked,total,attempted):
    if not ranked or ranked[0]["score"]<=0:
        return None
    page=ranked[0]["page"]
    # Include adjacent headings or a short continuation within the existing batch of three.
    available=set(range(max(1,page-1),min(total,page+1)+1))-set(attempted)
    start=page-1 if page-1 in available else page
    return start,page-start+1+int(page+1 in available)


def phase_breakdown(events,total_ms):
    boundaries=sorted({0.0,total_ms,*(value for e in events for value in (e["start_ms"],e["end_ms"]))})
    timeline=[]
    for start,end in zip(boundaries,boundaries[1:]):
        covering=[e for e in events if e["start_ms"]<=start and end<=e["end_ms"]]
        stage=min(covering,key=lambda e:e["end_ms"]-e["start_ms"])["stage"] if covering else "orchestration"
        if timeline and timeline[-1]["stage"]==stage:
            timeline[-1]["end_ms"]=end
        else:
            timeline.append(dict(stage=stage,start_ms=start,end_ms=end))
    return timeline


def navigation_result(report):
    if report.get("blocker")=="AUTHORIZATION_DENIED":
        return dict(status="AUTHORIZATION_DENIED")
    if report.get("blocker") in ("APP_CONTAINER_PROFILE_CREATE","APP_CONTAINER_STORAGE_UNVERIFIED",
                                 "APP_CONTAINER_PREFLIGHT_CLEANUP"):
        return dict(status="RUNTIME_UNAVAILABLE",stage="APP_CONTAINER_PROFILE",reason=report["blocker"])
    windows=[w for w in report["windows"] if w["status"]=="OK"]
    read={p["page"]:p for w in windows for p in w["pages"]}
    coverage=dict(read_pages=sorted(read),total_pages=windows[0]["total_pages"] if windows
                  else report.get("coarse_inventory",{}).get("total_pages"))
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
        return dict(status="STATEMENT_CANDIDATE_LOCATED",pages=sorted(matched),table_locators=tables,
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


def main(argv=None,*,prepared=None,admission=None,interim_authority=None):
    import p0_appcontainer as ac

    entered=time.perf_counter()
    events=[]
    @contextmanager
    def phase(name):
        start=time.perf_counter()
        try:
            yield
        finally:
            events.append(dict(stage=name,start_ms=(start-entered)*1000,end_ms=(time.perf_counter()-entered)*1000))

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
    parser.add_argument("--coarse-to-fine",action="store_true",help="Rank bounded native cues before visual inspection")
    parser.add_argument("--layout-navigation",action="store_true",help="Use bounded thumbnail and text cues with coarse-to-fine")
    parser.add_argument("--continue-cells",action="store_true",help="Use four total OCR leases to read an independently verified cell batch")
    parser.add_argument("--diagnose-cell-recovery",action="store_true",help="Read only the observed B004 dependency closure that needs recovery")
    parser.add_argument("--context-checkpoint",nargs=2,action="append",default=[],metavar=("RUN","SHA256"))
    parser.add_argument("--interim-notes",nargs=2,metavar=("RUN","SHA256"),
                        help="Allow source-bound note retrieval after an interim cash-flow inspection")
    parser.add_argument("--basis-checkpoint",nargs=2,metavar=("RUN","SHA256"))
    args=parser.parse_args(argv)
    goals,dependencies=financial_navigation(args.question) if args.question else ((args.goal or "notes",),())
    if len(goals)!=1:
        print(json.dumps(dict(status="NAVIGATION_UNRESOLVED",heading_targets=goals,dependency_concepts=dependencies)))
        return 1
    args.goal,=goals
    if args.progressive and (not args.inspection_ocr or args.goal=="notes" or not args.question):
        parser.error("progressive inspection needs a financial question and inspection OCR")
    if args.coarse_to_fine and (not args.progressive or args.continue_cells or admission is not None):
        parser.error("coarse-to-fine is scoped to progressive document inspection")
    if args.layout_navigation and not args.coarse_to_fine:
        parser.error("layout navigation requires coarse-to-fine")
    if args.diagnose_cell_recovery and (not args.continue_cells or admission is not None):
        parser.error("cell recovery diagnosis is observation-only and requires cell continuation")
    if args.interim_notes and (not args.coarse_to_fine or args.goal!="cash_flow" or args.scope!="consolidated"):
        parser.error("interim notes require consolidated cash-flow navigation")
    interim=args.continue_cells and args.goal=="cash_flow"
    if args.continue_cells and (not args.progressive or args.goal not in ("income_statement","cash_flow")) or (
            args.context_checkpoint and (not args.continue_cells or len(args.context_checkpoint)>4)):
        parser.error("cell continuation needs progressive statement navigation and at most four source-bound context checkpoints")
    if interim and (not isinstance(interim_authority,InterimInspectionAuthority) or prepared is None
                    or admission is not None or args.scope!="consolidated"
                    or args.context_checkpoint or args.basis_checkpoint):
        raise ContractError("INTERIM_INSPECTION_AUTHORITY_REQUIRED")
    if (prepared is not None or args.basis_checkpoint) and not args.continue_cells:
        parser.error("basis checkpoints and sealed reuse require cell continuation")
    if admission is not None and (not args.continue_cells or prepared is not None):
        raise ContractError("B02_EXECUTION_SCOPE")
    if interim:
        _,_,stage,lease,pin,_=prepared
        if "interim_tesseract" not in stage:
            raise ContractError("INTERIM_SEALED_DUAL_RUNTIME_REQUIRED")
        lease.require(pin)
        interim_authority.require(interim_authority.source,pin,diagnose=args.diagnose_cell_recovery)
        if args.sha256!=interim_authority.source.sha256:
            raise ContractError("INTERIM_INSPECTION_SCOPE")
    with phase("source_identity"):
        data=load_source(args.source,args.sha256,8_000_000)
        source=source_for(data,TenantId("public-dev-vn"))
    if admission is not None:
        admission.require(source)
    if interim:
        interim_authority.require(source,pin,diagnose=args.diagnose_cell_recovery)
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
    def profile_exit_finished():
        if "inspection_finished_ms" in report:
            events.append(dict(stage="appcontainer_profile_teardown",start_ms=report["inspection_finished_ms"],
                               end_ms=(time.perf_counter()-entered)*1000))
    profiles.callback(profile_exit_finished)
    began=time.perf_counter()
    budget=BUDGET.model_copy(update={"max_attempts":CONTINUATION_ATTEMPTS}) if args.continue_cells else BUDGET
    wall=CONTINUATION_WALL_MS if args.continue_cells else PROGRESSIVE_WALL_MS
    try:
        with phase("appcontainer_profile_preflight"):
            ac.profile_preflight(run,report)
        runtime,work,catalog_root=(root/k for k in ("r","w","c"))
        shared=getattr(admission,"shared_runtime",None)
        if interim:
            runtime,models,_,_,_,_=prepared
        elif shared is not None:
            runtime=shared[0]
        work.mkdir()
        catalog_root.mkdir()
        atomic_write(catalog_root/"manifest.json",json.dumps(dict(gold=False,split="development/regression",
            ocr_scope="public_dev_inspection" if args.inspection_ocr else None,
            records=[dict(sha256=source.sha256)])).encode())
        stage_timings={}
        with phase("runtime_staging_and_verification"):
            if interim:
                stage=prepared[2]
                report["sealed_runtime_pin"]=prepared[4]
                report["parser_pins"]=stage["interim_native_pins"]
            else:
                stage=(ac.stage(runtime,native_only=not args.inspection_ocr,tesseract_only=args.inspection_ocr,
                                phase_ms=stage_timings,verify_reopened=True)
                       if admission is None else admission.stage(runtime,root,profiles))
                report["runtime_staging_phases_ms"]=stage_timings
                report["runtime_staging_files"]=len(stage["files"])
                report["runtime_staging_bytes"]=sum(row["bytes"] for row in stage["files"])
                report["parser_pins"]=[row for row in stage["files"] if row["relative"].endswith(
                    ("python.exe","pdfium.dll","native_pdf.py"))]
        path=Path(__file__).with_name("profile_public_native.py")
        if admission is None and not interim:
            atomic_write(runtime/path.name,path.read_bytes())
        catalog=SyntheticCatalog(catalog_root)
        if args.inspection_ocr:
            ocr_work=root/"o"
            ocr_work.mkdir()
            with phase("model_installation_and_verification"):
                if interim:
                    registry,installation,install_pin=prepared[2]["interim_tesseract"]
                else:
                    models=root/"m"
                    models.mkdir()
                    registry,installation,install_pin=install_model(models,"tesseract-vie-eng")
        with profiles:
            with phase("appcontainer_and_broker_setup"):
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
            if interim:
                paddle_lease.require(paddle_pin)
                interim_authority.claim(source,paddle_pin,diagnose=args.diagnose_cell_recovery)
                report["execution_claim_consumed"]=True
            key=uuid.uuid4().hex
            deadline=time.monotonic_ns()//1_000_000+(wall if args.progressive else 13000)
            ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",request_id="note-"+key,
                semantic_policy="public-native-development",authorizer_ref=AUTHORITY,source_tier="public",
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=deadline if admission is None else
                    min(deadline,admission.context.deadline.monotonic_ms)))
            if interim:
                ctx=interim_authority.context.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",
                    monotonic_ms=min(ctx.deadline.monotonic_ms,interim_authority.deadline.monotonic_ms))})
            auth=ControlledAuthorizer()
            report["inspection_started_ms"]=(time.perf_counter()-entered)*1000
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

            def inspect(current,start,count,reason,*,target=False,layout=False):
                ledger.check()
                if admission is not None:
                    admission.require(source)
                if interim:
                    interim_authority.require(source,prepared[4],diagnose=args.diagnose_cell_recovery)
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
                dpi=TARGET_DPI if target else HEADING_DPI if args.inspection_ocr and (
                    report["ocr_calls"]==0 or args.coarse_to_fine) else 36
                identity=f"{key}-{start}"+("-layout" if layout else "")
                request=WorkerRequest(source=source,execution=child,budget=BUDGET,
                    limits=NativeLimits(render_dpi=dpi),
                    attempt=AttemptRef(task_id=f"task-{identity}",attempt_id=f"attempt-{identity}",epoch=1,
                        lease_id=f"lease-{identity}",owner_id=current.principal_id.root,source_revision=source.revision_id))
                ledger.debit("physical")
                ledger.debit("total")
                ledger.trace.append(dict(tool="inspect_statement_window",start=start,count=count,goal=args.goal,reason=reason,dpi=dpi))
                native_worker=worker
                if target:
                    target_work=work/"target"
                    target_work.mkdir()
                    native_worker=ac.Workers(target_work,runtime,active,catalog,root,None,{})
                with phase("native_window" if count else "metadata_inventory"):
                    window=run_window(ac,native_worker,auth,request,data,start,count,note_scope=args.scope,
                                      statement=args.goal,layout=(args.layout_navigation or layout) and count==0)
                if count==0:
                    report["layout_fallback_inventory" if layout else "coarse_inventory"]=window
                    return window["status"]=="OK"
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
                fixed=interim_authority.window if interim else None
                selected=(fixed.start,fixed.count,"APPROVED_SOURCE_WINDOW") if fixed else target_window(
                                       report["windows"],report.get("ocr_heading_matches",()),
                                       report.get("ocr_printed_toc_hints",()),adjacent=args.layout_navigation or interim)
                if selected is None:
                    report["target_status"]="TARGET_WINDOW_UNPROVEN"
                    return
                start,count,reason=selected
                if interim and not fixed:
                    count=min(2,report["windows"][-1]["total_pages"]-start)
                report["target_status"]="TARGET_RENDER_UNAVAILABLE"
                # The OCR lease must inherit the same parent identity and deadline as discovery.
                if report["ocr_calls"]!=(0 if fixed else 1) or not inspect(current,start,count,reason,target=True):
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
                report["target_pages"]=target_table_candidates(window,entry,packet,source,args.goal,dependencies,registry,scope=args.scope,
                    continuation=continuation if args.continue_cells else None)
                if any(page["statement_match"] for page in report["target_pages"]):
                    report.setdefault("remaining_after_localization_ms",max(0,current.deadline.monotonic_ms-ledger.now()))
                hints={tuple(span) for evidence in report.get("ocr_printed_toc_hints",()) for span in evidence["ranges"]}
                report["printed_to_physical"]=[
                    dict(physical=p["page"],footer=p["footer"])
                    for p in report["target_pages"] if p["statement_match"] and p["footer"]
                    and any(first<=p["footer"]["printed"]<=last for first,last in hints)]
                report["target_status"]="TARGET_READ"
                if args.interim_notes:
                    recover_interim_notes(current)
                if interim:
                    continue_interim(current,window)
                elif args.continue_cells and len(continuation)==1:
                    continue_statement(current,window,continuation,entry["dispatch_sha256"])

            def recover_interim_notes(current):
                from profile_b01_cells import load_run
                from profile_narrative_topics import passages
                from finagent.evidence_retrieval import bm25,fuse_ranks

                bindings=[p for p in report["target_pages"] if p.get("interim_binding")]
                if not bindings:
                    return
                concepts={r["concept"] for p in bindings for r in p["mapped"]
                          if all(c["lexical_status"]=="NUMERIC" for c in r["columns"])}
                dependency={"Operating":"luu chuyen tien thuan tu hoat dong kinh doanh",
                    "ProfitBeforeTax":"loi nhuan truoc thue",
                    "Depreciation":"khau hao va dieu chinh phi tien te",
                    "InventoryMovement":"bien dong hang ton kho va tai san sinh hoc",
                    "OperatingReceivablesMovement":"bien dong cac khoan phai thu",
                    "OperatingPayablesMovement":"bien dong cac khoan phai tra"}
                missing={key:term for key,term in dependency.items() if key not in concepts}
                fields=("period","basis","restatement")
                ledger.trace.append(dict(tool="select_interim_context_dependencies",fields=fields,missing=tuple(missing),
                                         financial_movement="UNVERIFIED"))
                pin=args.interim_notes
                notes=load_run(*pin)
                if notes["source"]!=source.model_dump(mode="json") or not all(notes.get(flag) for flag in (
                        "source_grants_revoked","attempt_removed")) or notes.get("financial_admission"):
                    raise ContractError("INTERIM_NOTE_CHECKPOINT_SCOPE")
                documents=passages(notes,source,profile_pin=pin[1],notes_only=True)
                def lookup(_context,_field):
                    return tuple(ContextSpan(row["original"],RegionRef.model_validate(row["region"]),"document") for row in documents)
                recovery=ScopedContextRecovery(source,entity,args.scope,auth,lambda *_:(),expand=lookup,verify_lookup=lookup)
                try:
                    verified,_=LocalAgent.recover_context(current,recovery,fields,entity=entity,scope=args.scope,ledger=ledger)
                    require_current_authorization(current,source.source_id.root,"review",auth)
                    leads={}
                    for key,term in missing.items():
                        ledger.check()
                        ranked=fuse_ranks(bm25(documents,term),bm25(documents,term,fold_accents=True))[:2]
                        leads[key]=[dict(page=row["page"],region=row["region"],sha256=row["text_sha256"]) for row in ranked]
                    report["interim_context_recovery"]=dict(notes_checkpoint=pin,metadata=verified,
                        searched_pages=sorted({row["page"] for row in documents}),dependency_candidates=leads,
                        status="OBSERVATION_ONLY_MOVEMENT_UNVERIFIED")
                except ContractError as error:
                    if error.code not in ("AGENT_DEADLINE","AGENT_BUDGET_EXHAUSTED"):
                        raise
                    report["interim_context_recovery"]=dict(status="BOUNDED_SEARCH_INCOMPLETE",reason=error.code)

            def read_cell_batch(current,window,subset,targets,proof_report):
                page=min(targets)
                retained={}
                require_current_authorization(current,source.source_id.root,"review",auth)
                tesseract_cells=ocr_work/"cells"
                tesseract_cells.mkdir()
                for engine,run_runtime,run_models,run_work,access,installed in (
                        ("tesseract-vie-eng",runtime,models,tesseract_cells,ocr_active,(registry,installation,install_pin)),
                        ("paddle-mobile",paddle_runtime,paddle_models,paddle_work,paddle_active,paddle_install)):
                    ledger.check()
                    if interim:
                        interim_authority.require(source,prepared[4],diagnose=args.diagnose_cell_recovery)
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
                    ledger.trace.append(dict(tool="read_statement_cells",engine=engine,pages=sorted(targets),
                                             items=sum(len(item["rows"]) for item in targets.values())))
                    checkpoint=root/("cells-"+engine)
                    checkpoint.mkdir()
                    if report["ocr_calls"]>=budget.max_attempts:
                        raise ContractError("CONTINUATION_OCR_BUDGET")
                    report["ocr_calls"]+=1
                    retained[engine]=observations(root,run_runtime,run_work,catalog,run_models,work/"target"/f"window-{window['start']}",
                        ocr_request(current),subset,engine,*installed,access,auth,page-1,attempt,center_strip=False,
                        cell_report=None,expanded=True,target_rows=targets,checkpoint_root=checkpoint,
                        verification_reserve_ms=ledger.profile["reserve_ms"],
                        engine_wall_ms=PADDLE_CELL_WALL_MS if engine=="paddle-mobile" else None,
                        symbol_inspection=args.diagnose_cell_recovery and engine=="tesseract-vie-eng"
                        and sum(len(item["rows"]) for item in targets.values())<=8)
                    if interim and retained[engine]:
                        interim_authority.require(source,prepared[4],diagnose=args.diagnose_cell_recovery)
                        retained[engine]=consume_interim_batch(attempt,checkpoint,page,source,installed[0],targets,
                                                              window["inspection_sha256"])
                    if args.diagnose_cell_recovery and retained[engine]:
                        from finagent.evidence_cells import lexical_comparison

                        attempt["observed_literals"]={reading.item_id.root:dict(raw=reading.raw_text,
                            comparison=lexical_comparison(reading,installed[0].bundle.numeric_profiles[0]),
                            ancestry=reading.ancestry.model_dump(mode="json"))
                            for reading in retained[engine]}
                require_current_authorization(current,source.source_id.root,"review",auth)
                return retained

            def continue_interim(current,window):
                targets,plan=interim_batch(report["target_pages"],window,dependencies,diagnose=args.diagnose_cell_recovery)
                proof=report["continuation"]=dict(plan=plan,status=plan["status"],cells={},financial_admission=False)
                ledger.trace.append(dict(tool="select_interim_evidence",rule=plan["rule"],objective=plan["objective"],
                                         items=[x["item"] for x in plan["items"]],missing=plan["missing"]))
                if plan["status"]!="READY_FOR_INDEPENDENT_SUPPORT":
                    return
                page=min(targets)
                offset=page-1-window["start"]
                if sorted(targets)!=list(range(page,page+len(targets))) or report["ocr_calls"]+2>budget.max_attempts:
                    raise ContractError("INTERIM_BATCH_LIMIT")
                subset=window | dict(pages=window["pages"][offset:offset+len(targets)],
                                     rasters=window["rasters"][offset:offset+len(targets)])
                retained=read_cell_batch(current,window,subset,targets,proof)
                expected={key for entry in targets.values() for key in entry["rows"]}
                proof["pair_status"]=pair_statement_cells(proof["cells"],registry.bundle.artifacts,expected)
                if not args.diagnose_cell_recovery:
                    proof["checks"]=interim_net_checks(plan,proof["pair_status"],retained.get("tesseract-vie-eng") or ())
                proof["status"]=("INDEPENDENT_SUPPORT_CANDIDATE" if proof["pair_status"]["supported"]==len(expected)
                                 else "INCOMPLETE_INDEPENDENT_SUPPORT")
                if proof["status"]=="INDEPENDENT_SUPPORT_CANDIDATE" and any(
                        check["outcome"]!="PASS" for check in proof.get("checks",())):
                    proof["status"]="INDEPENDENT_SUPPORT_WITH_RULE_CONFLICT"

            def continue_statement(current,window,continuation,pin):
                from run_document_context import note_spans

                page,(header,columns,cells,rows,reading,formulas,units)=next(iter(continuation.items()))
                offset=page-1-window["start"]
                rasters=window["rasters"][offset:offset+1]
                raster=RasterProvenance.model_validate_json(json.dumps(rasters[0]))
                subset=window | dict(pages=window["pages"][offset:offset+1],rasters=rasters)
                targets=continuation_cells(raster,columns,rows,reading,pin)
                proof_report=report["continuation"]={"status":"CANDIDATE", "cells":{}}
                if args.diagnose_cell_recovery:
                    chosen,diagnostic,baseline=plan_b004_recovery(rows,formulas)
                    reason="FAILED_RULE_DEPENDENCY"
                    if not chosen and all(row["verdict"]=="PASS" for row in diagnostic):
                        chosen=set(baseline)
                        reason="INDEPENDENT_SUPPORT_MISSING"
                    proof_report["before_recovery"]=dict(checks=diagnostic,readings=baseline,selected=sorted(chosen),reason=reason)
                    ledger.trace.append(dict(tool="diagnose_statement_dependencies",page=page,items=sorted(chosen),reason=reason))
                    if not chosen:
                        proof_report["status"]="NO_SUPPORTED_RECOVERY_TRIGGER"
                        return
                    targets[page]["rows"]={key:target for key,target in targets[page]["rows"].items() if key in chosen}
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
                retained=read_cell_batch(current,window,subset,targets,proof_report)
                plan=targets[page]["rows"]
                paired=pair_statement_cells(proof_report["cells"],registry.bundle.artifacts,plan.keys())
                proof_report["pair_status"]=paired
                if args.diagnose_cell_recovery:
                    from finagent.flow_policy import FLOW_NUMERIC_PROFILE

                    comparisons=[]
                    for pair in paired["cells"]:
                        key=pair["item"]
                        before=baseline[key]
                        pair_reads={engine:proof_report["cells"][engine]["observed_literals"][key]["raw"]
                                    for engine in ("tesseract-vie-eng","paddle-mobile")}
                        tokens={engine:normalize(raw,role="amount",locale=LocaleProfile(locale="vi-VN"),
                                                 profile=FLOW_NUMERIC_PROFILE) if raw is not None else None
                                for engine,raw in pair_reads.items()}
                        values={engine:token.number.value.value for engine,token in tokens.items()
                                if token is not None and token.status=="NUMERIC" and token.number.value.kind=="integer"}
                        raws=tuple(pair_reads.values())
                        if not pair["supported"] or len(values)!=2:
                            kind="INDEPENDENT_LITERAL_OR_LINEAGE_UNRESOLVED"
                        elif before["normalized"] not in values.values():
                            kind="NUMERIC_VALUE_CHANGED"
                        elif all(raw==before["raw"] for raw in raws):
                            kind="RAW_MATCH"
                        elif all(raw.strip()==before["raw"].strip() for raw in raws):
                            kind="OUTER_WHITESPACE"
                        else:
                            kind="EQUIVALENT_NORMALIZED_VALUE_DIFFERENT_LITERAL"
                        comparisons.append(dict(item=key,prior=before["normalized"],normalized=values,
                            disposition=kind,independent_support=pair["supported"]))
                    proof_report["comparisons"]=comparisons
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

            def read_ocr(current,_field,*,selected=None,latest=False):
                if admission is not None:
                    admission.require(source)
                pages,reason=((selected,),"RANKED_VISUAL_CONFIRMATION") if selected else select_heading_pages(
                    report["windows"],args.goal,latest=latest)
                report["ocr_selection"]=dict(pages=pages,reason=reason,engine="tesseract-vie-eng")
                if not pages:
                    return ()
                if args.progressive and report["ocr_calls"]>=budget.max_attempts:
                    report["ocr_selection"]["status"]="OCR_INSPECTION_ATTEMPT_CAP"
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
                    # This broker debits the inspection lease counter below. The Agent's
                    # one-OCR allowance still governs its financial recovery path.
                    if not args.progressive:
                        ledger.debit("ocr")
                    ledger.trace.append(dict(tool="read_statement_headings",pages=pages,reason=reason))
                report["ocr_calls"]+=1
                dispatch_root=ocr_work
                if report["ocr_calls"]>1 and (args.layout_navigation or report.get("navigation_method")=="thumbnail-layout"):
                    dispatch_root=ocr_work/"next-heading"
                    dispatch_root.mkdir()
                with phase("heading_ocr"):
                    readings=observations(root,runtime,dispatch_root,catalog,models,native_parent,request,
                        window,"tesseract-vie-eng",registry,installation,install_pin,ocr_active,auth,start,entry,
                        center_strip=False,cell_report=None,heading_pages=tuple(page-1 for page in pages),
                        engine_wall_ms=8_000 if args.progressive else None,
                        heading_fraction=.40 if args.layout_navigation else .72)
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

            def navigate_ranked(current):
                report["navigation_method"]="thumbnail-layout" if args.layout_navigation else "coarse-to-fine"
                if not inspect(current,0,0,"BOUNDED_METADATA_ONLY"):
                    report["target_status"]="NAVIGATION_INVENTORY_UNAVAILABLE"
                    return
                inventory=report["coarse_inventory"]
                attempted=[]
                hints=[]
                attempts=report["heading_attempts"]=[]
                for _ in range(2):
                    with phase("page_ranking"):
                        rank=rank_layout_pages if report["navigation_method"]=="thumbnail-layout" else ranked_navigation_pages
                        ranked=rank(inventory,args.goal,toc_hints=hints,excluded=attempted)
                        if rank is rank_layout_pages:
                            report.setdefault("ranked_pages",[]).append(ranked)
                    if not ranked and not attempted and not args.layout_navigation:
                        # Bound the visual contents probe. An early page is never a positive table match.
                        ranked=[dict(page=1,score=0,reason="EARLY_CONTENTS_PROBE",count=min(3,inventory["total_pages"]))]
                    ledger.trace.append(dict(tool="rank_statement_candidates",ranked=ranked[:8],visual_confirmation_required=True))
                    remaining=current.deadline.monotonic_ms-ledger.now()
                    if (not ranked and attempted and remaining>=16_000 and rank is ranked_navigation_pages
                            and report["ocr_calls"]<budget.max_attempts and ledger.usage["physical"]+3<=ledger.profile["physical"]
                            and ledger.usage["total"]+3<=ledger.profile["total"]):
                        if inspect(current,0,0,"BOUNDED_LAYOUT_FALLBACK",layout=True):
                            inventory=report["layout_fallback_inventory"]
                            ranked=rank_layout_pages(inventory,args.goal,toc_hints=hints,excluded=attempted)
                            report["navigation_method"]="thumbnail-layout"
                            report.setdefault("ranked_pages",[]).append(ranked)
                            ledger.trace.append(dict(tool="rank_layout_fallback",ranked=ranked[:8],
                                                     visual_confirmation_required=True))
                            remaining=current.deadline.monotonic_ms-ledger.now()
                    if not ranked or remaining<6500:
                        report["heading_stop_reason"]="NO_NEW_RANK_SIGNAL" if not ranked else "DEADLINE_RESERVE"
                        break
                    candidate=ranked[0]
                    page=candidate["page"]
                    count=candidate.get("count",1)
                    if report["navigation_method"]=="thumbnail-layout":
                        selection=layout_window(ranked,inventory["total_pages"],attempted)
                        if selection is None:
                            report["heading_stop_reason"]="NO_POSITIVE_LAYOUT_OR_TEXT_CUES"
                            break
                        page,count=selection
                    attempted.extend(range(page,page+count))
                    if not inspect(current,page-1,count,candidate["reason"]):
                        break
                    if report.get("native_heading_matches"):
                        break
                    previous_calls=report["ocr_calls"]
                    read_ocr(current,None,selected=page if count==1 else None,latest=True)
                    if report["ocr_calls"]>previous_calls and "ocr" in report:
                        attempts.append(report["ocr"])
                    hints.extend(span for record in report.get("ocr_printed_toc_hints",()) for span in record["ranges"])
                    if report.get("ocr_heading_matches"):
                        remaining=current.deadline.monotonic_ms-ledger.now()
                        report["remaining_after_localization_ms"]=max(0,remaining)
                        if report["ocr_calls"]==1 and remaining>=16_000:
                            with phase("target_layout"):
                                read_target(current)
                        report["heading_stop_reason"]="HEADING_CONFIRMED"
                        break
                    if hints and report["ocr_calls"]==1 and current.deadline.monotonic_ms-ledger.now()>=16_000:
                        if target_window(report["windows"],(),report["ocr_printed_toc_hints"]):
                            with phase("target_layout"):
                                read_target(current)
                            report["heading_stop_reason"]="TARGET_PROBE_FROM_CONTENTS"
                            break
                if report.get("native_heading_matches"):
                    report["remaining_after_localization_ms"]=max(0,current.deadline.monotonic_ms-ledger.now())
                if not report.get("target_status") and not report.get("ocr_heading_matches") and not report.get("native_heading_matches"):
                    report["target_status"]="TARGET_WINDOW_UNPROVEN"

            entity=folded(args.entity)
            recovery=ScopedContextRecovery(source,entity,args.scope,auth,lambda *_:(),native=read,
                                           verify_lookup=lambda *_:tuple(spans),ocr=read_ocr if args.inspection_ocr else None)
            try:
                if navigation:
                    ledger.trace.append(dict(tool="plan_statement_navigation",goal=args.goal,concepts=dependencies))
                    report["trace"]=ledger.trace
                    for op in ("read","review"):
                        require_current_authorization(ctx,source.source_id.root,op,auth)
                    if interim and interim_authority.window is not None:
                        read_target(ctx)
                        return 0 if report.get("continuation",{}).get("status")=="INDEPENDENT_SUPPORT_CANDIDATE" else 1
                    if args.coarse_to_fine:
                        navigate_ranked(ctx)
                        for op in ("read","review"):
                            require_current_authorization(ctx,source.source_id.root,op,auth)
                        return 0 if navigation_result(report)["status"]=="STATEMENT_CANDIDATE_LOCATED" else 1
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
                with phase("authorization_revocation"):
                    for op in ops:
                        auth.revoke(ctx,source.source_id.root,op)
                report["grants_revoked"]=True
                report["inspection_finished_ms"]=(time.perf_counter()-entered)*1000
    except (ContractError,RuntimeError) as error:
        report["blocker"]=error.code if isinstance(error,ContractError) else str(error)
    except (OSError,ValidationError) as error:
        report["blocker"]=type(error).__name__
        report["winerror"]=getattr(error,"winerror",None)
    finally:
        with phase("scratch_cleanup"):
            ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        report["end_to_end_ms"]=(time.perf_counter()-began)*1000
        total=(time.perf_counter()-entered)*1000
        report["entrypoint_timing"]=dict(stages=phase_breakdown(events,total),through_cleanup_ms=total)
        if args.goal!="notes":
            report["result"]=navigation_result(report)
        if args.coarse_to_fine:
            windows=report["windows"]
            inventory=report.get("layout_fallback_inventory",report.get("coarse_inventory",{}))
            report["navigation_measurement"]=dict(
                pages_rendered=sum(len(w.get("pages",())) for w in windows if w["status"]=="OK"),
                thumbnail_pages=inventory.get("thumbnail_pages",0),thumbnail_pixels=inventory.get("thumbnail_pixels",0),
                ocr_input_pixels=sum(a.get("input_pixels",0) for a in report.get("heading_attempts",()))
                    +report.get("target_ocr",{}).get("input_pixels",0),
                ocr_calls=report["ocr_calls"],remaining_after_localization_ms=report.get("remaining_after_localization_ms"),
                statement_confirmed=bool(report.get("native_heading_matches") or report.get("ocr_heading_matches")
                                         or any(page["statement_match"] for page in report.get("target_pages",()))),
                admitted=report["financial_admission"])
        save(run,"FRESH_DOCUMENT_CONTEXT.json",report)
    if args.goal!="notes":
        if args.continue_cells:
            expected=("INDEPENDENT_SUPPORT_CANDIDATE" if interim else
                      "AUTHORIZATION_REQUIRED" if admission is None else "DELIVERED")
            return 0 if report.get("continuation",{}).get("status")==expected and not report.get("blocker") else 1
        return 0 if report["result"]["status"]=="STATEMENT_CANDIDATE_LOCATED" and not report.get("blocker") else 1
    return 0 if report.get("result",{}).get("period",{}).get("status")=="VERIFIED_DOCUMENT_METADATA" else 1


if __name__=="__main__":
    raise SystemExit(main())
