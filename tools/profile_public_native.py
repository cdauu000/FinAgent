"""Technical-only native observations from the Owner's DEV acquisition manifest."""
import argparse
from contextlib import closing
import csv
from itertools import islice
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext, require_current_authorization
from finagent.contracts.native import NativeLimits, WorkerRequest
from finagent.local_store import (BlobStore, ControlledAuthorizer, Ingestor, JobStore, SyntheticCatalog,
                                  atomic_write, digest, read_bounded, safe_path, strict_json)
from finagent.native_pdf import inspect_page_window
from finagent.native_service import NativeService
from finagent.table_structure import folded


SOURCE_LIST = Path("data/FinAgent_16_BCTC_Danh_muc_va_tai_xuong/manifest.csv")
HEADINGS = {
    "balance_sheet": ("bảng cân đối kế toán", "báo cáo tình hình tài chính", "balance sheet", "statement of financial position"),
    "income_statement": ("báo cáo kết quả hoạt động kinh doanh", "income statement", "statement of profit or loss"),
    "cash_flow": ("báo cáo lưu chuyển tiền tệ", "statement of cash flows", "cash flow statement"),
    "notes": ("thuyết minh báo cáo tài chính", "notes to the financial statements"),
}


def heading_kinds(text):
    text = folded(text)
    return [name for name, aliases in HEADINGS.items() if any(folded(alias) in text for alias in aliases)]


def printed_toc_hints(lines, goal):
    candidates=set()
    for line in lines:
        if heading_kinds(line)!=[goal]:
            continue
        end=re.search(r"\s+(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?\s*$",line)
        if end:
            first,last=int(end[1]),int(end[2] or end[1])
            if 0<first<=last:
                candidates.add((first,last))
    return tuple(sorted(candidates))


def bookmark_candidates(data, page_count):
    from pypdfium2 import PdfDocument

    candidates = set()
    with PdfDocument(data) as document:
        for entry in islice(document.get_toc(max_depth=4), 64):
            dest = entry.get_dest()
            if dest is None:
                continue
            index = dest.get_index()
            if index is not None and 0 <= index < page_count:
                candidates.update((index + 1, kind) for kind in heading_kinds(entry.get_title()))
    return [dict(page=page, kind=kind) for page,kind in sorted(candidates)]


def nested_image_placement(data, pages):
    from pypdfium2 import PdfDocument, raw

    with PdfDocument(data) as document:
        result=[]
        for summary in pages:
            if "FORM_OBJECT_GEOMETRY_UNRESOLVED" not in summary["risks"]:
                continue
            with closing(document[summary["page"]-1]) as page:
                placements=[]
                for obj in islice(page.get_objects(max_depth=4),64):
                    if obj.type!=raw.FPDF_PAGEOBJ_IMAGE or not obj.level:
                        continue
                    local=composed=obj.get_matrix()
                    ancestor=obj.container
                    chain=[]
                    while ancestor is not None:
                        matrix=ancestor.get_matrix()
                        chain.append(matrix.get())
                        composed=composed.multiply(matrix)
                        ancestor=ancestor.container
                    placements.append(dict(level=obj.level,dimensions=obj.get_px_size(),local_matrix=local.get(),
                        ancestor_matrices=chain,page_matrix=composed.get(),reported_bounds=obj.get_bounds(),
                        projected_bounds=composed.on_rect(0,0,1,1)))
                    if len(placements)==8:
                        break
                result.append(dict(page=summary["page"],crop_box=page.get_cropbox(),placements=placements,
                                   scope="bounded-transform-diagnostic"))
    return result


def summarize(page, *, statement=None):
    ref = page.geometry.page
    text = " ".join(line.raw_text for line in page.lines[:12] if not line.hidden and not line.administrative)
    ocr_regions = [r.region.model_dump(mode="json") for r in page.region_routes
                   if r.region is not None and "COMPOSED_IMAGE_AREA_UNREAD" in r.reasons]
    contents = folded(text)
    result=dict(page=ref.physical_number, printed_label=ref.printed_label, page_id=ref.page_id.root,
                route=page.route.route, risks=list(page.risks), visible_glyphs=page.route.body_glyphs,
                image_count=len(page.images), candidate_tables=len(page.tables),
                candidate_cells=sum(len(t.cells) for t in page.tables),
                unresolved_cells=sum(c.context.state!="RESOLVED" for t in page.tables for c in t.cells),
                heading_hints=heading_kinds(text),
                contents_heading="MUC LUC" in contents or "TABLE OF CONTENTS" in contents,
                metadata_kinds=sorted({m.kind for m in page.metadata}),
                raster_sha256=page.raster.sha256, ocr_region_candidates=ocr_regions)
    if statement:
        if result["contents_heading"] and page.route.route=="NATIVE":
            result["printed_toc_ranges"]=printed_toc_hints(
                (line.raw_text for line in page.lines[:60] if not line.hidden and not line.administrative),statement)
        result["composed_navigation_only"]=page.route.route in ("UNSUPPORTED","AMBIGUOUS")
        if result["composed_navigation_only"] and not ocr_regions:
            from finagent.contracts.geometry import RegionRef

            ocr_regions.append(RegionRef(region_id=f"composed-{ref.page_id.root}",page=ref,
                space=page.source_space,bbox=page.raster.source_coverage).model_dump(mode="json"))
        if page.route.route=="NATIVE" and result["heading_hints"]==[statement] and not result["contents_heading"]:
            result["table_locators"]=[dict(table=table.table_id,region=table.region.model_dump(mode="json"),
                rows=len(table.row_ids),columns=len(table.column_ids),
                headers=[dict(row=cell.row_id,column=cell.column_id,region_id=cell.region.region_id.root)
                         for cell in table.cells if cell.header_candidate][:12]) for table in page.tables[:8]]
    return result


def window_worker(directory, catalog_root, start, count, *, note_scope=None, statement=None):
    payload = read_bounded(directory/"request.json", 64_000, expected_root=directory)
    strict_json(payload, 64_000)
    request = WorkerRequest.model_validate_json(payload)
    result = dict(request_sha256=digest(payload), source=request.source.model_dump(mode="json"))
    try:
        data = read_bounded(directory/"source.pdf", request.limits.max_source_bytes, expected_root=directory)
        if statement is not None and start==0 and count>1:
            from pypdfium2 import PdfDocument

            with PdfDocument(data) as inventory:
                count=min(count,len(inventory))
        view = inspect_page_window(data, request, directory/"output", SyntheticCatalog(catalog_root), start=start, count=count)
        result.update(status="OK", total_pages=view.source_page_count, pages=[summarize(p,statement=statement) for p in view.pages],
                      profile=view.profile)
        if count==1:
            page, = view.pages
            result["raster"] = page.raster.model_dump(mode="json")
        else:
            result["rasters"] = [page.raster.model_dump(mode="json") for page in view.pages]
        if note_scope is not None:
            heading={"consolidated":"THUYET MINH BAO CAO TAI CHINH HOP NHAT",
                     "separate":"THUYET MINH BAO CAO TAI CHINH RIENG"}[note_scope]
            result["note_spans"]=[]
            if start==0:
                result["bookmark_candidates"]=bookmark_candidates(data,view.source_page_count)
                if statement is not None and view.source_page_count<=1024:
                    from pypdfium2 import PdfDocument

                    with PdfDocument(data) as original:
                        result["pdf_labels"]=[label if label and label.isascii() and label.isdecimal()
                                              and 0<int(label)<=999 else None for label in
                                              (original.get_page_label(i) for i in range(view.source_page_count))]
            if statement is not None:
                result["nested_form_probe"]=nested_image_placement(data,result["pages"])
            for page in view.pages:
                if statement is not None:
                    break
                visible=[line for line in page.lines if not line.hidden and not line.administrative]
                titles=[line for line in visible[:12] if folded(line.raw_text).startswith(heading)
                        and "." not in line.raw_text]
                if len(titles)!=1 or page.route.route!="NATIVE":
                    continue
                title,=titles
                for line in visible[visible.index(title)+1:]:
                    if len(result["note_spans"])>=96:
                        break
                    result["note_spans"].append(dict(text=line.raw_text,region=line.region.model_dump(mode="json"),
                        section=title.region.model_dump(mode="json"),heading=title.raw_text))
    except ContractError as error:
        result.update(status="FAILED", error=error.code)
    except Exception:
        result.update(status="FAILED", error="NATIVE_INSPECTION_ERROR")
    atomic_write(directory/"inspection.json", json.dumps(result).encode())
    return 0 if result["status"]=="OK" else 1


def run_window(ac, worker, auth, request, data, start, count, *, note_scope=None, statement=None):
    context = request.execution
    require_current_authorization(context, request.source.source_id.root, "process", auth)
    payload = request.model_dump_json().encode()
    parent = worker.inputs(f"window-{start}", {"source.pdf": data, "request.json": payload})
    remaining = context.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000, clock_id="host-monotonic")
    if not 0 < remaining <= 45_000:
        raise ContractError("DEADLINE_EXCEEDED")
    started = time.perf_counter()
    evidence = ac.execute(parent, worker.runtime, ["-I", "-B", str(worker.runtime/"profile_public_native.py"),
                        "--window-worker", str(parent), str(worker.catalog.root), str(start), str(count),
                        *([note_scope] if note_scope else []),*([statement] if statement else [])],
                          worker.active,remaining,deadline_ms=context.deadline.monotonic_ms)
    result = dict(start=start, count=count, wall_ms=(time.perf_counter()-started)*1000, worker=evidence)
    if evidence["trigger"] is not None or evidence["active_processes"]!=0:
        return result | dict(status="FAILED", error=evidence["trigger"] or "WORKER_NOT_RECLAIMED")
    if not (parent/"inspection.json").is_file():
        return result | dict(status="FAILED", error="MISSING_INSPECTION_RESPONSE")
    cap=256_000 if note_scope is not None else 64_000
    raw = read_bounded(parent/"inspection.json",cap,expected_root=parent)
    response = strict_json(raw,cap)
    if (response["request_sha256"]!=digest(payload) or response["source"]!=request.source.model_dump(mode="json")
            or (response["status"],evidence["exit_code"]) not in (("OK",0),("FAILED",1))):
        raise ContractError("STALE_NATIVE_RESULT")
    if response["status"]=="OK":
        if statement is not None and start==0:
            count=min(count,response["total_pages"])
            result["count"]=count
        page_keys = [(p["page"], p["page_id"]) for p in response["pages"]]
        if page_keys!=[(i+1,f"p-{request.source.revision_id.root}-{i}") for i in range(start,start+count)]:
            raise ContractError("INSPECTION_PAGE_IDENTITY_MISMATCH")
        if any((t["region"]["page"]["physical_number"],t["region"]["page"]["page_id"])!=(p["page"],p["page_id"])
               or t["region"]["page"]["source"]!=response["source"] for p in response["pages"]
               for t in p.get("table_locators",())):
            raise ContractError("INSPECTION_TABLE_SCOPE")
        if (note_scope is not None and (len(response["note_spans"])>96 or any(
                (span["region"]["page"]["physical_number"],span["region"]["page"]["page_id"]) not in page_keys
                for span in response["note_spans"]))):
            raise ContractError("INSPECTION_NOTE_SCOPE")
        bookmarks=response.get("bookmark_candidates",[])
        if (len(bookmarks)>256 or any(type(row["page"]) is not int or not 1<=row["page"]<=response["total_pages"]
                or row["kind"] not in HEADINGS for row in bookmarks)):
            raise ContractError("INSPECTION_BOOKMARK_SCOPE")
        labels=response.get("pdf_labels")
        if labels is not None and (type(labels) is not list or start!=0
                or len(labels)!=response["total_pages"] or len(labels)>1024
                or any(label is not None and (type(label) is not str or
                       not label.isascii() or not label.isdecimal() or not 0<int(label)<=999) for label in labels)):
            raise ContractError("INSPECTION_LABEL_SCOPE")
    if context.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000, clock_id="host-monotonic")==0:
        return result | dict(status="FAILED", error="DEADLINE_EXCEEDED")
    require_current_authorization(context, request.source.source_id.root, "process", auth)
    return result | response | {"inspection_sha256":digest(raw)}


def profile(source_root, windows):
    from evidence_runs import new_run, save
    from profile_m6 import BUDGET
    import p0_appcontainer as ac

    repo = Path(__file__).resolve().parents[1]
    temp = (Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    source_root = source_root.resolve(strict=True)
    if source_root.parent!=temp or not source_root.name.startswith("FinAgentPublicDev-"):
        raise ContractError("PUBLIC_DEV_SCRATCH_SCOPE")
    ac.verify_plain(source_root)
    with (repo/SOURCE_LIST).open(encoding="utf-8-sig",newline="") as stream:
        approved={r["filename"]:r for r in csv.DictReader(stream) if r["group"]=="DEV"}
    rows = strict_json(read_bounded(source_root/"acquisition.json",64_000,expected_root=source_root),64_000)
    entries = [r for r in rows if r["status"]=="ACQUIRED"]
    if (not entries or len({r["file"] for r in entries})!=len(entries)
            or any(r["file"] not in approved or approved[r["file"]]["url"]!=r["url"] for r in entries)):
        raise ContractError("PUBLIC_DEV_MANIFEST_SCOPE")

    run = new_run(repo,"m7")
    print(run.relative_to(repo),flush=True)
    root = source_root/("attempt-"+run.name[-12:])
    root.mkdir()
    report = dict(scope="owner-approved-public-DEV-technical-native-only",ocr_attempts=0,financial_admission=False,records=[])
    try:
        runtime, work, catalog_path, broker = (root/x for x in ("runtime","work","catalog","broker"))
        for folder in (work,catalog_path,broker):
            folder.mkdir()
        atomic_write(catalog_path/"manifest.json",json.dumps({"gold":False,"split":"development/regression",
                    "records":[{"sha256":row["sha256"]} for row in entries]}).encode())
        catalog = SyntheticCatalog(catalog_path)
        stage = ac.stage(runtime,native_only=True)
        tool = Path(__file__).read_bytes()
        atomic_write(runtime/"profile_public_native.py",tool)
        report["window_tool_sha256"] = digest(tool)
        report["runtime"] = [i for i in stage["files"] if i["relative"] in (
            "python.exe","Lib/site-packages/pypdfium2_raw/pdfium.dll","Lib/site-packages/finagent/native_pdf.py")]
        with ac.profile("FinAgent.PubNative."+run.name[-12:],run,report) as active:
            sid = active[1]
            ac.acl(root,"/grant:r",f"*{sid}:(RX)")
            for folder in (runtime,catalog_path):
                ac.acl(folder,"/grant:r",f"*{sid}:(OI)(CI)(RX)")
            ac.acl(work,"/grant:r",f"*{sid}:(OI)(CI)(M)")
            owner = ac.broker_sid()
            ac.acl(work,"/grant",f"*{owner}:(WO)")
            try:
                ac.acl(work,"/setintegritylevel","(OI)(CI)L")
            finally:
                ac.acl(work,"/remove:g",f"*{owner}")
            auth = ControlledAuthorizer()
            blobs = BlobStore(broker,auth,catalog)
            jobs = JobStore(broker,auth)
            for entry in entries:
                record = dict(entry,declared_period=approved[entry["file"]]["period"])
                report["records"].append(record)
                key = uuid.uuid4().hex
                ctx = ExecutionContext(tenant_id="public-dev-vn",principal_id="owner-dev-operator",request_id="req-"+key,
                    semantic_policy="public-native-development",authorizer_ref="local-public-development",source_tier="public",
                    deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+45000))
                auth.grant(ctx,"ingest","create")
                outcome = Ingestor(source_root,blobs).ingest(entry["file"],ctx)
                record["ingestion"] = dict(state=outcome.state,reason=outcome.reason)
                if outcome.source is None:
                    continue
                source = outcome.source
                if (source.sha256, source.byte_length)!=(entry["sha256"],entry["bytes"]):
                    raise ContractError("ACQUISITION_HASH_MISMATCH")
                record["revision"] = source.revision_id.root
                auth.grant(ctx,source.source_id.root,"read")
                auth.grant(ctx,source.source_id.root,"process")
                try:
                    request = WorkerRequest(source=source,execution=ctx,budget=BUDGET,limits=NativeLimits(),
                        attempt=AttemptRef(task_id="task-"+key,attempt_id="attempt-"+key,epoch=1,lease_id="lease-"+key,
                        owner_id="owner-dev-operator",source_revision=source.revision_id))
                    case = work/key
                    case.mkdir()
                    evidence = {}
                    worker = ac.Workers(case,runtime,active,catalog,broker,None,evidence)
                    if windows is None:
                        service = NativeService(blobs,jobs,worker)
                        job, result, _ = service.process(request,"baseline-"+source.sha256)
                        record["baseline"] = dict(state=job.state,error=job.error_code,worker=evidence["native"])
                        if result is not None:
                            record["pages"] = [summarize(p) for p in result.pages]
                    else:
                        data = blobs.read(source,ctx)
                        record["window"] = run_window(ac,worker,auth,request,data,*windows)
                finally:
                    auth.revoke(ctx,source.source_id.root,"read")
                    auth.revoke(ctx,source.source_id.root,"process")
    finally:
        ac.purge_owned(root,source_root)
        report["attempt_removed"] = not root.exists()
        save(run,"PUBLIC_NATIVE_PROFILE.json",report)


if __name__ == "__main__":
    if sys.argv[1:2]==["--window-worker"]:
        raise SystemExit(window_worker(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]),int(sys.argv[5]),
                                       note_scope=sys.argv[6] if len(sys.argv)>6 else None,
                                       statement=sys.argv[7] if len(sys.argv)>7 else None))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_root",type=Path)
    parser.add_argument("--window",type=int,nargs=2,metavar=("START_INDEX","COUNT"))
    args=parser.parse_args()
    profile(args.source_root,args.window)
