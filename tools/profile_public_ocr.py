"""Run observation-only OCR on a pinned local DEV page in the existing AppContainer."""
import argparse
from contextlib import ExitStack, contextmanager, nullcontext
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
import uuid

from evidence_runs import new_run, save
import p0_appcontainer as ac
from profile_m6 import BUDGET, ROOT
from profile_public_native import run_window
from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline, ExecutionContext, require_current_authorization
from finagent.contracts.geometry import Box, RasterProvenance, RegionRef
from finagent.contracts.native import NativeLimits, WorkerRequest
from finagent.contracts.ocr import OcrInspectionDispatch, OcrInstallation, OcrItem, OcrTask, OcrWorkerResponse
from finagent.local_store import (ControlledAuthorizer, SyntheticCatalog, atomic_write, digest, read_bounded,
                                  safe_path, source_for, strict_json)
from finagent.native_pdf import crop_raster
from finagent.ocr_permit import permit_scope, require_permit
from finagent.ocr_resources import LocalOcrResources
from finagent.ocr_telemetry import read_worker_stages
from finagent.registry import RegistryDocument, bundle_digest, load_registry_json
from finagent.statements import fingerprint
from finagent.table_structure import reconstruct


AUTHORITY = "owner-core-development-2026-12-05"
DATA_DIRECTORIES = frozenset({"FPT", "HPG", "MWG", "VNM"})
ENGINE_PINS = {
    "paddle-mobile": ("CAPABILITY_PADDLE_batch_raw_PSMNone.json", ("eng",), 25000),
    "tesseract-vie-eng": ("CAPABILITY_TESSERACT_batch_raw_PSMNone.json", ("vie", "eng"), 15000),
}
B01_SHA = "9faa0caa29c71548b776756182172cdb9cb03eaeaa2fdedcba66690e310a0abe"
B01_REVISION = "rev-bbd7544cb25f5cf9bc8f0945c3663537"
# Source-specific visual review bands, outside the financial mapping and admission path.
B01_REVIEW_BANDS = {6: ("accounting-basis-paragraph", 478, 566), 9: ("continuation", 409, 443),
                    10: ("asset-section", 103, 177), 11: ("lower-observed-page", 400, 700),
                    12: ("equity-and-capital-continuation", 66, 399)}


def export_b01_regions(packet, parent, page, window, entry):
    from finagent.ocr_adapters import decode_input

    raster = RasterProvenance.model_validate_json(json.dumps(window["raster"]))
    if (raster.page.source.sha256 != B01_SHA or raster.page.source.revision_id.root != B01_REVISION
            or raster.page.physical_index != page-1):
        raise ContractError("B01_ORACLE_SOURCE_MISMATCH")
    page_box = raster.source_coverage
    region = RegionRef.model_validate_json(json.dumps(window["pages"][0]["ocr_region_candidates"][0]))
    if region.page != raster.page:
        raise ContractError("B01_ORACLE_SOURCE_MISMATCH")
    item = OcrItem(item_id="oracle-window", region=region.model_copy(update={"bbox":page_box}),
                   printed_code=None, input_raster=raster, input_variant="raw")
    locators = entry.get("table_inspection", {}).get("b01_locators", [])
    selections = []
    if page in (9, 10, 11):
        headings = [Box.model_validate(row["region"]["bbox"]) for row in locators if row["kind"]=="statement"]
        if headings:
            # Include the two date/period columns even when OCR missed the header.
            y0, y1 = headings[0].y0-22, headings[0].y1+51
            selections.append(("header", y0, y1))
    for row in locators:
        if row["kind"] in ("statement", "date"):
            continue
        area = Box.model_validate(row["region"]["bbox"])
        selections.append((row["kind"]+"-"+str(row["line"]), area.y0-4, area.y1+4))
    if page in B01_REVIEW_BANDS:
        selections.append(B01_REVIEW_BANDS[page])
    selections = list(dict.fromkeys(selections))
    if len(selections)>24:
        raise ContractError("B01_ORACLE_REGION_LIMIT")
    raw = read_bounded(parent/"output"/f"page-{page-1}.png", BUDGET.temp_bytes, expected_root=parent)
    exported = []
    with decode_input(raw, item, BUDGET.max_inflight_pixels) as image:
        for label, y0, y1 in selections:
            box = Box(x0=page_box.x0, x1=page_box.x1, y0=y0, y1=y1)
            crop, proof = crop_raster(image, raster, box, clip=True)
            with crop, BytesIO() as stream:
                crop.save(stream, format="PNG")
                data = stream.getvalue()
            if digest(data) != proof.sha256:
                raise ContractError("B01_ORACLE_RASTER_HASH_MISMATCH")
            filename = f"page-{page:02}-{label}.png"
            with (packet/filename).open("xb") as target:
                target.write(data)
            exported.append(dict(file=filename, raster=proof.model_dump(mode="json")))
    return exported


def load_source(relative, sha, budget):
    data_root = ROOT/"data"
    path = safe_path(data_root, relative, must_exist=True)
    parts = path.relative_to(data_root).parts
    if len(parts)!=2 or parts[0] not in DATA_DIRECTORIES or path.suffix.casefold()!=".pdf":
        raise ContractError("PUBLIC_DEV_SOURCE_NOT_APPROVED")
    data = read_bounded(path, budget, expected_root=data_root)
    if digest(data)!=sha or not data.startswith(b"%PDF-"):
        raise ContractError("PUBLIC_DEV_SOURCE_PIN_MISMATCH")
    return data


def approved_model(engine):
    art = ROOT/"artifacts/ocr"
    decision = json.loads((art/"PUBLIC_DEV_RUNTIME_AUTHORITY.json").read_bytes())
    if decision["authority"]!=AUTHORITY or not decision["engines"][engine]["allowed"]:
        raise ContractError("PUBLIC_OCR_RIGHTS_NOT_CURRENT")
    for relative, sha in decision["reviewed_records"].items():
        if digest(safe_path(ROOT, relative, must_exist=True).read_bytes())!=sha:
            raise ContractError("PUBLIC_OCR_REVIEW_PIN_MISMATCH")
    prior = json.loads((art/ENGINE_PINS[engine][0]).read_bytes())
    installation = OcrInstallation.model_validate_json(json.dumps(prior["installation"]))
    if installation.engine_id.root!=engine:
        raise ContractError("INSTALLATION_ID_MISMATCH")
    registry_path = ROOT/"config/ocr.candidates.json"
    bundle = load_registry_json(registry_path.read_bytes()).bundle
    artifact_ids = {artifact.artifact_id for artifact in bundle.engine_artifacts(engine)}
    if any(a.rights_status=="REVOKED" for a in bundle.artifacts if a.artifact_id in artifact_ids):
        raise ContractError("ARTIFACT_RIGHTS_BLOCKED")
    bundle = bundle.model_copy(update={"artifacts": tuple(
        a.model_copy(update={"rights_status":"DEVELOPMENT_ONLY"}) if a.artifact_id in artifact_ids else a
        for a in bundle.artifacts)})
    pin = bundle_digest(bundle)
    installation = installation.model_copy(update={"registry_sha256":pin})
    return RegistryDocument(bundle=bundle,content_sha256=pin),installation,prior


def install_model(root, engine):
    registry,installation,prior=approved_model(engine)
    origin = Path(prior["root"])/"installations"/installation.installation_id
    ac.verify_plain(origin)
    directory = root/installation.installation_id
    directory.mkdir()
    for asset in installation.files:
        source = safe_path(origin, asset.relative_path, must_exist=True)
        raw = read_bounded(source, asset.byte_length, expected_root=origin)
        if len(raw)!=asset.byte_length or digest(raw)!=asset.sha256:
            raise ContractError("MODEL_FILE_HASH_MISMATCH")
        atomic_write(safe_path(directory, asset.relative_path), raw)
    if engine=="tesseract-vie-eng":
        license_path = ROOT/"cache/m2-acquisition/tessdata/LICENSE"
        atomic_write(directory/"tessdata/LICENSE", license_path.read_bytes())
    else:
        for name in ("detector", "recognizer"):
            notice = ROOT/"cache/m2-acquisition"/name/"README.md"
            atomic_write(directory/name/"README.md", notice.read_bytes())
    raw = installation.model_dump_json().encode()
    atomic_write(directory/"installation.json", raw)
    return registry,installation,digest(raw)


def staging_metrics(stage):
    return dict(runtime_stage_bytes=sum(row["bytes"] for row in stage["files"]),
                runtime_stage_files=len(stage["files"]),packages=stage["packages"],
                licenses_preserved=sum("license" in row["relative"].casefold() for row in stage["files"]),
                runtime_manifest_sha256=digest(json.dumps(stage,sort_keys=True).encode()))


@contextmanager
def prepared_paddle(run,report,*,followup_pins=(),paddle_only=False,with_tesseract=False):
    if paddle_only and (followup_pins or with_tesseract):
        raise ContractError("OCR_PREPARED_MODEL_PIN")
    from verified_runtime import RuntimeLease

    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    ac.profile_preflight(run,report)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    runtime,models=root/"r",root/"m"
    try:
        models.mkdir()
        began=time.perf_counter()
        installed=install_model(models,"paddle-mobile")
        tess=install_model(models,"tesseract-vie-eng") if with_tesseract else None
        report["cold_model_stage_ms"]=(time.perf_counter()-began)*1000
        phases=report.setdefault("cold_runtime_stage_phases_ms",{})
        started=time.perf_counter()
        with RuntimeLease(root) as lease:
            try:
                staged=ac.stage(runtime,phase_ms=phases,deadline=started+480,lease=lease,paddle_only=paddle_only)
                for name in ("profile_public_native.py","profile_local_intent.py"):
                    original=Path(__file__).with_name(name).read_bytes()
                    atomic_write(runtime/name,original)
                    if lease.file(runtime/name)!=digest(original):
                        raise ContractError("RUNTIME_TOOL_PIN")
                pins={}
                for _,install,install_sha in (installed,) if tess is None else (installed,tess):
                    pins.update({install.installation_id+"/"+file.relative_path:file.sha256 for file in install.files})
                    pins[install.installation_id+"/installation.json"]=install_sha
                for path,(directory,_) in lease.entries(models):
                    if not directory:
                        expected=pins.get(path.relative_to(models).as_posix())
                        actual=lease.file(path)
                        if expected is not None and actual!=expected:
                            raise ContractError("MODEL_FILE_HASH_MISMATCH")
                if time.perf_counter()>=started+480:
                    raise ContractError("RUNTIME_PREPARATION_DEADLINE")
                pin=lease.seal((runtime,models))
            finally:
                report["cold_runtime_stage_ms"]=(time.perf_counter()-started)*1000
            summary=staging_metrics(staged)
            stage_hashes={row["relative"]:row["sha256"] for row in staged["files"]}
            report.update(runtime_pin=pin,files=len(lease.files),directories=len(lease.inventory)-len(lease.files),
                          staged_bytes=summary["runtime_stage_bytes"],paddle_only=paddle_only)
            with (run/"VERIFIED_RUNTIME_INVENTORY.json").open("x",encoding="utf-8") as handle:
                json.dump(dict(runtime_pin=pin,stage=staged,entries={
                    p.relative_to(root).as_posix():sha for p,(_,sha) in sorted(lease.files.items())}),handle)
            license_pin=lease.files[runtime/"LICENSE.txt"][1]
            summary.update(runtime_inventory_sha256=fingerprint(stage_hashes),
                           hashes={name:stage_hashes[name] for name in followup_pins},
                           planner_tool_sha256=lease.files[runtime/"profile_local_intent.py"][1])
            if tess is not None:
                summary["interim_tesseract"]=tess
                summary["interim_native_pins"]=[row for row in staged["files"]
                    if row["relative"].endswith(("python.exe","pdfium.dll","native_pdf.py"))]
            del staged
            del stage_hashes
            lease.files.clear()
            catalog,work=root/"pc",root/"pw"
            catalog.mkdir()
            work.mkdir()
            canary=report.setdefault("runtime_write_canary",{})
            with worker_profile(root,runtime,catalog,work,run,"sealed",canary) as active:
                target=runtime/"LICENSE.txt"
                probe=("import hashlib,json,sys\nfrom pathlib import Path\n"
                       "p=Path(sys.argv[1]); sha=hashlib.sha256(p.read_bytes()).hexdigest()\n"
                       "try:\n with p.open('r+b'): denied=False\n"
                       "except PermissionError: denied=True\n"
                       "Path('result.json').write_text(json.dumps(dict(sha=sha,denied=denied)))\n")
                metrics=ac.execute(work,runtime,["-I","-B","-c",probe,str(target)],active,3000)
                checked=strict_json(read_bounded(work/"result.json",1024,expected_root=work),1024)
                canary.update(metrics=metrics,result=checked)
                if (metrics["exit_code"]!=0 or metrics["active_processes"]!=0 or not metrics["identity"]["appcontainer"]
                        or checked!={"sha":license_pin,"denied":True}):
                    raise ContractError("RUNTIME_LEASE_WORKER_WRITE")
            yield runtime,models,summary,lease,pin,installed
    finally:
        ac.purge_owned(root,temp)
        report["prepared_runtime_removed"]=not root.exists()


@contextmanager
def worker_profile(root, runtime, catalog, work, run, suffix, evidence, *, models=None):
    with ac.profile("FinAgent.PublicDev."+run.name[-12:]+"."+suffix, run, evidence,
                    intent=suffix.upper()+"_PROFILE_INTENT.json") as active:
        sid = active[1]
        started=time.perf_counter()
        ac.acl(root, "/grant:r", f"*{sid}:(RX)")
        shared=runtime.parent if runtime.parent!=root else None
        if shared is not None:
            ac.acl(shared,"/grant:r",f"*{sid}:(X)")
        for folder in (runtime, catalog) if models is None else (runtime, catalog, models):
            ac.acl(folder, "/grant:r", f"*{sid}:(OI)(CI)(RX)")
        ac.acl(work, "/grant:r", f"*{sid}:(OI)(CI)(M)")
        owner = ac.broker_sid()
        ac.acl(work, "/grant", f"*{owner}:(WO)")
        try:
            ac.acl(work, "/setintegritylevel", "(OI)(CI)L")
        finally:
            ac.acl(work, "/remove:g", f"*{owner}")
        evidence["acl_setup_ms"]=(time.perf_counter()-started)*1000
        try:
            yield active
        finally:
            if shared is not None:
                for folder in (runtime,shared) if models is None else (runtime,models,shared):
                    ac.acl(folder,"/remove:g",f"*{sid}")


def contextual_cells(task,readings,layout,rows,profile):
    from finagent.evidence_cells import crosses_cell_boundary,isolate_cell_words,lexical_comparison,rejoin_grouped_cell

    output=[]
    observations={o.item_id:o for o in readings}
    if set(observations)!={item.item_id for item in task.items} or len(observations)!=len(readings):
        raise ContractError("OCR_LAYOUT_SCOPE")
    for item in task.items:
        observation=observations[item.item_id]
        key=item.item_id.root
        row=rows[key]
        target=cell_window(row,item.input_raster)
        if layout is not None:
            words=tuple((w["text"],RegionRef.model_validate(w["region"])) for w in layout["spans"].get(key,()))
        else:
            parts=(observation.raw_text or "").split("\n")
            words=tuple(zip(parts,observation.detected_regions,strict=True)) if len(parts)==len(observation.detected_regions) else ()
        if len(words)>768 or any(type(text) is not str or len(text)>128 for text,_ in words):
            raise ContractError("OCR_LAYOUT_LIMIT")
        if any(not item.region.bbox.contains(region.bbox) for _,region in words):
            raise ContractError("OCR_LAYOUT_SCOPE")
        crossing=any(crosses_cell_boundary(ref,target) for _,ref in words)
        words=isolate_cell_words(words,target) if observation.status=="READ" else ()
        identity=dict(item_id=key, reading_id=observation.reading_id.root,
                      baseline_reading_id=row["reading_id"], target=target.model_dump(mode="json"),
                      segments=[ref.model_dump(mode="json") for _,ref in words],boundary_conflict=crossing)
        summary=None
        if words:
            subset=observation.model_copy(update={"raw_text":"\n".join(text for text,_ in words),
                                                   "detected_regions":tuple(ref for _,ref in words)})
            literal=words[0][0] if len(words)==1 else rejoin_grouped_cell(subset,item.input_raster)
            if literal is not None:
                summary=lexical_comparison(subset.model_copy(update={"raw_text":literal}),profile)
        output.append(identity | {"literal":summary})
    return output


def resegmented_rows(window,targets,recorded):
    from finagent.evidence_cells import resegment_cell

    rasters={r["page"]["physical_number"]:RasterProvenance.model_validate_json(json.dumps(r))
             for r in window.get("rasters") or (window["raster"],)}
    pending={decision["item_id"] for decision in recorded if decision["boundary_conflict"] and decision["literal"] is None}
    selected={}
    for number,target in targets.items():
        rows={}
        for key,row in target["rows"].items():
            if key not in pending:
                continue
            region=resegment_cell(RegionRef.model_validate(row["region"]),
                                  tuple(RegionRef.model_validate(peer) for peer in row["neighbor_regions"]),rasters[number])
            if region is not None:
                rows[key]=row|{"region":region.model_dump(mode="json"),"geometry_fenced":True}
        if rows:
            selected[number]=target|{"rows":rows}
    return selected


def observations(root, runtime, work, catalog, models, parent, request, window, engine,
                 registry, installation, installation_sha, active, auth, page_index, entry, *, center_strip,
                 cell_report, recovery=None, expanded=False, resampled=False, checkpoint_root=None,
                 target_rows=None,row_context=False,engine_wall_ms=None,heading_pages=(),symbol_inspection=False,
                 layout_only=False,verification_reserve_ms=2000,heading_fraction=.72):
    from finagent.ocr_adapters import decode_input

    prepare_started=time.perf_counter()
    if heading_fraction not in (.40,.72):
        raise ContractError("OCR_HEADING_BATCH_SCOPE")
    context = request.execution
    source = request.source
    if layout_only and (not row_context or not target_rows or checkpoint_root is None
                        or engine!="tesseract-vie-eng"):
        raise ContractError("OCR_LAYOUT_ONLY_SCOPE")
    require_current_authorization(context, source.source_id.root, "read", auth)
    require_current_authorization(context, source.source_id.root, "process", auth)
    rasters=window.get("rasters") or (window["raster"],)
    raster = RasterProvenance.model_validate_json(json.dumps(rasters[0]))
    if raster.page.source!=source or raster.page.physical_index!=page_index:
        raise ContractError("INSPECTION_RASTER_IDENTITY_MISMATCH")
    candidates = [RegionRef.model_validate_json(json.dumps(row)) for row in window["pages"][0]["ocr_region_candidates"]]
    if not candidates:
        raise ContractError("OCR_REGION_NOT_FOUND")
    region = candidates[0]
    if region.page!=raster.page:
        raise ContractError("INSPECTION_RASTER_IDENTITY_MISMATCH")
    if center_strip:
        bounds = region.bbox
        # Bounded diagnostic after the full-area native SDK failure, with the same PDF and DPI.
        strip = Box(x0=bounds.x0+bounds.width*0.15, x1=bounds.x1-bounds.width*0.15,
                    y0=bounds.y0+bounds.height*0.40, y1=bounds.y1-bounds.height*0.40)
        region = region.model_copy(update={"bbox":strip})
    raw = read_bounded(parent/"output"/f"page-{page_index}.png", BUDGET.temp_bytes, expected_root=parent)
    page_region = region.model_copy(update={"bbox":raster.source_coverage})
    item = OcrItem(item_id="window-"+raster.page.page_id.root, region=page_region, printed_code=None,
                   input_raster=raster, input_variant="raw")
    requested = [(item.item_id.root,region)]
    cell_rows={}
    if cell_report is not None:
        cell_rows=select_candidate_cells(cell_report,window,source,raster,resampled=resampled)
        neighbors=tuple(cell_rows.values())
        if recovery is not None:
            from finagent.evidence_cells import recovery_targets

            pending=recovery_targets(recovery["body"],cell_rows,source.model_dump(mode="json"),page_index+1)
            cell_rows={identifier:cell_rows[identifier] for identifier in pending}
            if not cell_rows:
                raise ContractError("CELL_RECOVERY_NO_CONFLICT")
            entry["comparison_sha256"]=recovery["sha256"]
        requested=[(identifier,cell_window(row,raster,neighbors=neighbors if expanded and not resampled else ()))
                   for identifier,row in cell_rows.items()]
        entry["table_profile_sha256"]=cell_report["sha256"]
    items,blobs=[],{}
    if target_rows is not None:
        pins={entry["sha256"] for entry in target_rows.values()}
        if len(pins)!=1 or len(target_rows)!=len(rasters):
            raise ContractError("B01_RECOVERY_BATCH")
        entry["table_profile_sha256"]=next(iter(pins))
        for offset,body in enumerate(rasters):
            source_raster=RasterProvenance.model_validate_json(json.dumps(body))
            index=page_index+offset
            if source_raster.page.source!=source or source_raster.page.physical_index!=index:
                raise ContractError("INSPECTION_RASTER_IDENTITY_MISMATCH")
            rows=target_rows[index+1]["rows"]
            if set(rows)&set(cell_rows):
                raise ContractError("B01_RECOVERY_BATCH")
            cell_rows.update(rows)
            sample=RegionRef.model_validate_json(json.dumps(next(iter(rows.values()))["region"]))
            page_item=OcrItem(item_id=f"window-{index}",region=sample.model_copy(update={"bbox":source_raster.source_coverage}),
                              printed_code=None,input_raster=source_raster,input_variant="raw")
            page_bytes=raw if offset==0 else read_bounded(parent/"output"/f"page-{index}.png",
                                                         BUDGET.temp_bytes,expected_root=parent)
            with decode_input(page_bytes,page_item,BUDGET.max_inflight_pixels) as image:
                for identifier,row in rows.items():
                    if row.get("parent_raster_sha256",source_raster.sha256)!=source_raster.sha256:
                        raise ContractError("OCR_INSPECTION_PARENT_RASTER_PIN")
                    geometry={"region":row["context_region"]} if row_context else row
                    area=(RegionRef.model_validate(geometry["region"]) if row.get("geometry_fenced") else
                          cell_window(geometry,source_raster,neighbors=() if row_context else tuple(rows.values())))
                    if row.get("trim_rules"):
                        area=trim_cell_rules(image,source_raster,area)
                        if area is None:
                            entry.setdefault("rule_geometry_unresolved",[]).append(identifier)
                            del cell_rows[identifier]
                            continue
                    bound,data=bind_crop(image,page_bytes,source_raster,area,identifier)
                    if row.get("expected_crop") is not None and row["expected_crop"]!=bound.input_raster.sha256:
                        raise ContractError("OCR_INSPECTION_CROP_PIN")
                    if row.get("verify_ink_border"):
                        with decode_input(data,bound,BUDGET.max_inflight_pixels) as cropped:
                            border=ink_border_status(cropped)
                        entry.setdefault("ink_border",{})[identifier]=border
                        if border!="FOREGROUND_INTERIOR":
                            entry.update(status="BLOCKED",error="OCR_GLYPH_BOUNDARY_UNRESOLVED")
                            return
                    items.append(bound)
                    blobs[bound.input_raster.sha256+".png"]=data
    elif heading_pages:
        indices=tuple(heading_pages)
        if (engine!="tesseract-vie-eng" or len(indices)>3 or len(set(indices))!=len(indices)
                or any(not page_index<=index<page_index+len(rasters) for index in indices)
                or center_strip or cell_report is not None or recovery is not None):
            raise ContractError("OCR_HEADING_BATCH_SCOPE")
        for index in indices:
            source_raster=RasterProvenance.model_validate_json(json.dumps(rasters[index-page_index]))
            candidates=window["pages"][index-page_index]["ocr_region_candidates"]
            if source_raster.page.source!=source or source_raster.page.physical_index!=index or not candidates:
                raise ContractError("INSPECTION_RASTER_IDENTITY_MISMATCH")
            preferred=max((RegionRef.model_validate(candidate) for candidate in candidates),
                          key=lambda area:area.bbox.width*area.bbox.height)
            if preferred.page!=source_raster.page:
                raise ContractError("INSPECTION_RASTER_IDENTITY_MISMATCH")
            bounds=preferred.bbox
            transform=source_raster.transform
            points=[transform.apply(x,y) for x in (bounds.x0,bounds.x1) for y in (bounds.y0,bounds.y1)]
            x0,x1=min(x for x,_ in points),max(x for x,_ in points)
            y0,y1=min(y for _,y in points),max(y for _,y in points)
            inverse=transform.inverse()
            # Keep middle-page TOC rows in the same bounded navigation attempt.
            corners=[inverse.apply(x,y) for x in (x0,x1) for y in (y0,y0+(y1-y0)*heading_fraction)]
            header=preferred.model_copy(update={"bbox":Box(x0=max(bounds.x0,min(x for x,_ in corners)),
                x1=min(bounds.x1,max(x for x,_ in corners)),y0=max(bounds.y0,min(y for _,y in corners)),
                y1=min(bounds.y1,max(y for _,y in corners)))})
            full=OcrItem(item_id=f"heading-{index+1}",region=preferred.model_copy(update={"bbox":source_raster.source_coverage}),
                         printed_code=None,input_raster=source_raster,input_variant="raw")
            page_bytes=raw if index==page_index else read_bounded(parent/"output"/f"page-{index}.png",
                                                                  BUDGET.temp_bytes,expected_root=parent)
            with decode_input(page_bytes,full,BUDGET.max_inflight_pixels) as image:
                bound,data=bind_crop(image,page_bytes,source_raster,header,full.item_id.root)
            items.append(bound)
            blobs[bound.input_raster.sha256+".png"]=data
        entry["heading_items"]=[dict(item_id=bound.item_id.root,geometry=bound.region.model_dump(mode="json"),
                                     input_sha256=bound.input_raster.sha256) for bound in items]
    else:
        with decode_input(raw, item, BUDGET.max_inflight_pixels) as image:
            for identifier,area in requested:
                bound,data=bind_crop(image,raw,raster,area,identifier)
                if recovery is not None and (bound.input_raster.sha256==pending[identifier])==expanded:
                    raise ContractError("CELL_RECOVERY_NO_PROGRESS" if expanded else "CELL_RECOVERY_BASELINE_CHANGED")
                items.append(bound)
                blobs[bound.input_raster.sha256+".png"]=data
    if not items:
        raise ContractError("OCR_CELL_RULE_GEOMETRY_UNRESOLVED")
    entry["input_pixels"]=sum(bound.input_raster.width*bound.input_raster.height for bound in items)
    item=items[0]
    raster=item.input_raster
    if sum(i.input_raster.width*i.input_raster.height for i in items)>BUDGET.max_inflight_pixels:
        raise ContractError("OCR_INPUT_BUDGET_EXCEEDED")
    entry["crop_and_input_preparation_ms"]=(time.perf_counter()-prepare_started)*1000
    permit_started=time.perf_counter()
    resources = LocalOcrResources(root/"ledger", BUDGET.model_copy(update={"ram_bytes":512000000,"max_attempts":4}),
                                  coordinator_ram_reserve=128000000)
    parent_key = request.attempt.attempt_id.root
    resources.open_parent(parent_key, request.budget, context.deadline)
    task_id = "ocr-"+uuid.uuid4().hex
    fingerprint=digest(json.dumps([engine,list(blobs)]).encode())
    lease = resources.acquire(parent_key, task_id, source.revision_id, fingerprint)
    now = time.monotonic_ns()//1_000_000
    utc = time.time_ns()//1_000_000
    deadline = Deadline(clock_id="host-monotonic", monotonic_ms=min(context.deadline.monotonic_ms-verification_reserve_ms,
                        now+(engine_wall_ms or ENGINE_PINS[engine][2])))
    task = OcrTask(task_id=task_id, source=source, engine_id=installation.engine_id, attempt=lease.attempt,
                   deadline=deadline, kind="cell" if cell_rows and not row_context else "region",
                   items=tuple(items), languages=ENGINE_PINS[engine][1],
                   parent_attempt=request.attempt, parent_result_sha256=window["inspection_sha256"],
                   parent_job_revision=1)
    if symbol_inspection and (engine!="tesseract-vie-eng" or task.kind!="cell" or len(items)>8 or checkpoint_root is None):
        raise ContractError("OCR_SYMBOL_INSPECTION_SCOPE")
    dispatch = OcrInspectionDispatch(task=task, lease=lease, execution=context, parent_job_id=parent_key,
                                     installation_id=installation.installation_id, registry_sha256=registry.content_sha256)
    session = uuid.uuid4().hex
    pins = dict(session=session, host_pid=os.getpid(), installation_sha256=installation_sha,
                catalog_sha256=catalog.manifest_sha256,
                runtime_sha256=digest(read_bounded(runtime/"python.exe", 2_000_000)))
    receipt = permit_scope(dispatch, **pins)
    receipt.update(owner_approval_ref=AUTHORITY, issued_monotonic_ms=now,
                   expires_monotonic_ms=context.deadline.monotonic_ms, issued_utc_ms=utc,
                   expires_utc_ms=utc+context.deadline.monotonic_ms-now)
    permit = json.dumps(receipt, sort_keys=True).encode()
    payload = dispatch.model_dump_json().encode()
    permit_id = "ocr-permit-"+digest(permit)
    resources.bind_dispatch(lease, digest(payload))
    child = ac.Workers(work, runtime, active, catalog, root, registry.bundle, {})
    task_dir="ocr-recovery" if expanded else "ocr"
    entry["permit_and_dispatch_preparation_ms"]=(time.perf_counter()-permit_started)*1000
    broker_started=time.perf_counter()
    attempt_path = child.inputs(task_dir, {"dispatch.json":payload, "registry.json":registry.model_dump_json().encode(),
                                "permit.json":permit, **blobs})
    entry["broker_ms"]=(time.perf_counter()-broker_started)*1000
    auth.grant(context, permit_id, "ocr-inference")
    active_processes = None
    outcome = "FAILED"
    try:
        require_current_authorization(context, permit_id, "ocr-inference", auth)
        require_permit(permit, dispatch, **pins)
        resources.require_dispatch(lease, digest(payload))
        remaining = deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000, clock_id="host-monotonic")
        if not remaining:
            raise ContractError("DEADLINE_EXCEEDED")
        resources.started(lease)
        started = time.perf_counter()
        entry["execution_stage"]="PROCESS_LAUNCH"
        worker = ac.execute(attempt_path, runtime,
            ["-I", "-B", "-m", "finagent.ocr_worker_main", str(attempt_path), str(models), str(catalog.root),
             *(["--symbols"] if symbol_inspection else [])],
            active, remaining, ocr=True, permit_session=session,measure_rss=symbol_inspection,
            deadline_ms=deadline.monotonic_ms)
        active_processes = worker["active_processes"]
        entry.update(worker=worker, wall_ms=(time.perf_counter()-started)*1000, input_sha256=raster.sha256,
                     width=raster.width, height=raster.height, installation_sha256=installation_sha,
                     dispatch_sha256=digest(payload), permit_sha256=digest(permit),
                     parent_deadline_ms=context.deadline.monotonic_ms,ocr_task_deadline_ms=deadline.monotonic_ms,
                     raster=raster.model_dump(mode="json"), item_region=item.region.model_dump(mode="json"),
                     requested_region=region.model_dump(mode="json"))
        entry["stages"] = read_worker_stages(attempt_path, len(items))
        stages={marker["stage"] for marker in entry["stages"]}
        entry["execution_stage"]=("INFERENCE" if "inference_start" in stages else
                                  "INFERENCE_STARTUP" if "permit_validated" in stages else
                                  "WORKER_READY" if "worker_ready" in stages else "PROCESS_STARTED")
        path = attempt_path/"diagnostic.json"
        if path.is_file():
            entry["diagnostic"] = json.loads(read_bounded(path, 64_000, expected_root=attempt_path))
        if worker["trigger"] is not None or worker["exit_code"]!=0 or active_processes!=0:
            exit_error = "OCR_NATIVE_ACCESS_VIOLATION" if worker["exit_code"]==0xC0000005 else "OCR_WORKER_EXIT"
            entry.update(status="FAILED", error=worker["trigger"] or exit_error)
            return
        require_current_authorization(context, permit_id, "ocr-inference", auth)
        require_current_authorization(context, source.source_id.root, "process", auth)
        require_permit(permit, dispatch, **pins)
        resources.require_dispatch(lease, digest(payload))
        response_bytes=read_bounded(attempt_path/"response.json",1_000_000,expected_root=attempt_path)
        response = OcrWorkerResponse.model_validate_json(response_bytes)
        if response.dispatch_sha256!=digest(payload) or response.attempt!=lease.attempt:
            raise ContractError("STALE_OCR_RESULT")
        outcome = response.status
        entry.update(status=outcome, error=response.error_code, inference=response.inference_executed,
                     profile=response.profile)
        if response.result is not None:
            registry.bundle.validate_observation_refs(task, response.result)
            readings = response.result.observations
            entry["readings"] = [dict(reading_id=o.reading_id.root,item_id=o.item_id.root,input_sha256=o.input_sha256,
                                      status=o.status, error=o.error.code if o.error else None,
                                      chars=len(o.raw_text or ""), detected_regions=len(o.detected_regions),
                                      ancestry=o.ancestry.model_dump(mode="json"),
                                      regions=[r.model_dump(mode="json") for r in o.detected_regions],
                                      raw_sha256=digest(o.raw_text.encode()) if o.raw_text is not None else None)
                                 for o in readings]
            if cell_rows and not row_context:
                from finagent.evidence_cells import lexical_comparison,rejoin_grouped_cell

                entry["cell_verification"]=[
                    dict(item_id=o.item_id.root,input_sha256=o.input_sha256,row=cell_rows[o.item_id.root]["row"],
                         column=cell_rows[o.item_id.root]["column"],geometry=o.region.model_dump(mode="json"),
                         source_candidate=cell_rows[o.item_id.root]["reading_id"],
                         engine=o.engine_id.root,recognizer_sha256=o.ancestry.artifact_sha256,status=o.status,
                         literal=lexical_comparison(o,registry.bundle.numeric_profiles[0]))
                    for o in readings]
                if target_rows is not None:
                    by_item={i.item_id:i.input_raster for i in items}
                    entry["fragment_recovery"]=[
                        dict(item_id=o.item_id.root,reading_id=o.reading_id.root,
                             literal_sha256=digest(literal.encode()))
                        for o in readings if (literal:=rejoin_grouped_cell(o,by_item[o.item_id])) is not None]
            layout_path=attempt_path/"layout.json"
            if layout_path.is_file():
                layout_bytes=read_bounded(layout_path,1_000_000,expected_root=attempt_path)
                layout=strict_json(layout_bytes,1_000_000)
                if layout["dispatch_sha256"]!=digest(payload) or set(layout["spans"])-{i.item_id.root for i in items}:
                    raise ContractError("OCR_LAYOUT_SCOPE")
            else:
                layout=None
            if layout is not None and not row_context and not heading_pages:
                words=tuple((row["text"],RegionRef.model_validate_json(json.dumps(row["region"])))
                            for row in layout["spans"].get(item.item_id.root,()))
                if len(words)>768 or any(type(text) is not str or len(text)>128 for text,_ in words):
                    raise ContractError("OCR_LAYOUT_LIMIT")
                lines,headers,cells=reconstruct(words,item.region,item.input_raster.transform)
                from finagent.b01_evidence import locate
                proofs={}
                def proof_keys(binding):
                    keys=[]
                    for evidence in binding.evidence:
                        value_sha=digest(evidence.asserted_value.encode())
                        key=evidence.field+":"+evidence.evidence.evidence_id+":"+value_sha[:16]
                        proofs[key]=dict(field=evidence.field,level=evidence.level,
                           value_sha256=value_sha,
                           region=evidence.evidence.region.model_dump(mode="json"))
                        keys.append(key)
                    return keys

                entry["table_inspection"]=dict(words=len(words),rows=len(lines),headers=headers,
                    b01_locators=locate(lines,headers,item.region),
                    binding_evidence=proofs,
                    candidate_cells=[dict(region=ref.model_dump(mode="json"),reading_id=readings[0].reading_id.root,
                        literal_sha256=digest(text.encode()), row=binding.row_id,column=binding.column_id,
                        binding_state=binding.state,ambiguities=binding.ambiguities,scope=binding.scope,
                        currency=binding.currency,scale=binding.unit_multiplier.value if binding.unit_multiplier else None,
                        header_path=binding.header_path,proofs=proof_keys(binding)) for text,ref,binding in cells])
            if checkpoint_root is not None:
                files={"dispatch":payload,"response":response_bytes}
                if symbol_inspection:
                    from finagent.evidence_cells import reconstruct_grouped_symbols

                    symbol_bytes=read_bounded(attempt_path/"symbols.json",128_000,expected_root=attempt_path)
                    symbols=strict_json(symbol_bytes,128_000)
                    expected={o.item_id.root:o for o in readings if o.status=="READ"}
                    if symbols["dispatch_sha256"]!=digest(payload) or set(symbols["readings"])!=set(expected):
                        raise ContractError("OCR_SYMBOL_CHECKPOINT_SCOPE")
                    rasters_by_item={item.item_id.root:item.input_raster for item in items}
                    entry["symbol_inspection"]=[]
                    entry["symbol_crops"]={}
                    for key,packet in symbols["readings"].items():
                        o=expected[key]
                        glyphs=packet["symbols"]
                        if (packet["reading_id"],packet["input_sha256"])!=(o.reading_id.root,o.input_sha256) or (
                                not isinstance(glyphs,list) or len(glyphs)>128 or any(not isinstance(g,dict) for g in glyphs)):
                            raise ContractError("OCR_SYMBOL_CHECKPOINT_SCOPE")
                        literal=reconstruct_grouped_symbols(o,rasters_by_item[key],glyphs)
                        entry["symbol_inspection"].append(dict(item=key,reading_id=o.reading_id.root,input_sha256=o.input_sha256,
                            symbol_count=len(glyphs),reconstruction_sha256=digest(literal.encode()) if literal else None,
                            status="CANDIDATE" if literal else "UNRESOLVED"))
                        name=o.input_sha256+".png"
                        pixels=blobs[name]
                        if len(pixels)>1_000_000 or digest(pixels)!=o.input_sha256:
                            raise ContractError("OCR_SYMBOL_CROP_PIN")
                        if name not in entry["symbol_crops"]:
                            with (checkpoint_root/name).open("xb") as handle:
                                handle.write(pixels)
                                handle.flush()
                                os.fsync(handle.fileno())
                        entry["symbol_crops"][name]=o.input_sha256
                    files["symbols"]=symbol_bytes
                if layout is not None:
                    files["layout"]=layout_bytes
                if cell_rows:
                    files["registry"]=registry.model_dump_json().encode()
                pins={}
                for name,body in files.items():
                    filename=f"page-{page_index+1:02}-{name}.json"
                    with (checkpoint_root/filename).open("xb") as handle:
                        handle.write(body)
                        handle.flush()
                        os.fsync(handle.fileno())
                    pins[name]={"file":filename,"sha256":digest(body)}
                entry["inspection_checkpoint"]=pins
                entry["execution_stage"]="CHECKPOINT_COMMITTED"
            if row_context and not layout_only:
                entry["row_context"]=contextual_cells(task,readings,layout,cell_rows,registry.bundle.numeric_profiles[0])
            return readings
    finally:
        auth.revoke(context, permit_id, "ocr-inference")
        entry["permit_revoked"] = not auth.authorize(context, permit_id, "ocr-inference").allowed
        if active_processes==0:
            resources.finish(lease, outcome, active_processes=active_processes)


def profile(relative, sha, page, engine, *, center_strip=False, cell_report=None, recovery=None,
            recovery_dpi=None, related_pages=(), b01_oracle=False, target_rows=None,
            capture_checkpoint=False, render_dpi=135,row_context=False,resegment=False,verified_reopen=False,prepared=None,
            symbol_inspection=False):
    auto_route=engine=="auto"
    if auto_route:
        if any((center_strip,cell_report,recovery,recovery_dpi,related_pages,b01_oracle,target_rows,
                row_context,resegment,verified_reopen,prepared)):
            raise ContractError("PUBLIC_DEV_AUTO_ROUTE_SCOPE")
        engine="tesseract-vie-eng"
    if resegment and (not row_context or not capture_checkpoint or not target_rows or len(target_rows)!=1):
        raise ContractError("OCR_CELL_RESEGMENT_SCOPE")
    prior_smoke=(sha==B01_SHA and target_rows
                 and {key for row in target_rows.values() for key in row["rows"]}=={"b01-100-1","b01-200-1"})
    fenced_cells=(target_rows and len(target_rows)==1 and all(
        row.get("geometry_fenced") is True for target in target_rows.values() for row in target["rows"].values()))
    if symbol_inspection and (engine!="tesseract-vie-eng" or auto_route or not fenced_cells or row_context or not capture_checkpoint):
        raise ContractError("OCR_SYMBOL_INSPECTION_SCOPE")
    if verified_reopen and (engine!="paddle-mobile" or not (prior_smoke or fenced_cells)
            or recovery is not None or b01_oracle or row_context):
        raise ContractError("OCR_PREPARED_PROFILE_SCOPE")
    if prepared is not None and (engine!="paddle-mobile" or not fenced_cells or recovery is not None or row_context):
        raise ContractError("OCR_PREPARED_PROFILE_SCOPE")
    began=time.perf_counter()
    limits = NativeLimits(render_dpi=render_dpi)
    data = load_source(relative, sha, limits.max_source_bytes)
    run = new_run(ROOT, "m7")
    print(run.relative_to(ROOT), flush=True)
    temp = (Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    if b01_oracle and (sha!=B01_SHA or page!=9 or set(related_pages) not in ({6,10,11},{6,10,11,12})
                       or engine!="tesseract-vie-eng" or center_strip or cell_report or recovery):
        raise ContractError("B01_ORACLE_SCOPE_MISMATCH")
    oracle_packet = temp/("FinAgent-B01-Oracle-"+run.name[-12:]) if b01_oracle else None
    packet=oracle_packet or (temp/("FinAgent-DEV-OCR-"+run.name[-12:]) if capture_checkpoint else None)
    root = temp/("attempt-"+run.name[-12:])
    root.mkdir()
    report = dict(scope="public-dev-ocr-inspection", source_path=relative, source_sha256=sha,
                  bytes=len(data), page=page, engine=engine, financial_admission=False,
                  command=[sys.executable,"-B",*sys.argv], runner_sha256=digest(Path(__file__).read_bytes()),
                  run=run.relative_to(ROOT).as_posix(),
                  region_selection=("checkpoint-row-context" if row_context else "checkpoint-cell-recovery" if target_rows else "candidate-row-cells" if cell_report else
                                    "center-strip-diagnostic" if center_strip else "native-route-candidate"))
    if auto_route:
        report.update(requested_engine="auto",routing="NATIVE_INSPECTION_PENDING",ocr_attempts=0)
    auth = ControlledAuthorizer()
    report.update(staging_passes=0,render_dpi=render_dpi)
    if verified_reopen:
        report.update(runtime_preparation="verified-reopen",preparation_cap_ms=480000,
                      worker_cap_ms=35000 if prior_smoke else ENGINE_PINS[engine][2],
                      parent_cap_ms=45000,verification_reserve_ms=2000)
    profiles=ExitStack()
    try:
        ac.profile_preflight(run,report)
        runtime, native, ocr, catalog_root, models = (root/p for p in ("r", "n", "o", "c", "m"))
        for path in (native, ocr, catalog_root):
            path.mkdir()
        atomic_write(catalog_root/"manifest.json", json.dumps({"gold":False,"split":"development/regression",
                     "ocr_scope":"public_dev_inspection",
                     "records":[{"sha256":sha}]}).encode())
        catalog = SyntheticCatalog(catalog_root)
        if prepared is not None:
            runtime,models,stage,lease,pin,(registry,installation,install_sha)=prepared
            current_doc,current_install,_=approved_model(engine)
            if current_doc!=registry or current_install!=installation:
                raise ContractError("OCR_PREPARED_MODEL_PIN")
            staged_at=time.perf_counter()
            lease.require(pin)
            report.update(runtime_pin=pin,runtime_preparation="sealed-reuse",
                          runtime_stage_ms=(time.perf_counter()-staged_at)*1000,
                          installation=installation.model_dump(mode="json"))
        elif engine!="native" and not auto_route:
            models.mkdir()
            model_start=time.perf_counter()
            registry, installation, install_sha = install_model(models, engine)
            report["installation"] = installation.model_dump(mode="json")
            report["model_stage_ms"]=(time.perf_counter()-model_start)*1000
        if prepared is None:
            staged_at = time.perf_counter()
            report["runtime_stage_phases_ms"]={}
            stage = ac.stage(runtime,native_only=engine=="native",tesseract_only=engine=="tesseract-vie-eng",
                             phase_ms=report["runtime_stage_phases_ms"],verify_reopened=verified_reopen,
                             deadline=staged_at+480)
            report["staging_passes"]=1
            report["runtime_stage_ms"] = (time.perf_counter()-staged_at)*1000
            tool = Path(__file__).with_name("profile_public_native.py")
            atomic_write(runtime/tool.name, tool.read_bytes())
        if prepared is None:
            report.update(staging_metrics(stage))
        else:
            report.update({key:value for key,value in stage.items()
                           if key not in {"hashes","runtime_inventory_sha256","planner_tool_sha256"}})
        report["native_profile"]={}
        native_isolation=profiles.enter_context(worker_profile(root,runtime,catalog_root,native,run,"native",report["native_profile"]))
        ocr_isolation=None
        if engine!="native" and not auto_route:
            report["ocr_profile"]={}
            ocr_isolation=profiles.enter_context(worker_profile(root,runtime,catalog_root,ocr,run,"ocr",report["ocr_profile"],models=models))
        ctx = ExecutionContext(tenant_id="public-dev-vn", principal_id="owner-dev-operator",
            request_id="req-"+uuid.uuid4().hex, semantic_policy="public-native-development",
            authorizer_ref=AUTHORITY, source_tier="public",
            deadline=Deadline(clock_id="host-monotonic", monotonic_ms=time.monotonic_ns()//1_000_000+45000))
        source = source_for(data, ctx.tenant_id)
        report["source"] = source.model_dump(mode="json")
        attempt = AttemptRef(task_id="task-"+uuid.uuid4().hex, attempt_id="attempt-"+uuid.uuid4().hex,
            epoch=1, lease_id="lease-"+uuid.uuid4().hex, owner_id=ctx.principal_id.root, source_revision=source.revision_id)
        request = WorkerRequest(source=source, execution=ctx, budget=BUDGET, limits=limits, attempt=attempt)
        for operation in ("read", "process"):
            auth.grant(ctx, source.source_id.root, operation)
        try:
            if target_rows is not None:
                batch_pages=(page,*related_pages)
                if batch_pages!=tuple(range(page,page+len(batch_pages))) or set(batch_pages)!=set(target_rows):
                    raise ContractError("B01_RECOVERY_BATCH")
                report["batch_pages"]=batch_pages
            worker = ac.Workers(native, runtime, native_isolation, catalog, root, None, {})
            window = run_window(ac, worker, auth, request, data, page-1,len(target_rows) if target_rows else 1)
            report["native"] = window
            use_ocr=window["status"]=="OK" and engine!="native"
            if auto_route and not use_ocr:
                report["routing"]="NATIVE_INCOMPLETE"
            if auto_route and use_ocr:
                inspected,=window["pages"]
                route=inspected["route"]
                candidates=bool(inspected["ocr_region_candidates"])
                if route=="NATIVE" and candidates:
                    raise ContractError("PUBLIC_DEV_NATIVE_ROUTE_CONFLICT")
                use_ocr=route in {"SCANNED","HYBRID","AMBIGUOUS"} and candidates
                report["routing"]=("OCR_SELECTED" if use_ocr else "NATIVE_SUFFICIENT" if route=="NATIVE"
                                   else "UNRESOLVED_NO_OCR_REGION")
                if use_ocr:
                    # Select the reviewed inspection engine only after native routing.
                    models.mkdir()
                    model_start=time.perf_counter()
                    registry,installation,install_sha=install_model(models,engine)
                    report.update(installation=installation.model_dump(mode="json"),
                                  model_stage_ms=(time.perf_counter()-model_start)*1000)
            if packet is not None and (not auto_route or use_ocr):
                packet.mkdir()
                ac.verify_plain(packet)
                report["local_checkpoint_packet"]=str(packet)
            if oracle_packet is not None:
                if source.revision_id.root!=B01_REVISION:
                    raise ContractError("B01_ORACLE_SOURCE_MISMATCH")
                report["oracle_regions"] = []
            if use_ocr:
                report["ocr"]={}
                isolation=(worker_profile(root,runtime,catalog_root,ocr,run,"ocr",report.setdefault("ocr_profile",{}),models=models)
                           if auto_route else nullcontext(ocr_isolation))
                with isolation as profile:
                    if auto_route:
                        report["ocr_attempts"]=1
                    readings = observations(root, runtime, ocr, catalog, models, native/f"window-{page-1}", request,
                                            window, engine, registry, installation, install_sha, profile, auth, page-1,
                                            report["ocr"],center_strip=center_strip,cell_report=cell_report,recovery=recovery,
                                            checkpoint_root=packet,target_rows=target_rows,row_context=row_context,
                                            engine_wall_ms=35000 if verified_reopen and prior_smoke else None,
                                            symbol_inspection=symbol_inspection)
                    if readings:
                        add_context_hints(report["ocr"], readings)
                    if oracle_packet is not None:
                        report["oracle_regions"].extend(export_b01_regions(oracle_packet,native/f"window-{page-1}",
                            page,window,report["ocr"]))
                    if resegment and report["ocr"].get("row_context") and report["ocr"]["worker"]["active_processes"]==0:
                        pending=resegmented_rows(window,target_rows,report["ocr"]["row_context"])
                        if pending and time.monotonic_ns()//1_000_000+2000<ctx.deadline.monotonic_ms:
                            subpacket=packet/"resegmented"
                            subpacket.mkdir()
                            report["resegmentation"]=dict(reason="OCR_CELL_BOUNDARY_CONFLICT",attempt_limit=BUDGET.max_attempts,
                                                          checkpoint_packet=str(subpacket),ocr={})
                            observations(root,runtime,ocr,catalog,models,native/f"window-{page-1}",request,window,engine,
                                         registry,installation,install_sha,profile,auth,page-1,report["resegmentation"]["ocr"],
                                         center_strip=False,cell_report=None,expanded=True,checkpoint_root=subpacket,target_rows=pending)
                    if recovery is not None and report["ocr"]["worker"]["active_processes"]==0:
                        report["recovery"]={}
                        followup_request,followup_window,followup_native=request,window,native
                        if recovery_dpi is None and engine=="tesseract-vie-eng":
                            from finagent.evidence_cells import recovery_sampling

                            raster=RasterProvenance.model_validate_json(json.dumps(window["raster"]))
                            rows=select_candidate_cells(cell_report,window,source,raster)
                            recovery_dpi=recovery_sampling(recovery["body"],rows,raster,limits.render_dpi)
                            report["recovery_selection"]="SMALL_GLYPH_PARSE_DEFECT" if recovery_dpi else "EXPAND_CONFLICT_REGION"
                        elif recovery_dpi is not None:
                            report["recovery_selection"]="OPERATOR_DIAGNOSTIC_DPI"
                        report["recovery_render_dpi"]=recovery_dpi or limits.render_dpi
                        if recovery_dpi is not None:
                            followup_native=root/"n2"
                            followup_native.mkdir()
                            followup_request=request.model_copy(update={"limits":limits.model_copy(update={"render_dpi":recovery_dpi})})
                            report["resample_profile"]={}
                            with worker_profile(root,runtime,catalog_root,followup_native,run,"resample",report["resample_profile"]) as native_active:
                                native_worker=ac.Workers(followup_native,runtime,native_active,catalog,root,None,{})
                                followup_window=run_window(ac,native_worker,auth,followup_request,data,page-1,1)
                            report["resample"]=followup_window
                            if followup_window["status"]!="OK":
                                raise ContractError("CELL_RECOVERY_RESAMPLE_FAILED")
                        observations(root,runtime,ocr,catalog,models,followup_native/f"window-{page-1}",followup_request,followup_window,
                                     engine,registry,installation,install_sha,profile,auth,page-1,report["recovery"],
                                     center_strip=False,cell_report=cell_report,recovery=recovery,expanded=True,
                                     resampled=recovery_dpi is not None)
            if related_pages and not target_rows:
                report["related_pages"]=[]
                for physical in related_pages:
                    details=dict(page=physical,native_profile={},ocr_profile={},ocr={})
                    report["related_pages"].append(details)
                    native_work=root/f"n{physical}"
                    ocr_work=root/f"o{physical}"
                    native_work.mkdir()
                    ocr_work.mkdir()
                    new_attempt=attempt.model_copy(update={"task_id":"task-"+uuid.uuid4().hex,
                        "attempt_id":"attempt-"+uuid.uuid4().hex,"lease_id":"lease-"+uuid.uuid4().hex})
                    related=request.model_copy(update={"attempt":new_attempt})
                    with worker_profile(root,runtime,catalog_root,native_work,run,f"native-{physical}",details["native_profile"]) as active:
                        worker=ac.Workers(native_work,runtime,active,catalog,root,None,{})
                        current=run_window(ac,worker,auth,related,data,physical-1,1)
                    details["native"]=current
                    if current["status"]!="OK" or not current["pages"][0]["ocr_region_candidates"]:
                        continue
                    with worker_profile(root,runtime,catalog_root,ocr_work,run,f"ocr-{physical}",details["ocr_profile"],models=models) as active:
                        readings=observations(root,runtime,ocr_work,catalog,models,native_work/f"window-{physical-1}",related,
                            current,engine,registry,installation,install_sha,active,auth,physical-1,details["ocr"],
                            center_strip=False,cell_report=None,checkpoint_root=packet)
                        if readings:
                            add_context_hints(details["ocr"],readings)
                        if oracle_packet is not None:
                            report["oracle_regions"].extend(export_b01_regions(oracle_packet,native_work/f"window-{physical-1}",
                                physical,current,details["ocr"]))
            if oracle_packet is not None:
                with (oracle_packet/"regions.json").open("x",encoding="utf-8") as output:
                    json.dump(dict(source_sha256=sha,revision=B01_REVISION,regions=report["oracle_regions"]),output)
                report["local_oracle_packet"] = str(oracle_packet)
        finally:
            for operation in ("read", "process"):
                auth.revoke(ctx, source.source_id.root, operation)
            report["source_grants_revoked"] = not auth.grants
    except (ContractError,RuntimeError) as error:
        report["error"] = error.code if isinstance(error,ContractError) else str(error)
        raise
    finally:
        try:
            cleanup_at=time.perf_counter()
            try:
                profiles.close()
            finally:
                ac.purge_owned(root, temp)
            report["attempt_removed"] = not root.exists()
            report["cleanup_ms"]=(time.perf_counter()-cleanup_at)*1000
        finally:
            report["end_to_end_ms"]=(time.perf_counter()-began)*1000
            save(run, "PUBLIC_OCR_PROFILE.json", report)
    return report


def add_context_hints(entry, readings):
    import unicodedata
    from profile_public_native import HEADINGS

    text = " ".join(" ".join(unicodedata.normalize("NFC", o.raw_text or "").casefold().split()) for o in readings)
    entry["heading_hints"] = [name for name, aliases in HEADINGS.items() if any(alias in text for alias in aliases)]
    entry["unresolved_context"] = ["reporting_scope", "period", "currency", "scale", "row_column_binding"]


def select_candidate_cells(pinned,window,source,raster,*,resampled=False):
    report=pinned["body"]
    old=report["native"]["raster"]
    new=window["raster"]
    aligned=all(old[field]==new[field] for field in ("page","source_space","source_coverage","composition_refs"))
    if (report["source"]!=source.model_dump(mode="json") or report["engine"]!="tesseract-vie-eng"
            or report["page"]!=raster.page.physical_number or not aligned or (not resampled and old!=new)):
        raise ContractError("TABLE_ARTIFACT_SCOPE")
    grouped={}
    for cell in report["ocr"]["table_inspection"]["candidate_cells"]:
        if cell["binding_state"]!="AMBIGUOUS":
            raise ContractError("TABLE_ARTIFACT_SCOPE")
        grouped.setdefault(cell["row"],[]).append(cell)
    selected=next((row for row in grouped.values() if len(row)==2 and len({c["column"] for c in row})==2),None)
    if selected is None:
        raise ContractError("TABLE_ROW_NOT_FOUND")
    return {f"cell-{i}":cell for i,cell in enumerate(selected)}


def cell_window(cell,raster,*,neighbors=()):
    region=RegionRef.model_validate_json(json.dumps(cell["region"]))
    if (region.page!=raster.page or region.space.space_id!=raster.source_space
            or not raster.source_coverage.contains(region.bbox)):
        raise ContractError("TABLE_ARTIFACT_SCOPE")
    box,limit=region.bbox,raster.source_coverage
    left,right=limit.x0,limit.x1
    padding=2
    if neighbors:
        padding=max(4,min(12,box.width*.25))
        for other in neighbors:
            b=Box.model_validate(other["region"]["bbox"])
            if b.x1<=box.x0:
                left=max(left,(b.x1+box.x0)/2)
            if b.x0>=box.x1:
                right=min(right,(box.x1+b.x0)/2)
    return region.model_copy(update={"bbox":Box(x0=max(left,box.x0-padding),x1=min(right,box.x1+padding),
                                                y0=max(limit.y0,box.y0-1),y1=min(limit.y1,box.y1+1))})


def bind_crop(image,raw,raster,area,identifier):
    if area.bbox!=raster.source_coverage:
        with BytesIO() as encoded:
            crop,raster=crop_raster(image,raster,area.bbox)
            with crop:
                crop.save(encoded,format="PNG")
            raw=encoded.getvalue()
    effective=area.model_copy(update={"bbox":raster.source_coverage})
    return OcrItem(item_id=identifier,region=effective,printed_code=None,input_raster=raster,input_variant="raw"),raw


def ink_border_status(image):
    """An edge check is a conservative crop guard, not a glyph or accuracy verdict."""
    with image.convert("L") as gray:
        bounds=gray.point([255 if value<128 else 0 for value in range(256)]).getbbox()
    if bounds is None:
        return "NO_FOREGROUND"
    left,top,right,bottom=bounds
    return ("FOREGROUND_INTERIOR" if 0<left<right<image.width and 0<top<bottom<image.height else "EDGE_FOREGROUND")


def trim_cell_rules(image,raster,area):
    from finagent.evidence_cells import rule_free_cell_columns

    crop,provenance=crop_raster(image,raster,area.bbox)
    with crop:
        columns=rule_free_cell_columns(crop)
    if columns is None:
        return None
    inverse=provenance.inverse_transform
    left,right=columns
    xs,ys=zip(*(inverse.apply(x,y) for x in (left,right) for y in (0,provenance.height)),strict=True)
    box=Box(x0=min(xs),y0=min(ys),x1=max(xs),y1=max(ys))
    original=provenance.source_coverage
    box=Box(x0=max(original.x0,box.x0),y0=max(original.y0,box.y0),
            x1=min(original.x1,box.x1),y1=min(original.y1,box.y1))
    return area.model_copy(update={"bbox":box})


def compare_cells(tesseract,paddle):
    if (tesseract["engine"],paddle["engine"])!=("tesseract-vie-eng","paddle-mobile"):
        raise ContractError("CELL_COMPARISON_ENGINE_SET")
    if tesseract["source"]!=paddle["source"] or tesseract["page"]!=paddle["page"]:
        raise ContractError("CELL_COMPARISON_SOURCE")
    passes=[]
    for report in (tesseract,paddle):
        ocr=report["ocr"]
        if (not ocr.get("inference") or ocr["worker"]["active_processes"]!=0
                or not ocr.get("permit_revoked") or not report.get("attempt_removed")):
            raise ContractError("CELL_COMPARISON_UNCOMMITTED_READING")
        rows=ocr["cell_verification"]
        indexed={row["item_id"]:row for row in rows}
        if len(indexed)!=len(rows):
            raise ContractError("CELL_COMPARISON_ITEM_SET")
        passes.append(indexed)
    a,b=passes
    if set(a)!=set(b) or not a or tesseract["ocr"]["table_profile_sha256"]!=paddle["ocr"]["table_profile_sha256"]:
        raise ContractError("CELL_COMPARISON_ITEM_SET")
    output=[]
    for identifier in sorted(a):
        left,right=a[identifier],b[identifier]
        for field in ("input_sha256","row","column","geometry","source_candidate"):
            if left[field]!=right[field]:
                raise ContractError("CELL_COMPARISON_BINDING")
        if left["recognizer_sha256"]==right["recognizer_sha256"]:
            raise ContractError("CELL_COMPARISON_RECOGNIZER")
        literal=(left["literal"],right["literal"])
        comparison={}
        for locale in ("vi-VN","en-US"):
            values=[value["locales"].get(locale,{}) for value in literal]
            first,second=values
            comparison[locale]=dict(statuses=[value.get("status") for value in values],
                numeric_match=(first["value_sha256"]==second["value_sha256"]
                               if first.get("value_sha256") and second.get("value_sha256") else None),
                marks=[value.get("mark") for value in values])
        output.append(dict(item_id=identifier,row=left["row"],column=left["column"],
            input_sha256=left["input_sha256"],statuses=[left["status"],right["status"]],
            literal_match=(literal[0]["literal_sha256"]==literal[1]["literal_sha256"]
                           if all(value["literal_sha256"] for value in literal) else None),
            signs=[value.get("sign") for value in literal],locales=comparison))
    return dict(source=tesseract["source"],page=tesseract["page"],cells=output,
                oracle="NOT_AVAILABLE",financial_context="UNRESOLVED",financial_admission=False)


def load_layout_plan(run_id,pin,source_sha,physical_page):
    runs=ROOT/"artifacts/m7/runs"
    path=safe_path(runs,run_id+"/B01_CHECKPOINT_VERIFICATION.json",must_exist=True)
    raw=read_bounded(path,3_000_000,expected_root=runs)
    if digest(raw)!=pin:
        raise ContractError("TABLE_ARTIFACT_PIN_MISMATCH")
    plan=strict_json(raw,3_000_000)
    source_run=safe_path(runs,plan["source_run"]+"/PUBLIC_OCR_PROFILE.json",must_exist=True)
    origin=read_bounded(source_run,3_000_000,expected_root=runs)
    if digest(origin)!=plan["profile_sha256"]:
        raise ContractError("TABLE_ARTIFACT_PIN_MISMATCH")
    original=strict_json(origin,3_000_000)
    if (plan["financial_admission"] is not False or original["scope"]!="public-dev-ocr-inspection"
            or not original["source_grants_revoked"] or not original["attempt_removed"]
            or plan["source"]!=original["source"] or plan["source"]["sha256"]!=source_sha):
        raise ContractError("TABLE_ARTIFACT_SCOPE")
    page=next((p for p in plan["pages"] if p["page"]==physical_page and p["verified_checkpoint"]),None)
    if page is None:
        raise ContractError("TABLE_ARTIFACT_SCOPE")
    rows={}
    for proposal in page["recovery_plan"]:
        method=proposal["method"]
        if method not in {"TRIM_DETACHED_RULE","RESEGMENT_CELL"}:
            continue
        region=RegionRef.model_validate(proposal["region"])
        original_region=RegionRef.model_validate(proposal["original_region"])
        if (region.page!=original_region.page or region.space!=original_region.space
                or region.page.physical_number!=physical_page or region.page.source.sha256!=source_sha
                or not region.bbox.contains(original_region.bbox) or proposal["item_id"] in rows):
            raise ContractError("TABLE_ARTIFACT_SCOPE")
        rows[proposal["item_id"]]=dict(region=proposal["region"],row=proposal["row"],column=str(proposal["column"]),
            reading_id=page["reading_id"],geometry_fenced=True,trim_rules=method=="TRIM_DETACHED_RULE")
    if not 0<len(rows)<=BUDGET.max_batch_items:
        raise ContractError("OCR_LAYOUT_PLAN_LIMIT")
    return {physical_page:dict(rows=rows,sha256=pin)}


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("relative_path")
    parser.add_argument("source_sha256")
    parser.add_argument("physical_page", type=int)
    parser.add_argument("engine", choices=("native","auto",*ENGINE_PINS))
    region=parser.add_mutually_exclusive_group()
    region.add_argument("--center-strip", action="store_true", help="Use a smaller source-bound region for diagnosis")
    region.add_argument("--candidate-run",nargs=2,metavar=("RUN_ID","SHA256"))
    region.add_argument("--layout-plan",nargs=2,metavar=("RUN_ID","SHA256"))
    parser.add_argument("--reuse-jobs",action="store_true")
    parser.add_argument("--follow-fpt",action="store_true")
    parser.add_argument("--recover-from",nargs=2,metavar=("RUN_ID","SHA256"))
    parser.add_argument("--recovery-dpi",type=int,choices=(180,200,216))
    parser.add_argument("--related-pages",type=int,nargs="+",default=())
    parser.add_argument("--b01-oracle",action="store_true",help="Export visual review regions for the pinned B01 to local temp")
    parser.add_argument("--capture-checkpoint",action="store_true",help="Retain observation IPC in local temp")
    args = parser.parse_args()
    if args.physical_page<1:
        parser.error("physical_page must be positive")
    if args.follow_fpt and not args.reuse_jobs:
        parser.error("the FPT follow-up requires one verified runtime reuse session")
    if args.engine=="native" and (args.center_strip or args.candidate_run or args.layout_plan):
        parser.error("crop options require an OCR engine")
    if args.engine=="auto" and (args.center_strip or args.candidate_run or args.layout_plan or args.related_pages
                               or args.b01_oracle or args.reuse_jobs or args.recover_from):
        parser.error("auto selects inspection on a single page without checkpoint or crop input")
    if args.capture_checkpoint and (args.engine not in {"tesseract-vie-eng","auto"} and not args.layout_plan or args.center_strip or args.candidate_run):
        parser.error("layout checkpoint capture requires the full Tesseract geometry pass")
    if args.recover_from and not args.candidate_run:
        parser.error("recovery requires the pinned candidate run")
    if args.recovery_dpi and (not args.recover_from or args.engine!="tesseract-vie-eng"):
        parser.error("resampling requires a pinned Tesseract recovery")
    if args.related_pages and (args.engine!="tesseract-vie-eng" or len(args.related_pages)>4
            or len(set(args.related_pages))!=len(args.related_pages)
            or any(p<1 or p==args.physical_page for p in args.related_pages)
            or args.candidate_run or args.center_strip or args.layout_plan):
        parser.error("related-page inspection requires up to four distinct additional Tesseract pages")
    cell_report=None
    if args.candidate_run:
        identifier,sha=args.candidate_run
        evidence=safe_path(ROOT/"artifacts/m7/runs",identifier+"/PUBLIC_OCR_PROFILE.json",must_exist=True)
        raw=read_bounded(evidence,1_000_000,expected_root=ROOT/"artifacts/m7/runs")
        if digest(raw)!=sha:
            raise ContractError("TABLE_ARTIFACT_PIN_MISMATCH")
        cell_report={"sha256":sha,"body":strict_json(raw,1_000_000)}
    recovery=None
    if args.recover_from:
        identifier,sha=args.recover_from
        path=ROOT/"artifacts/m7/runs"
        evidence=safe_path(path,identifier+"/CELL_COMPARISON.json",must_exist=True)
        raw=read_bounded(evidence,1_000_000,expected_root=path)
        if digest(raw)!=sha:
            raise ContractError("CELL_COMPARISON_PIN_MISMATCH")
        recovery={"sha256":sha,"body":strict_json(raw,1_000_000)}
    planned=load_layout_plan(*args.layout_plan,args.source_sha256,args.physical_page) if args.layout_plan else None
    if args.reuse_jobs:
        if not planned or args.engine!="paddle-mobile" or not args.capture_checkpoint or args.b01_oracle:
            parser.error("runtime reuse requires a pinned Paddle inspection plan and checkpoint capture")
        run=new_run(ROOT,"m7")
        print(run.relative_to(ROOT),flush=True)
        evidence=dict(jobs=[],caps=dict(preparation_ms=480_000,parent_ms=45_000,child_ms=ENGINE_PINS[args.engine][2]))
        followup_pins=()
        if args.follow_fpt:
            from run_fpt_native_window import RUNTIME_PINS

            followup_pins=tuple(RUNTIME_PINS)
        try:
            with prepared_paddle(run,evidence,followup_pins=followup_pins) as prepared:
                for _ in range(2):
                    result=profile(args.relative_path,args.source_sha256,args.physical_page,args.engine,
                        capture_checkpoint=True,target_rows=planned,render_dpi=180,prepared=prepared)
                    evidence["jobs"].append(dict(report=result["run"],runtime_stage_ms=result["runtime_stage_ms"],
                        ocr=result.get("ocr"),native_status=result.get("native",{}).get("status"),
                        native_error=result.get("native",{}).get("error"),source_grants_revoked=result["source_grants_revoked"],
                        attempt_removed=result["attempt_removed"],end_to_end_ms=result["end_to_end_ms"]))
                    if "ocr" not in result:
                        raise ContractError(result.get("native",{}).get("error") or "RUNTIME_REUSE_NATIVE_INCOMPLETE")
                    if (result["ocr"].get("status")!="OK" or not result["ocr"].get("inference")
                            or not result["ocr"].get("permit_revoked") or not result["source_grants_revoked"]
                            or not result["attempt_removed"] or result["ocr"]["worker"]["active_processes"]!=0):
                        raise ContractError(result["ocr"].get("error") or "RUNTIME_REUSE_INFERENCE_INCOMPLETE")
                prepared[3].require(prepared[4])
                first,second=(job["ocr"] for job in evidence["jobs"])
                if (first["input_sha256"]!=second["input_sha256"]
                        or first["installation_sha256"]!=second["installation_sha256"]
                        or first["permit_sha256"]==second["permit_sha256"]
                        or first["dispatch_sha256"]==second["dispatch_sha256"]):
                    raise ContractError("RUNTIME_REUSE_JOB_BINDING")
                if args.follow_fpt:
                    from run_fpt_admission import run_admission

                    evidence["fpt_followup_exit"]=run_admission(local_planner=True,prepared=prepared)
                    if evidence["fpt_followup_exit"]:
                        raise ContractError("FPT_FOLLOWUP_INCOMPLETE")
        except (ContractError,OSError,RuntimeError) as error:
            evidence["blocker"]=str(error)
            raise
        finally:
            save(run,"PADDLE_RUNTIME_REUSE.json",evidence)
        raise SystemExit(0)
    result = profile(args.relative_path,args.source_sha256,args.physical_page,args.engine,
                     center_strip=args.center_strip,cell_report=cell_report,recovery=recovery,recovery_dpi=args.recovery_dpi,
                     related_pages=args.related_pages,b01_oracle=args.b01_oracle,capture_checkpoint=args.capture_checkpoint,
                     target_rows=planned,render_dpi=180 if planned else 135,
                     verified_reopen=bool(planned and args.engine=="paddle-mobile"))
    if args.engine=="native":
        raise SystemExit(0 if result.get("native",{}).get("status")=="OK" else 1)
    if args.engine=="auto" and result["routing"]=="NATIVE_SUFFICIENT":
        raise SystemExit(0)
    ocr = result.get("ocr", {})
    raise SystemExit(0 if ocr.get("inference") and any(r["status"]=="READ" for r in ocr.get("readings", [])) else 1)
