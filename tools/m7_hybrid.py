"""One authored hybrid fixture over the existing permitted OCR engines."""
from datetime import date
import json
from pathlib import Path
import sys
import uuid
import zlib

from pydantic import ValidationError

from evidence_runs import check_baseline,m7_baseline,new_run,save
from profile_m6 import ROOT,context,native_setup
from profile_m6_ocr import RUNTIME,setup
from finagent.agent_core import LocalAgent
from finagent.contracts.agent import AgentRequest,Selection
from finagent.contracts.analytics import Availability
from finagent.contracts.base import ContractError
from finagent.contracts.context import FlowPeriod
from finagent.contracts.geometry import Box
from finagent.contracts.native import LocaleProfile
from finagent.contracts.ocr import OcrItem,lineage_relation
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_inputs import verify_variant
from finagent.financial_store import FinancialStore
from finagent.local_store import SyntheticCatalog,digest,safe_path
from finagent.native_numbers import normalize
from finagent.ocr_coordinator import OcrCoordinator


def fixture(root):
    from PIL import Image,ImageDraw,ImageFont
    sys.path.insert(0,str(ROOT/"tests"))
    from native_fixtures import serialize,text
    root.mkdir()
    # Authored source and independently specified expected values. The product
    # sees only PDF bytes; explicit crop boxes are confined to this harness.
    oracle=dict(statement="B02",concept="Gross",code="20",unit="VND 1",scope="separate",
                current=dict(year=2025,raw="-30",bbox=[230,296,320,343]),
                comparative=dict(year=2024,raw="-20",bbox=[350,296,440,343]))
    manifest_text=["Statement B02","Entity Example","Scope separate","Currency VND","Unit 1","Precision exact","Basis book",
                   "Current 2025-01-01/2025-12-31","Comparative 2024-01-01/2024-12-31"]
    stream=b"".join(text(20,710-i*18,tag,10) for i,tag in enumerate(manifest_text))
    lines=(("Code","Label","Current","Comparative"),("01","Sales","80","60"),("02","Returns","5","3"),
           ("10","Revenue","75","57"),("11","Cost","105","77"),("20","Gross","",""))
    for i,row in enumerate(lines):
        stream+=b"".join(text(x,520-42*i,word,10) for x,word in zip((20,95,230,350),row) if word)
    images=[]
    font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",56)
    for i,literal in enumerate(("-30","-20")):
        with Image.new("RGB",(180,94),"white") as image:
            ImageDraw.Draw(image).text((16,12),literal,font=font,fill="black")
            pixels=zlib.compress(image.tobytes())
        images.append(f"<< /Type /XObject /Subtype /Image /Width 180 /Height 94 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode /Length {len(pixels)} >>\nstream\n".encode()+pixels+b"\nendstream")
        stream+=f"q 90 0 0 47 {230+120*i} 296 cm /Im{i} Do Q\n".encode()
    pdf=serialize([b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 750] /Resources << /Font << /F1 3 0 R >> /XObject << /Im0 6 0 R /Im1 7 0 R >> >> /Contents 5 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode()+stream+b"endstream",*images])
    with (root/"hybrid.pdf").open("xb") as file:
        file.write(pdf)
    save(root,"manifest.json",dict(split="development/regression",gold=False,records=[dict(path="hybrid.pdf",sha256=digest(pdf))]))
    return SyntheticCatalog(root),oracle,digest(pdf)


def smoke(run,report,*,p0=False):
    # Keep the new authored catalog app-local, and SDK work in the previously approved synthetic root.
    catalog,oracle,source_hash=fixture(run/"fixture")
    report.update(oracle=oracle,source_sha256=source_hash,positive_admission="NOT_OBSERVED")
    directory=safe_path(RUNTIME,"m7-"+run.name[-12:])
    directory.mkdir()
    _,bundle,worker,resources,inst=setup(directory,catalog)
    native,_,ctx,req=native_setup(directory,catalog,"hybrid.pdf")
    parent,result,metrics=native.process(req,"m7-hybrid")
    assert result.route=="HYBRID" and result.ocr_requirements
    requirement=result.ocr_requirements[0]
    cols=("current","comparative")
    items=tuple(OcrItem(item_id="gross-"+col,region=requirement.region.model_copy(update={"region_id":"gross-"+col,
        "bbox":Box.model_validate(dict(zip(("x0","y0","x1","y1"),oracle[col]["bbox"],strict=True)))}),
        printed_code=None,role="amount",locale=LocaleProfile(locale="vi-VN")) for col in cols)
    coordinator=OcrCoordinator(native,bundle,resources,worker)
    ids,dispatches,readings=[],[],[]
    report.update(route=result.route,native=metrics,engine_runs=[])
    for engine,installation,language in (("paddle-mobile","paddle-numeric",("eng",)),("tesseract-vie-eng","tess-synthetic",("vie","eng"))):
        dispatch,inputs=coordinator.prepare(parent.job_id,requirement,ctx,engine,items=items,
                                            installation_id=installation,languages=language)
        child,response,stats=coordinator.execute(dispatch,inputs)
        ids.append(child.job_id)
        dispatches.append(dispatch)
        values={o.item_id.root:o.raw_text.rstrip("\r\n") for o in response.result.observations}
        readings.append(values)
        report["engine_runs"].append(dict(engine=engine,inference=response.inference_executed,values=values,
            crop_hashes=[i.input_raster.sha256 for i in dispatch.task.items],
            exact=values=={"gross-"+col:oracle[col]["raw"] for col in cols},worker=stats))
        assert response.inference_executed and stats["active_processes"]==0
    scratch=safe_path(ROOT,"cache/test-temp/m7-h-"+uuid.uuid4().hex[:10])
    scratch.mkdir()
    store=FinancialStore(scratch,native,bundle.numeric_profiles[0],coordinator=coordinator,
                         installations={k:v["sha256"] for k,v in inst.items()},p0_hybrid=p0)
    native.blobs.authorizer.grant(ctx,req.source.source_id.root,"review")
    ref=store.publish(ctx,parent.job_id,0,"m7-bounded-hybrid",ocr_jobs=ids)
    evidence=store.inspect(ctx,ref)
    sets=evidence["ocr_support"]["support_sets"]
    state="RESOLVED" if p0 else "UNKNOWN"
    assert len(sets)==2 and all(s["candidate"]["binding"]["state"]==state for s in sets), evidence["ocr_support"].get("p0_hybrid")
    if p0:
        closure=evidence["ocr_support"]["p0_hybrid"]
        assert len(closure["geometry"])==2
        assert {c["reason"] for c in closure["eligibility"]}=={"OCR_GRADE_AUTHORITY_MISSING"}
        rules=[rule for rule in evidence["rules"] if rule["rule"]=="B004.gross"]
        assert len(rules)==2 and all(rule["outcome"]=="NOT_EVALUATED" for rule in rules)
        status=store.source_status(ctx,ref)
        assert status=="OCR_GRADE_AUTHORITY_MISSING"
        report.update(p0=closure,b004=rules,snapshot=ref.model_dump(mode="json"),outbox=store.consume(ctx,ref),source_status=status)
        native.blobs.authorizer.revoke(ctx,req.source.source_id.root,"publish")
        try:
            store.publish(ctx,parent.job_id,1,"p0-revoked",ocr_jobs=ids)
        except ContractError as error:
            assert error.code=="AUTHORIZATION_DENIED"
            report["revoked_publication_rejected"]=True
        else:
            raise AssertionError("Revoked publication succeeded")
    from finagent.contracts.ocr import EvidenceSupportSet
    support=EvidenceSupportSet.model_validate_json(json.dumps(sets[0]))
    same=support.supports[0]
    wrong=next(i.region for i in items if i.region!=same.region)
    try:
        support.model_copy(update={"supports":(same.model_copy(update={"region":wrong}),*support.supports[1:])})
    except ValidationError:
        report["same_value_wrong_cell_rejected"]=True
    else:
        raise AssertionError("Cross-cell support accepted")
    wrong_context=same.model_copy(update={"binding_sha256":"f"*64})
    try:
        support.model_copy(update={"supports":(wrong_context,*support.supports[1:])})
    except ValidationError:
        report["wrong_candidate_support_rejected"]=True
    else:
        raise AssertionError("Wrong candidate proof accepted")
    report["same_ancestry_relation"]=lineage_relation(same.ancestry,same.ancestry,bundle.artifacts)
    raw=native.read_raster(ctx,parent.job_id,requirement.region.page.physical_index)
    clipped=requirement.model_copy(update={"raster":requirement.raster.model_copy(update={
        "clipped":True,"clip_reason":"synthetic-clip","clip_box":requirement.raster.source_coverage})})
    try:
        verify_variant(raw,clipped,dispatches[0].task.items[0])
    except ContractError as error:
        assert error.code=="FINANCIAL_PARENT_RASTER"
        report["clipped_crop_rejected"]=True
    else:
        raise AssertionError("Clipped raster accepted")
    mark=normalize("-",role="amount",locale=LocaleProfile(locale="vi-VN"),profile=store.profile)
    assert mark.number.value is None
    report["unsupported_mark_holds_no_number"]=True
    index=EvidenceIndex(store)
    index.apply(ctx,ref)
    release=Availability(snapshot=ref,published=date(2026,1,2),ingested=date(2026,1,2),effective=date(2025,12,31),
                         evidence="m7-hybrid-synthetic")
    fiscal=FlowPeriod(start=date(2025,1,1),end=date(2025,12,31),period_type="other",fiscal_year=2025)
    selection=Selection(entity="Example",scope="separate",periods=(fiscal,),cutoff=date(2026,3,1))
    agent=LocalAgent(store,index,[release])
    delivery,_=agent.execute(ctx,AgentRequest(question="gross margin",selection=selection,mode="Useful"))
    artifact=json.loads(delivery.artifact)
    assert artifact["status"]=="ABSTAIN" and not store.read(ctx,ref)["facts"] and not index.search(ctx,[ref])
    report.update(report_status="ABSTAIN",admitted_facts=0,context=state,support_sets=sets,receipt=delivery.receipt,
                  lineage=evidence["ocr_support"]["lineage_metadata"],artifact_sha256=digest(delivery.artifact))


def main():
    if sys.argv[1:] not in ([],["--p0"]):
        raise SystemExit("usage: tools/m7_hybrid.py [--p0]")
    run=new_run(ROOT,"m7")
    history=m7_baseline(ROOT)
    errors=check_baseline(ROOT,history)
    report=dict(command=[sys.executable,*sys.argv],hashes_checked=len(history),exit_code=0)
    if not errors:
        try:
            smoke(run,report,p0=bool(sys.argv[1:]))
        except Exception as error:
            report.update(exit_code=1,error=type(error).__name__+":"+str(error))
        errors=check_baseline(ROOT,history)
    if errors:
        report.update(exit_code=2,mismatches=errors)
    save(run,"P0_HYBRID_CHECK.json" if sys.argv[1:] else "HYBRID_CHECK.json",report)
    print(run.relative_to(ROOT),report["exit_code"],report.get("error"),report.get("report_status"))
    return report["exit_code"]


if __name__=="__main__":
    raise SystemExit(main())
