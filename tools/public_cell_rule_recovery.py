"""Plan a new crop when OCR glyph geometry proves detached outer rules."""
import argparse
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

from check_b01_checkpoint import checkpoint_bytes
from evidence_runs import new_run, save
from profile_b01_cells import load_run
from profile_public_ocr import ROOT, compare_cells, profile
from finagent.contracts.base import ContractError
from finagent.contracts.geometry import Box, RasterProvenance, RegionRef
from finagent.contracts.ocr import OcrInspectionDispatch, OcrWorkerResponse, validate_batch_result
from finagent.agent_recovery import detached_rule_retry
from finagent.evidence_cells import detached_rule_crop
from finagent.local_store import digest, read_bounded, safe_path, strict_json


def inspect(run_id, profile_pin):
    report = load_run(run_id, profile_pin)
    packet_root = Path(report["local_checkpoint_packet"])
    pins = set(report["ocr"]["inspection_checkpoint"])
    if (report["engine"] != "tesseract-vie-eng" or not report["attempt_removed"]
            or not report["source_grants_revoked"] or "symbols" not in pins):
        raise ContractError("RULE_RECOVERY_PACKET_SCOPE")
    packet = checkpoint_bytes(report, packet_root, pins)
    dispatch = OcrInspectionDispatch.model_validate_json(packet["dispatch"])
    response = OcrWorkerResponse.model_validate_json(packet["response"])
    symbols = strict_json(packet["symbols"], 128_000)
    if (dispatch.task.source.model_dump(mode="json") != report["source"] or not response.inference_executed
            or response.status != "OK" or response.result is None or response.attempt != dispatch.task.attempt
            or response.dispatch_sha256 != digest(packet["dispatch"]) or symbols["dispatch_sha256"] != response.dispatch_sha256):
        raise ContractError("RULE_RECOVERY_PACKET_SCOPE")
    validate_batch_result(dispatch.task, response.result)
    items = {item.item_id: item for item in dispatch.task.items}
    reads = {read.item_id.root: read for read in response.result.observations if read.status == "READ"}
    if set(reads) != set(symbols["readings"]):
        raise ContractError("RULE_RECOVERY_ITEM_SET")
    results = []
    lexical = {row["item_id"]:row["literal"]["locales"]["vi-VN"]["status"] for row in report["ocr"]["cell_verification"]}
    for identifier, reading in reads.items():
        raster = items[reading.item_id].input_raster
        sidecar = symbols["readings"][identifier]
        pin = reading.input_sha256
        if (raster is None or pin != raster.sha256 or sidecar["input_sha256"] != pin
                or sidecar["reading_id"] != reading.reading_id.root):
            raise ContractError("RULE_RECOVERY_GLYPH_BINDING")
        png = read_bounded(safe_path(packet_root, pin + ".png", must_exist=True), 1_000_000, expected_root=packet_root)
        if digest(png) != pin:
            raise ContractError("RULE_RECOVERY_CROP_PIN")
        with Image.open(BytesIO(png)) as image:
            if image.size != (raster.width, raster.height):
                raise ContractError("RULE_RECOVERY_CROP_PIN")
            bounds = detached_rule_retry(reading,raster,image,sidecar["symbols"],lexical_status=lexical.get(identifier))
        results.append(dict(item=identifier, reading_id=reading.reading_id.root, crop_sha256=pin,
            raster=raster.model_dump(mode="json"), pixel_crop=bounds, raw_sha256=digest((reading.raw_text or "").encode()),
            status="FRESH_CROP_PROPOSED" if bounds else "UNRESOLVED"))
    return dict(source=report["source"], input_profile_sha256=profile_pin, input_run=run_id,
                items=results, raw_rewritten=False, financial_admission=False)


def replay_proposed_crop(proposal_run, proposal_pin, item_id, *, run_engines=False):
    runs = ROOT / "artifacts/m7/runs"
    proposal_path = safe_path(runs, proposal_run + "/DETACHED_RULE_CROP_PROPOSAL.json", must_exist=True)
    raw = read_bounded(proposal_path, 1_000_000, expected_root=runs)
    if digest(raw) != proposal_pin:
        raise ContractError("RULE_RECOVERY_PROPOSAL_PIN")
    proposal = strict_json(raw, 1_000_000)
    input_run, input_pin = proposal["input_run"], proposal["input_profile_sha256"]
    if json.loads(json.dumps(inspect(input_run, input_pin))) != proposal:
        raise ContractError("RULE_RECOVERY_PROPOSAL_REPLAY")
    candidates = [row for row in proposal["items"] if row["item"] == item_id and row["pixel_crop"] is not None]
    if len(candidates) != 1:
        raise ContractError("RULE_RECOVERY_PROPOSAL_ITEM")
    selected, = candidates
    prior = load_run(input_run, input_pin)
    ancestry = RasterProvenance.model_validate_json(json.dumps(selected["raster"]))
    original = next(row for row in prior["ocr"]["cell_verification"] if row["item_id"] == item_id)
    geometry = RegionRef.model_validate(original["geometry"])
    if (ancestry.page != geometry.page or ancestry.source_coverage != geometry.bbox
            or selected["crop_sha256"] != original["input_sha256"]
            or ancestry.parent_raster_hash != prior["native"]["raster"]["sha256"]):
        raise ContractError("RULE_RECOVERY_PROPOSAL_LINEAGE")
    packet = Path(prior["local_checkpoint_packet"])
    png = read_bounded(safe_path(packet, ancestry.sha256 + ".png", must_exist=True), 1_000_000, expected_root=packet)
    if digest(png) != ancestry.sha256:
        raise ContractError("RULE_RECOVERY_CROP_PIN")
    left, top, right, bottom = selected["pixel_crop"]
    symbols_bytes = checkpoint_bytes(prior, packet, set(prior["ocr"]["inspection_checkpoint"]))["symbols"]
    sidecar = strict_json(symbols_bytes, 128_000)["readings"][item_id]
    glyphs = {"digit": 0, "grouping": 0, "sign": 0, "detached_rule": 0}
    with Image.open(BytesIO(png)) as image, image.crop((left, top, right, bottom)) as cropped, BytesIO() as encoded:
        for symbol in sidecar["symbols"]:
            char, (x0, y0, x1, y1) = symbol["text"], symbol["box"]
            if char == "|":
                glyphs["detached_rule"] += 1
                continue
            local_box = (x0-left, y0-top, x1-left, y1-top)
            if not (0 <= local_box[0] < local_box[2] <= cropped.width
                    and 0 <= local_box[1] < local_box[3] <= cropped.height):
                raise ContractError("RULE_RECOVERY_RETAINED_GLYPH")
            with image.crop((x0,y0,x1,y1)) as before, cropped.crop(local_box) as after:
                if before.tobytes() != after.tobytes():
                    raise ContractError("RULE_RECOVERY_RETAINED_GLYPH")
            kind = "digit" if char.isdecimal() else "grouping" if char in ".," else "sign"
            glyphs[kind] += 1
        cropped.save(encoded, format="PNG")
        fresh_pin = digest(encoded.getvalue())
    # Interior half-pixel edges reproduce exactly the selected pixels after outward rounding.
    points = [ancestry.inverse_transform.apply(x, y) for x in (left + .5, right - .5)
              for y in (top + .5, bottom - .5)]
    xs, ys = zip(*points)
    area = geometry.model_copy(update={"bbox":Box(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))})
    targets = {prior["page"]:dict(sha256=proposal_pin, rows={item_id:dict(
        geometry_fenced=True, region=area.model_dump(mode="json"), row=original["row"],
        column=original["column"], reading_id=selected["reading_id"], expected_crop=fresh_pin)})}
    run = new_run(ROOT, "m7")
    print(run.relative_to(ROOT), flush=True)
    result = dict(source=proposal["source"], item=item_id, proposal_sha256=proposal_pin, source_run=input_run,
                  original_crop=ancestry.sha256, parent_raster=ancestry.parent_raster_hash, new_crop=fresh_pin,
                  pixel_crop=selected["pixel_crop"], region=area.model_dump(mode="json"), ownership="VERIFIED_DETACHED_RULES",
                  glyph_pixels_unchanged=glyphs,
                  raw_rewritten=False, financial_admission=False, attempts=[], comparison=None)
    try:
        reports = []
        for engine in (("tesseract-vie-eng","paddle-mobile") if run_engines else ()):
            report = profile(prior["source_path"], prior["source_sha256"], prior["page"], engine,
                             target_rows=targets, render_dpi=prior["render_dpi"],
                             verified_reopen=engine=="paddle-mobile")
            ocr = report["ocr"]
            if (report["native"]["raster"]["sha256"] != ancestry.parent_raster_hash
                    or report["source"] != proposal["source"]):
                raise ContractError("RULE_RECOVERY_PROPOSAL_LINEAGE")
            result["attempts"].append(dict(engine=engine, run=report["run"], status=ocr["status"],
                error=ocr.get("error"), inference=ocr.get("inference"), wall_ms=ocr.get("wall_ms"),
                permit_revoked=ocr.get("permit_revoked"), process_clean=ocr["worker"]["active_processes"]==0,
                source_grants_revoked=report["source_grants_revoked"], attempt_removed=report["attempt_removed"]))
            if not all(result["attempts"][-1][key] for key in
                       ("permit_revoked","process_clean","source_grants_revoked","attempt_removed")):
                raise ContractError("RULE_RECOVERY_CLEANUP")
            if ocr["status"]=="OK":
                reports.append(report)
        if len(reports)==2:
            result["comparison"] = compare_cells(*reports)
    finally:
        save(run, "DETACHED_RULE_CROP_EXECUTION.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("sha256")
    parser.add_argument("--replay-item")
    parser.add_argument("--run-engines", action="store_true")
    args = parser.parse_args()
    if args.replay_item:
        result = replay_proposed_crop(args.run, args.sha256, args.replay_item, run_engines=args.run_engines)
        pair = result["comparison"]
        matched = pair and pair["cells"][0]["locales"]["vi-VN"]["numeric_match"] is True
        raise SystemExit(0 if not args.run_engines or matched else 1)
    if args.run_engines:
        parser.error("--run-engines requires --replay-item")
    result = inspect(args.run, args.sha256)
    run = new_run(ROOT, "m7")
    name = "DETACHED_RULE_CROP_PROPOSAL.json"
    save(run, name, result)
    print((run / name).relative_to(ROOT), digest((run / name).read_bytes()))
