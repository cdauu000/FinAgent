"""Read flagged B01 numeric cells from a pinned inspection in the existing worker."""
import argparse
import json
from pathlib import Path
import re
import os
from math import hypot
from statistics import median

from check_b01_checkpoint import replay
from profile_public_ocr import B01_SHA, B01_REVISION, ROOT, ENGINE_PINS, profile
from finagent.b01_evidence import B003_ROWS, mapped_rows
from finagent.contracts.base import ContractError
from finagent.contracts.identity import SourceRef
from finagent.contracts.geometry import RasterProvenance
from finagent.local_store import digest, read_bounded, safe_path, strict_json
from finagent.table_structure import GROUPED_AMOUNT, line_region


def targets(report, packet, pin, codes):
    source=SourceRef.model_validate(report["source"])
    if (source.sha256!=B01_SHA or source.revision_id.root!=B01_REVISION
            or not report["attempt_removed"] or not report["source_grants_revoked"]):
        raise ContractError("B01_RECOVERY_SCOPE")
    found={}
    selected={}
    for page in (report,*report["related_pages"]):
        item,(lines,_,cells)=replay(page,packet,source)
        reading=page["ocr"]["readings"][0]["reading_id"]
        if not cells:
            continue
        right_edges={}
        for raw,ref,binding in cells:
            if GROUPED_AMOUNT.fullmatch(raw):
                right=max(item.input_raster.transform.apply(x,y)[0]
                          for x in (ref.bbox.x0,ref.bbox.x1) for y in (ref.bbox.y0,ref.bbox.y1))
                right_edges.setdefault(binding.column_id,[]).append(right)
        columns=sorted((median(edges),col) for col,edges in right_edges.items() if len(edges)>=3)
        if len(columns)!=2:
            continue
        anchors=[edge for edge,_ in columns]
        tolerance=(anchors[1]-anchors[0])*0.12
        for i,line in enumerate(lines):
            for code,_,_,_ in line:
                if code not in codes:
                    continue
                numeric=[[(ref,raw) for raw,ref,_,right in line
                          if abs(right-edge)<=tolerance and sum(c.isdecimal() for c in raw)>=4]
                         for edge in anchors]
                if any(len(options)!=1 for options in numeric):
                    continue
                if code in found:
                    raise ContractError("B01_RECOVERY_AMBIGUOUS_ROW")
                found[code]=page["page"]
                targets=selected.setdefault(page["page"],dict(sha256=pin,rows={}))
                for j,((ref,_),(_,column)) in enumerate(zip((options[0] for options in numeric),columns,strict=True)):
                    targets["rows"][f"b01-{code}-{j}"]=dict(region=ref.model_dump(mode="json"),
                        row=f"row-{item.region.page.page_id.root}-{i}",column=column,reading_id=reading,
                        context_region=line_region(item.region,[w[1] for w in line],f"row-context-{i}").model_dump(mode="json"))
        for row in mapped_rows(lines,item.region,item.input_raster.transform):
            code=row["printed_code"]
            if code not in codes or code in found:
                continue
            found[code]=page["page"]
            targets=selected.setdefault(page["page"],dict(sha256=pin,rows={}))
            for j,((_,ref),(_,column)) in enumerate(zip(row["columns"],columns,strict=True)):
                targets["rows"][f"b01-{code}-{j}"]=dict(region=ref.model_dump(mode="json"),
                    row=row["row"].region_id.root,column=column,reading_id=reading,
                    context_region=line_region(item.region,[row["row"],*(r for _,r in row["columns"])],
                                               "row-context-"+row["row"].region_id.root).model_dump(mode="json"))
    if set(found)!=set(codes):
        raise ContractError("B01_RECOVERY_TARGETS_UNRESOLVED")
    return selected


def recovery_scope(selected, previous, checkpoint_pin):
    """Resample only short glyphs on rows whose first pass still cannot parse."""
    remaining, sizes={},[]
    for page in (previous,*previous.get("related_pages",())):
        evidence=page["ocr"]
        if evidence["table_profile_sha256"]!=checkpoint_pin or not evidence["permit_revoked"]:
            raise ContractError("B01_RECOVERY_BASELINE")
        readings={row["item_id"]:row for row in evidence["cell_verification"]}
        parents=page["native"]
        rasters={r["page"]["physical_number"]:r for r in parents.get("rasters") or (parents["raster"],)}
        if set(readings)!={item for number in rasters for item in selected[number]["rows"]}:
            raise ContractError("B01_RECOVERY_BASELINE")
        for number,parent in rasters.items():
            a=RasterProvenance.model_validate_json(json.dumps(parent)).transform
            baseline=selected[number]
            rows={}
            for identifier,row in baseline["rows"].items():
                recent=readings[identifier]
                if ((recent["row"],recent["column"],recent["source_candidate"])!=
                        (row["row"],row["column"],row["reading_id"])):
                    raise ContractError("B01_RECOVERY_BASELINE")
                lexical=recent["literal"]["locales"].get("vi-VN",{})
                box=row["region"]["bbox"]
                glyph=min((box["x1"]-box["x0"])*hypot(a.a,a.b),(box["y1"]-box["y0"])*hypot(a.c,a.d))
                if lexical.get("status") in {"AMBIGUOUS","INVALID"} and 0<glyph<22:
                    rows[identifier]=row
                    sizes.append(glyph)
            if rows:
                remaining[number]=baseline|{"rows":rows}
    dpi=next((value for value in (180,200,216) if sizes and min(sizes)*value/135>=22),None)
    if dpi is None:
        raise ContractError("B01_RECOVERY_NO_SAMPLING_PLAN")
    return remaining,dpi


def load_run(run_id, expected_sha):
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{32}",run_id):
        raise ContractError("B01_RECOVERY_SCOPE")
    run=safe_path(ROOT/"artifacts/m7/runs",run_id,must_exist=True)
    raw=read_bounded(run/"PUBLIC_OCR_PROFILE.json",3_000_000,expected_root=run)
    if digest(raw)!=expected_sha:
        raise ContractError("B01_REPORT_PIN")
    return strict_json(raw,3_000_000)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("sha256")
    parser.add_argument("engine",choices=tuple(ENGINE_PINS))
    parser.add_argument("--codes",nargs="+",choices=tuple(code for code,_ in B003_ROWS.values()),default=("270","300"))
    parser.add_argument("--resample-from",nargs=2,metavar=("RUN","SHA256"))
    column=parser.add_mutually_exclusive_group()
    column.add_argument("--column",type=int,choices=(0,1))
    column.add_argument("--row-context-column",type=int,choices=(0,1))
    parser.add_argument("--resegment",action="store_true")
    parser.add_argument("--verified-reopen",action="store_true")
    args=parser.parse_args()
    report=load_run(args.run,args.sha256)
    packet=safe_path(Path(os.environ["LOCALAPPDATA"])/"Temp","FinAgent-B01-Oracle-"+args.run[-12:],must_exist=True)
    if str(packet)!=report["local_oracle_packet"]:
        raise ContractError("B01_RECOVERY_SCOPE")
    selected=targets(report,packet,args.sha256,set(args.codes))
    dpi=135
    contextual=args.row_context_column is not None
    if args.resegment and not contextual:
        parser.error("resegmentation requires a row-context column")
    if contextual:
        if args.resample_from or len(args.codes)!=1:
            parser.error("row context requires one printed code and a pinned physical column")
        for target in selected.values():
            all_rows=target["rows"]
            target["rows"]={key:row|{"neighbor_regions":[peer["region"] for other,peer in all_rows.items() if other!=key]}
                            for key,row in all_rows.items() if key.endswith(f"-{args.row_context_column}")}
    elif args.column is not None:
        for target in selected.values():
            target["rows"]={key:row for key,row in target["rows"].items() if key.endswith(f"-{args.column}")}
    if args.resample_from:
        previous=load_run(*args.resample_from)
        if (args.engine!="tesseract-vie-eng" or previous["engine"]!=args.engine
                or previous["source"]!=report["source"] or not previous["attempt_removed"]
                or not previous["source_grants_revoked"] or previous.get("render_dpi",135)!=135):
            raise ContractError("B01_RECOVERY_BASELINE")
        selected,dpi=recovery_scope(selected,previous,args.sha256)
    first,*related=sorted(selected)
    result=profile(report["source_path"],B01_SHA,first,args.engine,related_pages=related,target_rows=selected,
                   render_dpi=dpi,capture_checkpoint=True,row_context=contextual,resegment=args.resegment,
                   verified_reopen=args.verified_reopen)
    return 0 if all(page["ocr"].get("inference") and page["ocr"].get("permit_revoked")
                    for page in (result,*result.get("related_pages",()))) else 1


if __name__=="__main__":
    raise SystemExit(main())
