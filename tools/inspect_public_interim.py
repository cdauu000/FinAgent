"""Bounded composed-page navigation for Public DEV financial questions."""
import argparse
from calendar import monthrange
from contextlib import ExitStack
from datetime import date
import json
import os
from pathlib import Path
import re
from statistics import median
import uuid

import p0_appcontainer as ac
from check_b01_checkpoint import checkpoint_bytes
from discover_document_context import financial_navigation, next_statement_window, target_window
from evidence_runs import new_run, save
from profile_public_native import heading_kinds, printed_toc_hints, run_window
from profile_public_ocr import AUTHORITY, BUDGET, ROOT, install_model, load_source, observations, worker_profile
from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext
from finagent.contracts.geometry import Affine, Box, RasterProvenance, RegionRef
from finagent.context_recovery import flow_period
from finagent.contracts.identity import TenantId
from finagent.contracts.native import NativeLimits, WorkerRequest
from finagent.contracts.ocr import OcrInspectionDispatch
from finagent.local_store import (ControlledAuthorizer, SyntheticCatalog, atomic_write, digest,
                                 read_bounded, safe_path, source_for, strict_json)
from finagent.ocr_resources import now_ms
from finagent.table_structure import folded, line_region, reconstruct


OCR_WALL_MS = 8000


def heading_batch(dispatches, remaining_ms):
    """Use measured worker overhead and worst completed item cost with a reserve."""
    if remaining_ms < 9000:
        return 0
    if not dispatches or dispatches[-1]["status"] != "OK":
        return 1
    recent = dispatches[-1]
    starts = {stage["item"]: stage["monotonic_ms"] for stage in recent["stages"]
              if stage["stage"] == "inference_start"}
    durations = [stage["monotonic_ms"] - starts[stage["item"]] for stage in recent["stages"]
                 if stage["stage"] == "inference_end" and stage["item"] in starts]
    if not durations or len(durations) != len(starts) or min(durations) < 0:
        return 1
    overhead = max(0, recent["wall_ms"] - sum(durations))
    estimated = overhead + 2 * max(1000, max(durations)) + 1000
    return 2 if estimated <= min(OCR_WALL_MS, remaining_ms - 9000) else 1


def heading_region(page, raster, reason):
    """Choose a display-top band from actual composed geometry, including rotated pages."""
    candidates = [RegionRef.model_validate(row) for row in page["ocr_region_candidates"]]
    preferred = max(candidates, key=lambda region: region.bbox.width * region.bbox.height)
    bounds = preferred.bbox
    if (preferred.page != raster.page or preferred.space.space_id != raster.source_space
            or page["raster_sha256"] != raster.sha256 or not raster.source_coverage.contains(bounds)
            or raster.kind != "composed_page_raster"):
        raise ContractError("INTERIM_HEADING_RASTER_BINDING")
    pixels = [raster.transform.apply(x, y) for x in (bounds.x0, bounds.x1) for y in (bounds.y0, bounds.y1)]
    xs, ys = zip(*pixels)
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    if not (-1 <= left < right <= raster.width + 1 and -1 <= top < bottom <= raster.height + 1):
        raise ContractError("INTERIM_HEADING_TRANSFORM")
    fraction = (0.58 if reason == "TARGETED_COLUMN_CONTEXT" else
                0.46 if reason == "DISCOVERED_STATEMENT_CONTEXT" else
                0.40 if reason in ("PRINTED_TOC_HINT", "TOC_PDF_LABEL", "TOC_UNCONFIRMED_PAGE_HINT",
                                  "OCR_HEADING", "UNIQUE_PDF_PAGE_LABEL") else 0.28)
    source_points = [raster.inverse_transform.apply(x, y)
                     for x in (left, right) for y in (top, top + (bottom - top) * fraction)]
    xs, ys = zip(*source_points)
    band = Box(x0=max(bounds.x0, min(xs)), y0=max(bounds.y0, min(ys)),
               x1=min(bounds.x1, max(xs)), y1=min(bounds.y1, max(ys)))
    return preferred.model_copy(update={"bbox":band}), round((right-left)*(bottom-top)*fraction)


def nested_transform_checks(window):
    """Verify recorded matrix composition without assigning underlying image ownership."""
    def affine(numbers):
        return Affine(**dict(zip("abcdef", numbers, strict=True)))

    bodies = window.get("rasters") or (window["raster"],)
    parsed = [RasterProvenance.model_validate_json(json.dumps(body)) for body in bodies]
    rasters = {r.page.physical_number: r for r in parsed}
    checks = []
    for page in window.get("nested_form_probe", ()):
        raster = rasters[page["page"]]
        crop = Box(**dict(zip(("x0", "y0", "x1", "y1"), page["crop_box"], strict=True)))
        for placement in page["placements"]:
            steps = tuple(map(affine, (placement["local_matrix"], *placement["ancestor_matrices"])))
            composed = affine(placement["page_matrix"])
            corners = [(0, 0), (1, 0), (0, 1), (1, 1)]
            projected = [composed.apply(*point) for point in corners]
            for step in steps:
                corners = [step.apply(*point) for point in corners]
            xs, ys = zip(*projected)
            bounds = (min(xs), min(ys), max(xs), max(ys))
            checks.append(dict(page=page["page"], level=placement["level"], crop_box_aligned=crop==raster.source_coverage,
                chain_match=all(abs(a-b)<0.01 for points in zip(corners, projected) for a,b in zip(*points)),
                projected_bounds_match=all(abs(a-b)<0.01 for a,b in zip(bounds, placement["projected_bounds"])),
                raster_sha256=raster.sha256, image_ownership="UNRESOLVED"))
    return checks


def interim_header_evidence(spans):
    """Retain printed quarter and cumulative headings with their own regions."""
    out = []
    for span in spans:
        text = folded(span["text"])
        if re.search(r"\b(?:LUY KE|CUMULATIVE|YEAR TO DATE)\b", text):
            role = "YEAR_TO_DATE"
        elif re.search(r"\b(?:QUY(?: [1-4]| I{1,3}| IV| NAY)|QUARTER)\b", text):
            role = "QUARTER"
        elif re.search(r"\b(?:TAI NGAY|AS OF|AS AT)\b", text):
            role = "AS_OF"
        elif re.search(r"\b(?:CUNG KY|KY TRUOC|PRIOR PERIOD|COMPARATIVE)\b", text):
            role = "COMPARATIVE"
        else:
            continue
        comparable = bool(re.search(r"\b(?:CUNG KY|KY TRUOC|NAM TRUOC|PRIOR|COMPARATIVE)\b",text))
        out.append(dict(role=role, text=text, region=span["region"], comparative_hint=comparable,
                        binding="REQUIRES_COLUMN_OWNERSHIP"))
    return out


def interim_line_spans(lines, item_region):
    """Separate spaced display groups before assigning lexical header roles."""
    spans = []
    for index, line in enumerate(lines):
        if not line:
            continue
        gap_limit = max(12, 4 * median((right-left)/len(text) for text,_,left,right in line))
        groups = [[line[0]]]
        for word in line[1:]:
            if word[2] - groups[-1][-1][3] > gap_limit:
                groups.append([])
            groups[-1].append(word)
        for group, words in enumerate(groups):
            region = line_region(item_region,[word[1] for word in words],f"interim-header-{index}-{group}")
            spans.append(dict(text=" ".join(word[0] for word in words),region=region.model_dump(mode="json")))
    return spans


def column_header_evidence(lines, cells, item):
    """Associate printed header groups with independently detected body columns."""
    columns = {}
    located = {ref.region_id: (row, left, right)
               for row, line in enumerate(lines) for _,ref,left,right in line}
    for _, ref, binding in cells:
        row, left, right = located[ref.region_id]
        columns.setdefault(binding.column_id, []).append((row,left,right))
    anchors = sorted((median(x[2] for x in points), key, median(x[1] for x in points))
                     for key,points in columns.items() if len({x[0] for x in points}) >= 2)
    if len(anchors) < 2:
        return dict(status="COLUMN_BODY_ANCHORS_UNRESOLVED", columns=[], headers=[])
    first_body = min(row for _,key,_ in anchors for row,_,_ in columns[key])
    spans = interim_line_spans(lines[:first_body],item.region)
    return dict(**bind_printed_headers(spans,anchors,item.input_raster.transform),
                layout_word_count=len(located), first_body_row=first_body)


def bind_printed_headers(spans, anchors, transform):
    headers = []
    spacing = median(b[0]-a[0] for a,b in zip(anchors,anchors[1:]))
    for span in spans:
        label = folded(span["text"])
        evidence = interim_header_evidence([span])
        role = evidence[0]["role"] if evidence else None
        if role is None:
            if re.fullmatch(r"(?:NAM |YEAR )?(?:19|20)\d{2}",label):
                role = "PRINTED_YEAR"
            elif label in ("NAM NAY","KY NAY","CURRENT YEAR","CURRENT PERIOD"):
                role = "CURRENT"
            elif label in ("NAM TRUOC","PRIOR YEAR","PREVIOUS YEAR"):
                role = "COMPARATIVE"
        if role is None:
            continue
        ref = RegionRef.model_validate(span["region"])
        x = [transform.apply(a,b)[0] for a in (ref.bbox.x0,ref.bbox.x1) for b in (ref.bbox.y0,ref.bbox.y1)]
        lo, hi = min(x), max(x)
        center = (lo+hi)/2
        # Group headings align to the boundary between amount columns. Keep the
        # mapping a candidate until the leaf years and underlying image agree.
        group = role in ("QUARTER","YEAR_TO_DATE")
        matches = [(a[1],b[1]) for a,b in zip(anchors, anchors[1:])
                   if abs(center-(a[0]+b[2])/2) <= spacing/8] if group else ()
        owned = (list(matches[0]) if len(matches)==1 else []) if group else [
            key for right,key,left in anchors if left <= center <= right]
        headers.append(dict(role=role,text=span["text"],region=span["region"],columns=owned,
                            level="GROUP_CANDIDATE" if len(owned)>1 else "LEAF_CANDIDATE" if owned else "UNASSIGNED"))
    return dict(status="COLUMN_CONTEXT_CANDIDATES" if any(h["columns"] for h in headers)
                else "COLUMN_HEADER_OWNERSHIP_UNRESOLVED",
                columns=[dict(id=key,right=right,left=left) for right,key,left in anchors], headers=headers)


def interim_period_candidates(layout,intervals,panel):
    """Apply the interim calendar derivation to unambiguous source-bound header groups."""
    panel=RegionRef.model_validate(panel)
    headers=layout["headers"]
    groups=[header for header in headers if header["role"] in ("QUARTER","YEAR_TO_DATE")]
    groups_by_role={h["role"]:h for h in groups}
    anchors=[col["id"] for col in layout["columns"]]
    if (len(groups)!=2 or set(groups_by_role)!={"QUARTER","YEAR_TO_DATE"} or len(anchors)!=4
            or len(set(anchors))!=4 or groups_by_role["QUARTER"]["columns"]!=anchors[:2]
            or groups_by_role["YEAR_TO_DATE"]["columns"]!=anchors[2:]
            or any(RegionRef.model_validate(h["region"]).page!=panel.page for h in headers)):
        raise ContractError("INTERIM_COLUMN_GROUP_OWNERSHIP")
    quarter={"QUY I":1,"QUY II":2,"QUY III":3,"QUY IV":4}.get(folded(groups_by_role["QUARTER"]["text"]))
    if quarter is None or folded(groups_by_role["YEAR_TO_DATE"]["text"])!="LUY KE" or len(intervals)!=2:
        raise ContractError("INTERIM_CALENDAR_EVIDENCE")
    results={}
    for role,group in groups_by_role.items():
        for column,year in zip(group["columns"],sorted(intervals,reverse=True),strict=True):
            leaves=[h for h in headers if h["role"]=="PRINTED_YEAR" and h["columns"]==[column]]
            if len(leaves)!=1 or folded(leaves[0]["text"])!=f"NAM {year}":
                raise ContractError("INTERIM_LEAF_YEAR_OWNERSHIP")
            start,end=intervals[year]
            end_month=3*quarter
            if start!=date(year,1,1) or end!=date(year,end_month,monthrange(year,end_month)[1]):
                raise ContractError("INTERIM_CALENDAR_EVIDENCE")
            is_quarter=role=="QUARTER"
            period=flow_period(year,interval=(date(year,end_month-2,1) if is_quarter else start,end),
                               period_type="quarter" if is_quarter else "ytd",quarter=quarter if is_quarter else None)
            results[column]=dict(period=period.model_dump(mode="json"),group_region=group["region"],year_region=leaves[0]["region"])
    return results


def header_refinement(report, source, goal):
    if (report["source"]!=source.model_dump(mode="json") or report["goal"]!=goal
            or report["status"] not in ("COLUMN_HEADER_OWNERSHIP_UNRESOLVED","COLUMN_CONTEXT_CANDIDATES")
            or report["financial_admission"] or not report["attempt_removed"] or not report["grants_revoked"]
            or len(report["windows"])!=1 or len(report["headings"])!=1):
        raise ContractError("INTERIM_DISCOVERY_SCOPE")
    columns = report["column_recovery"]["columns"]
    group = [h for h in report["column_recovery"]["headers"] if h["role"] in ("QUARTER","YEAR_TO_DATE")]
    if len(columns)<2 or not group:
        raise ContractError("INTERIM_COLUMN_ANCHORS_UNRESOLVED")
    raster = RasterProvenance.model_validate_json(json.dumps(report["windows"][0]["raster"]))
    refs = [RegionRef.model_validate(h["region"]) for h in group]
    if any(ref.page!=raster.page for ref in refs) or raster.page.source!=source:
        raise ContractError("INTERIM_HEADING_RASTER_BINDING")
    return raster,columns,refs


def refined_header_region(base, current, refinement):
    old, columns, refs = refinement
    if old.page!=current.page or old.source_coverage!=current.source_coverage or old.source_space!=current.source_space:
        raise ContractError("INTERIM_HEADING_RASTER_BINDING")
    edges = [column["right"] for column in columns]
    spacing = median(b-a for a,b in zip(edges,edges[1:]))
    pixels = [old.transform.apply(x,y) for ref in refs for x in (ref.bbox.x0,ref.bbox.x1)
              for y in (ref.bbox.y0,ref.bbox.y1)]
    ys = [y for _,y in pixels]
    height = max(12,max(ys)-min(ys))
    xs = (max(0,edges[0]-spacing),min(old.width,edges[-1]+spacing/5))
    ys = (max(0,min(ys)-2*height),min(old.height,max(ys)+4*height))
    source_points = [old.inverse_transform.apply(x,y) for x in xs for y in ys]
    bx, by = zip(*source_points)
    clip = base.space.bounds
    bounds = Box(x0=max(clip.x0,min(bx)),y0=max(clip.y0,min(by)),x1=min(clip.x1,max(bx)),y1=min(clip.y1,max(by)))
    if not current.source_coverage.contains(bounds):
        raise ContractError("INTERIM_HEADING_RASTER_BINDING")
    anchors = sorted((current.transform.apply(*old.inverse_transform.apply(c["right"],ys[0]))[0],c["id"],
                      current.transform.apply(*old.inverse_transform.apply(c.get("left",c["right"]-spacing*.75),ys[0]))[0])
                     for c in columns)
    return base.model_copy(update={"bbox":bounds}),anchors


def discovered_statement(run_id, pin, source, goal):
    """Reuse a page locator only. Its fresh crop comes from the original PDF."""
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}",run_id):
        raise ContractError("INTERIM_DISCOVERY_SCOPE")
    runs = ROOT / "artifacts/m7/runs"
    path = safe_path(runs, run_id + "/PUBLIC_INTERIM_INSPECTION.json", must_exist=True)
    raw = read_bounded(path, 3_000_000, expected_root=runs)
    if digest(raw) != pin:
        raise ContractError("INTERIM_DISCOVERY_PIN")
    report = strict_json(raw, 3_000_000)
    headings = report.get("headings", ())
    if (report["source"] != source.model_dump(mode="json") or report["goal"] != goal
            or report["status"] != "STATEMENT_LOCATED" or report["prepared_regions"]
            or report["financial_admission"] or not report["grants_revoked"] or not report["attempt_removed"]
            or len(headings) != 1):
        raise ContractError("INTERIM_DISCOVERY_SCOPE")
    physical = headings[0]["page"]
    if type(physical) is not int or not any(p["page"]==physical for w in report["windows"] for p in w["pages"]):
        raise ContractError("INTERIM_DISCOVERY_SCOPE")
    return physical - 1, 1, "DISCOVERED_STATEMENT_CONTEXT"


def inspect(relative, sha256, question, discovery=None, *, column_context=False, refinement=None):
    goals, concepts = financial_navigation(question)
    if len(goals) != 1:
        raise ContractError("INTERIM_STATEMENT_UNRESOLVED")
    goal, = goals
    data = load_source(relative, sha256, 8_000_000)
    source = source_for(data, TenantId("public-dev-vn"))
    pending = discovered_statement(*discovery,source,goal) if discovery else (0, 1, "DOCUMENT_START")
    if column_context:
        if discovery is None:
            raise ContractError("INTERIM_DISCOVERY_SCOPE")
        pending = (*pending[:2], "TARGETED_COLUMN_CONTEXT")
    if refinement:
        if not column_context or not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}",refinement[0]):
            raise ContractError("INTERIM_DISCOVERY_SCOPE")
        runs = ROOT/"artifacts/m7/runs"
        ref_path=safe_path(runs,refinement[0]+"/PUBLIC_INTERIM_INSPECTION.json",must_exist=True)
        body=read_bounded(ref_path,3_000_000,expected_root=runs)
        if digest(body)!=refinement[1]:
            raise ContractError("INTERIM_DISCOVERY_PIN")
        prior=header_refinement(strict_json(body,3_000_000),source,goal)
        if prior[0].page.physical_index!=pending[0]:
            raise ContractError("INTERIM_DISCOVERY_SCOPE")
    run = new_run(ROOT, "m7")
    print(run.relative_to(ROOT), flush=True)
    temp = (Path(os.environ["LOCALAPPDATA"]) / "Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root = temp / ("attempt-" + run.name[-12:])
    root.mkdir()
    report = dict(source=source.model_dump(mode="json"), question=question, goal=goal, dependency_concepts=concepts,
                  windows=[], dispatches=[], status="UNRESOLVED", financial_admission=False, prepared_regions=False,
                  discovery_locator=dict(run=discovery[0],sha256=discovery[1]) if discovery else None,
                  render_dpi=192 if refinement else 144 if column_context else 96, refinement=refinement)
    try:
        runtime, models, catalog_root, native_work, ocr_work = (root / key for key in ("r", "m", "c", "n", "o"))
        for folder in (models, catalog_root, native_work, ocr_work):
            folder.mkdir()
        stage = ac.stage(runtime, tesseract_only=True)
        report["runtime_pins"] = {item["relative"]: item["sha256"] for item in stage["files"]
                                  if item["relative"].endswith(("python.exe", "pdfium.dll", "native_pdf.py"))}
        tool = ROOT / "tools/profile_public_native.py"
        atomic_write(runtime / tool.name, tool.read_bytes())
        atomic_write(catalog_root / "manifest.json", json.dumps(dict(gold=False, split="development/regression",
            ocr_scope="public_dev_inspection", records=[dict(sha256=sha256)])).encode())
        catalog = SyntheticCatalog(catalog_root)
        engine = "tesseract-vie-eng"
        registry, installation, pin = install_model(models, engine)
        with ExitStack() as stack:
            native_profile = stack.enter_context(worker_profile(root, runtime, catalog_root, native_work, run, "interim-native", {}))
            ocr_profile = stack.enter_context(worker_profile(root, runtime, catalog_root, ocr_work, run, "interim-ocr", {}, models=models))
            key = uuid.uuid4().hex
            deadline = now_ms() + 60_000
            ctx = ExecutionContext(tenant_id=source.tenant_id, principal_id="owner-dev-operator", request_id="interim-"+key,
                semantic_policy="public-native-development", authorizer_ref=AUTHORITY, source_tier="public",
                deadline=Deadline(clock_id="host-monotonic", monotonic_ms=deadline))
            auth = ControlledAuthorizer()
            for op in ("read", "process"):
                auth.grant(ctx, source.source_id.root, op)
            budget = BUDGET.model_copy(update={"max_attempts":4})
            worker = ac.Workers(native_work, runtime,native_profile,catalog,root,None,{})
            request = WorkerRequest(source=source, execution=ctx, budget=budget, limits=NativeLimits(render_dpi=report["render_dpi"]),
                attempt=AttemptRef(task_id="interim-"+key, attempt_id="attempt-"+key, epoch=1, lease_id="lease-"+key,
                                   owner_id=ctx.principal_id.root, source_revision=source.revision_id))
            toc = []
            try:
                for step in range(1 if discovery else budget.max_attempts):
                    if pending is None or deadline - now_ms() < 9_000:
                        break
                    start, count, reason = pending
                    child_ctx = ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":min(deadline-6000, now_ms()+8000)})})
                    child = request.model_copy(update={"execution":child_ctx})
                    window = run_window(ac, worker, auth, child, data, start, count,
                                        note_scope="consolidated", statement=goal)
                    window["reason"] = reason
                    report["windows"].append(window)
                    if window["status"] != "OK":
                        report["status"] = window.get("error", "NATIVE_UNRESOLVED")
                        break
                    window["nested_transform_checks"] = nested_transform_checks(window)
                    candidates = [page for page in window["pages"] if page["ocr_region_candidates"]]
                    native_matches = [p["page"] for p in window["pages"] if p["route"] == "NATIVE"
                                      and p["heading_hints"] == [goal] and not p["contents_heading"]]
                    if native_matches:
                        report.update(status="STATEMENT_HEADING_LOCATED", headings=[dict(page=p) for p in native_matches],
                                      period_binding="REQUIRES_SOURCE_LAYOUT")
                        break
                    if len(candidates) != count:
                        report["status"] = "OCR_GEOMETRY_UNRESOLVED"
                        width = heading_batch(report["dispatches"],deadline-now_ms())
                        pending = next_statement_window(report["windows"],goal,toc,width=width) if width else None
                        continue
                    if deadline-now_ms() < 6000:
                        report["status"] = "INTERIM_OCR_BUDGET_EXHAUSTED"
                        break
                    work = ocr_work / str(step)
                    work.mkdir()
                    packet_root = root / ("packet-"+str(step))
                    packet_root.mkdir()
                    entry = dict(window=start, deadline_ms=deadline, selection=reason,
                                 remaining_ms=deadline-now_ms(), regions=[])
                    report["dispatches"].append(entry)
                    rows = {}
                    rasters = window.get("rasters") or (window["raster"],)
                    anchors = None
                    for page, body in zip(candidates, rasters, strict=True):
                        raster = RasterProvenance.model_validate_json(json.dumps(body))
                        region, pixels = heading_region(page, raster, reason)
                        if refinement:
                            region,anchors = refined_header_region(region,raster,prior)
                            ratio=(raster.width*raster.height)/(raster.source_coverage.width*raster.source_coverage.height)
                            pixels=round(region.bbox.width*region.bbox.height*ratio)
                        region = region.model_dump(mode="json")
                        rows[page["page"]] = dict(sha256=window["inspection_sha256"], rows={"heading-"+str(page["page"]):
                            dict(region=region, context_region=region, geometry_fenced=True, reading_id=page["page_id"])})
                        entry["regions"].append(dict(page=page["page"], estimated_pixels=pixels, region=region))
                    seen = observations(root,runtime,work,catalog,models,native_work/f"window-{start}", request,window,engine,
                        registry,installation,pin,ocr_profile,auth,start,entry,center_strip=False,cell_report=None,
                        checkpoint_root=packet_root,target_rows=rows,row_context=True,layout_only=True,
                        engine_wall_ms=OCR_WALL_MS)
                    if entry["status"]!="OK":
                        report["status"] = entry.get("error") or "OCR_UNRESOLVED"
                        break
                    headings = []
                    for observation in seen or ():
                        lines = (observation.raw_text or "").splitlines()
                        top = folded(" ".join(lines[:12]))
                        is_toc = "MUC LUC" in top or "TABLE OF CONTENTS" in top or len(heading_kinds(top))>1
                        if is_toc:
                            toc.append(dict(ranges=printed_toc_hints(lines,goal)))
                        elif heading_kinds(top)==[goal]:
                            headings.append(dict(page=observation.region.page.physical_number))
                    if headings or refinement:
                        captured=checkpoint_bytes(dict(ocr=entry,page=start+1),packet_root,set(entry["inspection_checkpoint"]))
                        dispatch=OcrInspectionDispatch.model_validate_json(captured["dispatch"])
                        layout=strict_json(captured["layout"],1_000_000)
                        if dispatch.task.source!=source or layout["dispatch_sha256"]!=digest(captured["dispatch"]):
                            raise ContractError("INTERIM_LAYOUT_SCOPE")
                        pages={start+1} if refinement else {row["page"] for row in headings}
                        header=[]
                        for item in dispatch.task.items:
                            if item.region.page.physical_number not in pages:
                                continue
                            words = [(span["text"],RegionRef.model_validate(span["region"]))
                                     for span in layout["spans"][item.item_id.root]]
                            lines, metadata, cells = reconstruct(words,item.region,item.input_raster.transform)
                            header.extend(interim_header_evidence(interim_line_spans(lines,item.region)))
                            if refinement:
                                report["column_recovery"] = bind_printed_headers(
                                    interim_line_spans(lines,item.region),anchors,raster.transform)
                                report["table_layout"] = dict(word_count=len(words), layout_crop_sha256=item.input_raster.sha256,
                                    parent_raster_sha256=item.input_raster.parent_raster_hash, image_ownership="UNRESOLVED",
                                    left_bounds="MEASURED" if all("left" in c for c in prior[1]) else "ESTIMATED_FROM_COLUMN_SPACING")
                            elif column_context:
                                report["column_recovery"] = column_header_evidence(lines,cells,item)
                                report["table_layout"] = dict(word_count=len(words), table_header_rows=metadata["header"],
                                                              body_cell_count=len(cells))
                        status = ("STATEMENT_CONTEXT_CANDIDATE" if header else "STATEMENT_CONTEXT_UNRESOLVED"
                                  ) if discovery else "STATEMENT_LOCATED"
                        if column_context:
                            status = report["column_recovery"]["status"]
                        report.update(status=status,
                                      headings=[dict(page=start+1,inherited_locator=True)] if refinement else headings,
                                      interim_headers=header,
                                      period_binding="REQUIRES_EXPLICIT_INTERVAL_AND_COLUMN_OWNERSHIP")
                        break
                    selected=target_window(report["windows"],headings,toc)
                    if selected is not None and selected[0] not in {w["start"] for w in report["windows"]}:
                        pending=selected
                    else:
                        width=heading_batch(report["dispatches"],deadline-now_ms())
                        pending=next_statement_window(report["windows"],goal,toc,width=width) if width else None
                        report["status"]="BOUNDED_NAVIGATION_UNRESOLVED"
            finally:
                for op in ("read", "process"):
                    auth.revoke(ctx,source.source_id.root,op)
                report["grants_revoked"]=not auth.grants
    except ContractError as error:
        report["status"]=error.code
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        save(run,"PUBLIC_INTERIM_INSPECTION.json",report)
    return 0 if report["status"] in ("STATEMENT_LOCATED","STATEMENT_HEADING_LOCATED","STATEMENT_CONTEXT_CANDIDATE",
                                     "COLUMN_CONTEXT_CANDIDATES") else 1


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("sha256")
    parser.add_argument("question")
    parser.add_argument("--discovery", nargs=2, metavar=("RUN","SHA256"))
    parser.add_argument("--column-context", action="store_true")
    parser.add_argument("--refinement", nargs=2, metavar=("RUN","SHA256"))
    args=parser.parse_args()
    raise SystemExit(inspect(args.source,args.sha256,args.question,args.discovery,
                             column_context=args.column_context,refinement=args.refinement))
