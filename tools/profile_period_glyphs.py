"""Target Public DEV context glyphs using pinned source-coordinate locators."""
import argparse
import json
from pathlib import Path

from check_b01_checkpoint import checkpoint_bytes
from evidence_runs import save
from finagent.contracts.geometry import Box, RegionRef
from finagent.contracts.ocr import OcrInspectionDispatch, OcrWorkerResponse, validate_batch_result
from finagent.local_store import digest, read_bounded, safe_path
from finagent.table_structure import folded
from profile_public_ocr import ROOT, profile


B03_LOCATOR="20261212T082113Z-e227661c2f6947509550543734b889b0/B03_ENDPOINT_SOURCE_REPLAY.json"
FPT_LOCATOR="20261212T082000Z-1bf3e07b02dd4f52a9ef3fa3beab4aa6/PUBLIC_INTERIM_INSPECTION.json"
FPT_DISCOVERY="20261211T182909Z-cfde02c87c2146f9b7e0faa1790b2d7a/PUBLIC_INTERIM_INSPECTION.json"


def locator(name,pin):
    runs=ROOT/"artifacts/m7/runs"
    raw=read_bounded(safe_path(runs,name,must_exist=True),3_000_000,expected_root=runs)
    if digest(raw)!=pin:
        raise ValueError("Locator integrity")
    return json.loads(raw)


def band(region,**edges):
    ref=RegionRef.model_validate(region)
    bounds=ref.space.bounds
    coordinates=ref.bbox.model_dump()
    coordinates.update(edges)
    area=Box(x0=max(bounds.x0,coordinates["x0"]),y0=max(bounds.y0,coordinates["y0"]),
             x1=min(bounds.x1,coordinates["x1"]),y1=min(bounds.y1,coordinates["y1"]))
    return ref.model_copy(update={"bbox":area}).model_dump(mode="json")


def inspect(scope,pin,relative):
    record=locator(B03_LOCATOR if scope=="b03" else FPT_DISCOVERY if scope=="fpt-cover" else FPT_LOCATOR,pin)
    if scope=="b03":
        lines=record["records"][0]["entries"]
        opening=next(row["region"] for row in lines if row["text"].endswith(" 60"))
        carry=next(row["region"] for row in lines if row["text"]=="AU NAM")
        column=next(row["region"] for row in lines if row["text"].startswith("MA THUYET"))
        b=opening["bbox"]
        code=column["bbox"]["x0"]
        split=(b["y1"]+carry["bbox"]["y1"])/2
        targets={"opening-label":band(opening,x1=code-5,y0=split-2,y1=b["y1"]+2),
                 "opening-continuation":band(carry,x0=b["x0"]-2,x1=code-5,y0=b["y0"]-2,y1=split+1),
                 "opening-code":band(opening,x0=code-17,x1=code+28,y0=b["y0"]-2,y1=b["y1"]+2),
                 "column-variant":band(column,y0=column["bbox"]["y0"]-3,y1=column["bbox"]["y1"]+4)}
    elif scope=="fpt-cols":
        targets={}
        for i,row in enumerate(record["column_recovery"]["headers"]):
            region=row["region"]
            box=region["bbox"]
            targets[f"header-{i}"]=band(region,x0=box["x0"]-3,x1=box["x1"]+(13 if row["role"]=="QUARTER" else 3),
                                          y0=box["y0"]-2,y1=box["y1"]+2)
    elif scope=="fpt":
        region=next(row["region"] for row in record["interim_headers"] if row["role"]=="QUARTER")
        box=region["bbox"]
        bounds=region["space"]["bounds"]
        targets={"quarter-header":band(region,x0=box["x0"]-7,x1=box["x1"]+13,y0=box["y0"]-2,y1=box["y1"]+2),
                 "statement-caption":band(region,x0=bounds["x1"]*.13,x1=bounds["x1"]*.87,
                                           y0=box["y1"]+10,y1=bounds["y1"]*.91)}
    else:
        page=record["windows"][0]["pages"][0]
        region=page["ocr_region_candidates"][0]
        bounds=region["bbox"]
        targets={"cover-caption":band(region,x0=bounds["x0"]+.14*(bounds["x1"]-bounds["x0"]),
                                      x1=bounds["x0"]+.86*(bounds["x1"]-bounds["x0"]),
                                      y0=bounds["y0"]+.25*(bounds["y1"]-bounds["y0"]),
                                      y1=bounds["y0"]+.78*(bounds["y1"]-bounds["y0"]))}
    page=next(iter(targets.values()))["page"]["physical_number"]
    rows={key:dict(region=ref,row=key,column="context",reading_id=ref["region_id"],geometry_fenced=True)
          for key,ref in targets.items()}
    report=profile(relative,record["source"]["sha256"],page,"tesseract-vie-eng",
                   target_rows={page:dict(sha256=pin,rows=rows)},render_dpi=216,
                   capture_checkpoint=True,symbol_inspection=True)
    summary=dict(scope=scope,locator_sha256=pin,source=report["source"],status=report["ocr"]["status"],
                 inference=report["ocr"].get("inference"),financial_admission=False,targets=targets,readings=[],
                 attempt_removed=report["attempt_removed"],period_binding="UNRESOLVED")
    if summary["status"]=="OK":
        packet=Path(report["local_checkpoint_packet"])
        raw=checkpoint_bytes(report,packet,set(report["ocr"]["inspection_checkpoint"]))
        dispatch=OcrInspectionDispatch.model_validate_json(raw["dispatch"])
        response=OcrWorkerResponse.model_validate_json(raw["response"])
        if response.dispatch_sha256!=digest(raw["dispatch"]) or dispatch.task.source.sha256!=record["source"]["sha256"]:
            raise ValueError("Checkpoint integrity")
        validate_batch_result(dispatch.task,response.result)
        symbols=json.loads(raw["symbols"])["readings"]
        inputs={item.item_id:item.input_raster for item in dispatch.task.items}
        for observation in response.result.observations:
            item=observation.item_id.root
            summary["readings"].append(dict(item=item,raw=observation.raw_text,
                folded=folded(observation.raw_text or ""),region=observation.region.model_dump(mode="json"),
                raster=inputs[observation.item_id].model_dump(mode="json"),
                reading_id=observation.reading_id.root,symbols=symbols.get(item,{}).get("symbols",[])))
        summary["checkpoint"]={name:digest(data) for name,data in raw.items()}
    save(ROOT/report["run"],"TARGETED_PERIOD_GLYPHS.json",summary)
    return 0 if summary["status"]=="OK" else 1


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope",choices=("b03","fpt","fpt-cover","fpt-cols"))
    parser.add_argument("locator_sha256")
    parser.add_argument("source")
    args=parser.parse_args()
    raise SystemExit(inspect(args.scope,args.locator_sha256,args.source))
