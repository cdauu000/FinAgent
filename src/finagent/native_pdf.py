"""CPU PDFium adapter for catalog-authorized synthetic documents only.

PDFium is not thread-safe: this adapter runs in a single-use worker. Native text,
route/table candidates and rendered derivatives are observations, never facts.
"""
from __future__ import annotations

import ctypes
from contextlib import closing
import hashlib
import math
import re
from pathlib import Path
import time
from typing import NamedTuple

from .contracts.base import ContractError
from .contracts.context import BindingEvidence, ContextBinding, EvidenceRef
from .contracts.geometry import Affine, Box, CoordinateSpace, PageGeometry, RasterProvenance, RegionRef
from .contracts.identity import PageId, PageRef, RegionId
from .contracts.native import (Glyph, ImageOccurrence, MetadataCandidate, NativeCell, NativeResult, NativeWindowResult, OcrRequirement,
                              PageInspection, RouteDecision, TableCandidate, TextSpan, WorkerRequest)
from .local_store import SyntheticCatalog, atomic_write, digest
from .native_numbers import role_candidates


def box(values):return Box(**dict(zip(("x0","y0","x1","y1"),map(float,values),strict=True)))
def union(boxes):return box((min(b.x0 for b in boxes),min(b.y0 for b in boxes),max(b.x1 for b in boxes),max(b.y1 for b in boxes)))
def intersection(a,b):
    values=(max(a.x0,b.x0),max(a.y0,b.y0),min(a.x1,b.x1),min(a.y1,b.y1))
    return box(values) if values[2]>values[0] and values[3]>values[1] else None


def region(page,space,bounds,identity):return RegionRef(region_id=RegionId(identity),page=page,space=space,bbox=bounds)


def spans(glyphs,page,space):
    words=[];pending=[]
    def flush():
        if pending:
            words.append(TextSpan(span_id=f"w-{page.page_id.root}-{len(words)}",raw_text="".join(g.raw_text for g in pending),
                region=region(page,space,union([g.bbox for g in pending]),f"rw-{page.page_id.root}-{len(words)}"),
                glyph_ids=tuple(g.glyph_id for g in pending),order=len(words),hidden=any(g.hidden for g in pending),
                administrative=any(g.administrative for g in pending)))
            pending.clear()
    for g in glyphs:
        if g.raw_text.isspace() or g.bbox is None:flush();continue
        if pending and (abs(g.bbox.y0-pending[-1].bbox.y0)>max(g.font_size,1)*0.65 or
                        g.bbox.x0-pending[-1].bbox.x1>max(g.font_size,1)*0.5):flush()
        pending.append(g)
    flush()
    groups=[]
    for w in sorted(words,key=lambda w:(-w.region.bbox.y0,w.region.bbox.x0)):
        target=next((row for row in groups if abs(row[0].region.bbox.y0-w.region.bbox.y0)<=max(1,w.region.bbox.height*0.5)),None)
        if target is None:groups.append([w])
        else:target.append(w)
    lines=[]
    for row in groups:
        row.sort(key=lambda w:w.region.bbox.x0)
        lines.append(TextSpan(span_id=f"line-{page.page_id.root}-{len(lines)}",raw_text=" ".join(w.raw_text for w in row),
            region=region(page,space,union([w.region.bbox for w in row]),f"rl-{page.page_id.root}-{len(lines)}"),
            glyph_ids=tuple(gid for w in row for gid in w.glyph_ids),order=len(lines),
            hidden=any(w.hidden for w in row),administrative=any(w.administrative for w in row)))
    return tuple(words),tuple(lines)


def simple_tables(words,page,space):
    """Development baseline: aligned left anchors + large gaps; uncertain cells retained.

    These geometric thresholds are segmentation parameters, not financial policy.
    No code/value deduplication or semantic/header certainty is implied.
    """
    rows=[]
    for w in sorted((w for w in words if not w.hidden and not w.administrative),key=lambda w:(-w.region.bbox.y0,w.region.bbox.x0)):
        row=next((r for r in rows if abs(r[0].region.bbox.y0-w.region.bbox.y0)<=max(1,w.region.bbox.height*0.5)),None)
        if row is None:rows.append([w])
        else:row.append(w)
    cells=[]
    for row in rows:
        row.sort(key=lambda w:w.region.bbox.x0);chunks=[]
        for w in row:
            if not chunks or w.region.bbox.x0-chunks[-1][-1].region.bbox.x1>max(12,w.region.bbox.height*1.5):chunks.append([w])
            else:chunks[-1].append(w)
        if len(chunks)>=2:cells.append(chunks)
    if len(cells)<2:return ()
    anchors=[]
    for row in cells:
        for chunk in row:
            x=chunk[0].region.bbox.x0
            if not any(abs(x-a)<=4 for a in anchors):anchors.append(x)
    anchors.sort()
    if not 2<=len(anchors)<=128:return ()
    table_id="table-"+page.page_id.root;cols=tuple(f"col-{page.page_id.root}-{i}" for i in range(len(anchors)))
    output=[];row_ids=[]
    for i,row in enumerate(cells):
        rid=f"row-{page.page_id.root}-{i}";row_ids.append(rid)
        used=set()
        for j,chunk in enumerate(row):
            bounds=union([w.region.bbox for w in chunk]);col=min(range(len(anchors)),key=lambda k:abs(anchors[k]-bounds.x0))
            ambiguous=col in used;used.add(col)
            cid=f"cell-{page.page_id.root}-{i}-{j}";ref=region(page,space,bounds,"region-"+cid)
            raw=" ".join(w.raw_text for w in chunk)
            ev=EvidenceRef(evidence_id="e-"+cid,region=ref,kind="native_observation")
            binding=ContextBinding(source=page.source,document_id=page.source.document_id,statement_id="statement-"+page.page_id.root,
                table_id=table_id,subtable_id=None,header_path=(),row_id=rid,column_id=cols[col],row_role="unknown",column_role="unknown",
                concept=None,period=None,scope=None,measure=None,currency=None,unit_multiplier=None,precision=None,basis=None,
                state="AMBIGUOUS",ambiguities=("concept","period","scope","measure","precision","basis","row_role","column_role"),
                evidence=(BindingEvidence(field="row_role",level="cell",evidence=ev,asserted_value=raw or "EMPTY",disposition="supports"),))
            output.append(NativeCell(cell_id=cid,row_id=rid,column_id=cols[col],region=ref,raw_text=raw,
                word_ids=tuple(w.span_id for w in chunk),header_candidate=i==0,role_candidates=role_candidates(raw),
                state="AMBIGUOUS" if ambiguous else "UNRESOLVED",context=binding))
    return (TableCandidate(table_id=table_id,region=region(page,space,union([c.region.bbox for c in output]),"rt-"+page.page_id.root),
                           row_ids=tuple(row_ids),column_ids=cols,cells=tuple(output)),)


def metadata_candidates(lines,tables,crop):
    candidates=[]
    patterns={"entity":r"\b(company|corporation|cong ty|c\u00f4ng ty)\b",
              "period":r"\b(quarter|quy|qu\u00fd|year|nam|n\u0103m)\b|\d{1,2}/\d{1,2}/\d{4}",
              "scope":r"\b(separate|consolidated|rieng|ri\u00eang|hop nhat|h\u1ee3p nh\u1ea5t)\b",
              "unit":r"\b(VND|unit|don vi|\u0111\u01a1n v\u1ecb)\b","measure":r"%|\b(ratio|count)\b"}
    for line in lines:
        if line.hidden or line.administrative:continue
        kinds=[kind for kind,pattern in patterns.items() if re.search(pattern,line.raw_text,re.I)]
        if line.region.bbox.y0>=crop.y1-crop.height*.08:kinds.append("header")
        if line.region.bbox.y1<=crop.y0+crop.height*.08:kinds.append("footer")
        for kind in kinds:candidates.append(MetadataCandidate(kind=kind,raw_text=line.raw_text,region=line.region,evidence_refs=(line.span_id,)))
    for table in tables:
        for cell in table.cells:
            if cell.header_candidate:candidates.append(MetadataCandidate(kind="header",raw_text=cell.raw_text,region=cell.region,evidence_refs=cell.word_ids))
    if len(candidates)>1024:raise ContractError("METADATA_CANDIDATE_LIMIT")
    return tuple(candidates)


def actual_transform(pdfpage,width,height):
    from pypdfium2 import raw as r
    left,bottom,right,top=pdfpage.get_cropbox()
    rotation=pdfpage.get_rotation()
    # Actual bitmap dimensions + renderer-resolved CropBox/rotation, not nominal DPI.
    sx=width/(right-left);sy=height/(top-bottom)
    rx=width/(top-bottom);ry=height/(right-left)
    coefficients={0:(sx,0,0,-sy,-left*sx,top*sy),
                  90:(0,ry,rx,0,-bottom*rx,-left*ry),
                  180:(-sx,0,0,sy,right*sx,-bottom*sy),
                  270:(0,-ry,-rx,0,top*rx,right*ry)}[rotation]
    forward=Affine(**dict(zip(("a","b","c","d","e","f"),coefficients,strict=True)))
    inverse=forward.inverse()
    # PDFium internally rounds its page/device matrix to float32. Validate its
    # mapping with a bound of 8 float32 relative eps in source points. Transport
    # retains the exact-edge double transform; RasterProvenance allows only ULPs.
    tolerance=8*2**-23*max(1.0,abs(left),abs(bottom),abs(right),abs(top))
    if tolerance>min((right-left)/width,(top-bottom)/height)*.01:
        raise ContractError("UNREPRESENTABLE_RENDER_GEOMETRY")
    for x,y in ((0,0),(width,0),(0,height),(width//2,height//2)):
        px=ctypes.c_double();py=ctypes.c_double()
        if not r.FPDF_DeviceToPage(pdfpage,0,0,width,height,0,x,y,px,py):raise ContractError("RENDER_MAPPING_FAILED")
        expected=inverse.apply(x,y)
        if max(abs(expected[0]-px.value),abs(expected[1]-py.value))>tolerance:raise ContractError("RENDER_MAPPING_MISMATCH")
    return forward


def crop_raster(image,provenance,source_box,*,clip=False):
    """Actual pixel crop, outward rounding <=1 pixel/edge, translated affine provenance."""
    coverage=intersection(provenance.source_coverage,source_box)
    if coverage is None or (coverage!=source_box and not clip):raise ContractError("INVALID_CROP")
    corners=[provenance.transform.apply(x,y) for x in (coverage.x0,coverage.x1) for y in (coverage.y0,coverage.y1)]
    left=max(0,math.floor(min(p[0] for p in corners)));top=max(0,math.floor(min(p[1] for p in corners)))
    right=min(image.width,math.ceil(max(p[0] for p in corners)));bottom=min(image.height,math.ceil(max(p[1] for p in corners)))
    if right<=left or bottom<=top:raise ContractError("INVALID_CROP")
    result=image.crop((left,top,right,bottom));m=provenance.transform
    mapped=m.model_copy(update={"e":m.e-left,"f":m.f-top})
    # Pixel edge rounding expands actual source coverage; record that actual coverage.
    # Invert in crop-local pixels to avoid cancellation against the page translation.
    inv=mapped.inverse()
    points=[inv.apply(x,y) for x in (0,result.width) for y in (0,result.height)]
    edges=(min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points))
    requested=(coverage.x0,coverage.y0,coverage.x1,coverage.y1)
    # Snap only inverse-affine arithmetic roundoff to the requested edge. Keep
    # real outward pixel rounding; never shrink an actual clipped region to fit.
    frame_magnitude=max(1.0,*(abs(v) for v in requested))
    actual=box(tuple(target if abs(value-target)<=32*math.ulp(frame_magnitude) else value
                     for value,target in zip(edges,requested,strict=True)))
    actual=intersection(actual,provenance.source_coverage)
    import io
    encoded=io.BytesIO();result.save(encoded,format="PNG")
    return result,provenance.model_copy(update={"raster_id":provenance.raster_id+"-crop","sha256":digest(encoded.getvalue()),
        "width":result.width,"height":result.height,"stride_bytes":result.width*len(result.getbands()),
        "raster_space":provenance.raster_space+"-crop","transform":mapped,"source_coverage":actual,"source_coverage_polygon":None,
        "clipped":True,"clip_box":actual,"clip_reason":"REQUESTED_REGION_PIXEL_OUTWARD_ROUNDING",
        "parent_raster_hash":provenance.sha256})


class PageWindowInspection(NamedTuple):
    source_page_count: int
    pages: tuple[PageInspection, ...]
    profile: dict[str, float]


def inspect_page_window(data: bytes, request: WorkerRequest, output: Path, catalog: SyntheticCatalog,
                        *, start: int, count: int) -> PageWindowInspection:
    """Observe a bounded part of the exact original without a publishable NativeResult."""
    if (type(start) is not int or start < 0 or type(count) is not int
            or not 0 < count <= min(request.limits.max_pages, request.budget.max_batch_items)):
        raise ContractError("INVALID_PAGE_WINDOW")
    total, pages, _, times = _extract_pdf(data, request, output, catalog, window=range(start, start+count))
    return PageWindowInspection(total, tuple(pages), times)


def process_pdf(data: bytes,request: WorkerRequest,output: Path,catalog: SyntheticCatalog) -> NativeResult:
    _, pages, handoffs, times = _extract_pdf(data, request, output, catalog)
    return native_result(request,pages,handoffs,times)


def process_native_window(data,request,output,catalog):
    window=request.window
    total,pages,handoffs,times=_extract_pdf(data,request,output,catalog,
        window=range(window.start,window.start+window.count),handoff=True)
    return native_result(request,pages,handoffs,times,window=window,source_page_count=total)


def native_result(request,pages,handoffs,times,**window):
    routes={p.route.route for p in pages}
    route=next(iter(routes)) if len(routes)==1 else "AMBIGUOUS" if "AMBIGUOUS" in routes else "HYBRID"
    kind=NativeWindowResult if window else NativeResult
    result=kind(source=request.source,encrypted=False,pages=tuple(pages),route=route,
                ocr_requirements=tuple(handoffs),profile=times,**window)
    if len(result.model_dump_json().encode())>request.limits.max_output_bytes:raise ContractError("OUTPUT_SIZE_LIMIT")
    return result


def _extract_pdf(data, request, output, catalog, *, window=None, handoff=False):
    catalog.require(data)
    if digest(data)!=request.source.sha256 or len(data)!=request.source.byte_length:raise ContractError("SOURCE_HASH_MISMATCH")
    limits=request.limits
    if len(data)>limits.max_source_bytes or request.budget.vram_bytes!=0:raise ContractError("NATIVE_BUDGET_REJECTED")
    import pypdfium2 as pdfium
    from pypdfium2 import raw as r
    output.mkdir(parents=True,exist_ok=True)
    times={};started=time.perf_counter();cpu=time.process_time()
    try:document=pdfium.PdfDocument(data)
    except pdfium.PdfiumError as error:
        raise ContractError("PDF_PASSWORD_REQUIRED" if error.err_code==r.FPDF_ERR_PASSWORD else "PDF_OPEN_FAILED") from error
    times["pdf_open_ms"]=(time.perf_counter()-started)*1000
    pages=[];handoffs=[];raster_bytes=0
    with document:
        total_pages=len(document)
        if window is None and total_pages>min(32,limits.max_pages,request.budget.max_batch_items):raise ContractError("PAGE_LIMIT")
        if window is not None and window.stop>total_pages:raise ContractError("PAGE_WINDOW_OUT_OF_RANGE")
        encrypted=r.FPDF_GetSecurityHandlerRevision(document)!=-1
        if encrypted:raise ContractError("ENCRYPTED_PDF_UNSUPPORTED")
        for index in range(total_pages) if window is None else window:
            if request.execution.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")==0:
                raise ContractError("DEADLINE_EXCEEDED")
            inspect_start=time.perf_counter();native_time=render_time=crop_time=0.0
            with closing(document[index]) as page:
                ref=PageRef(source=request.source,page_id=PageId(f"p-{request.source.revision_id.root}-{index}"),
                            physical_index=index,physical_number=index+1,printed_label=document.get_page_label(index) or None)
                media=box(page.get_mediabox());crop=box(page.get_cropbox());risks=[]
                if not media.contains(crop):raise ContractError("CROP_OUTSIDE_MEDIA_UNSUPPORTED")
                rotation=page.get_rotation();w,h=page.get_size()
                geometry=PageGeometry(page=ref,media_box=media,crop_box=crop,pdf_rotation=rotation,
                    display_orientation="portrait" if h>w else "landscape" if w>h else "square")
                space=CoordinateSpace(space_id="source-"+ref.page_id.root,unit="pdf_point",orientation="original",origin="bottom_left",bounds=media)
                annotations=[]
                count=r.FPDFPage_GetAnnotCount(page)
                if count>limits.max_objects_per_page:raise ContractError("ANNOTATION_LIMIT")
                for n in range(max(0,count)):
                    annot=r.FPDFPage_GetAnnot(page,n)
                    try:
                        rect=r.FS_RECTF()
                        if r.FPDFAnnot_GetRect(annot,rect):
                            try:annotations.append(box((rect.left,rect.bottom,rect.right,rect.top)))
                            except ValueError:risks.append("INVALID_ANNOTATION_GEOMETRY")
                    finally:r.FPDFPage_CloseAnnot(annot)
                images=[];objects=0
                for obj in page.get_objects(max_depth=1):
                    objects+=1
                    if objects>limits.max_objects_per_page:raise ContractError("PAGE_OBJECT_LIMIT")
                    if obj.type==r.FPDF_PAGEOBJ_FORM:risks.append("FORM_OBJECT_GEOMETRY_UNRESOLVED")
                    if obj.type==r.FPDF_PAGEOBJ_IMAGE:
                        bounds=box(obj.get_bounds());iw,ih=obj.get_px_size();matrix=obj.get_matrix()
                        images.append(ImageOccurrence(occurrence_id=f"image-{ref.page_id.root}-{len(images)}",bbox=bounds,
                            matrix=Affine(a=float(matrix.a),b=float(matrix.b),c=float(matrix.c),d=float(matrix.d),e=float(matrix.e),f=float(matrix.f)),
                            pixel_width=iw,pixel_height=ih,placement_ppi_x=iw*72/math.hypot(matrix.a,matrix.b),
                            placement_ppi_y=ih*72/math.hypot(matrix.c,matrix.d)))
                ns=time.perf_counter();glyphs=[]
                with closing(page.get_textpage()) as textpage:
                    if textpage.count_chars()>limits.max_glyphs_per_page:raise ContractError("GLYPH_LIMIT")
                    raw=textpage.get_text_range(errors="replace")
                    for i in range(textpage.count_chars()):
                        value=r.FPDFText_GetUnicode(textpage,i)
                        char=chr(value) if 0<=value<=0x10ffff else "\ufffd"
                        try:
                            bounds=box(textpage.get_charbox(i))
                            if not media.contains(bounds):bounds=None;risks.append("GLYPH_OUTSIDE_MEDIA")
                        except (ValueError,pdfium.PdfiumError):bounds=None
                        textobj=r.FPDFText_GetTextObject(textpage,i)
                        mode=r.FPDFTextObj_GetTextRenderMode(textobj) if textobj else -1
                        flags=ctypes.c_int();buffer=ctypes.create_string_buffer(256)
                        length=r.FPDFText_GetFontInfo(textpage,i,buffer,256,flags)
                        font=buffer.value.decode("utf-8",errors="replace") if 0<length<=256 else None
                        glyphs.append(Glyph(glyph_id=f"g-{ref.page_id.root}-{i}",index=i,raw_text=char,bbox=bounds,
                            font_name=font,font_size=float(r.FPDFText_GetFontSize(textpage,i)),hidden=mode in (3,7),
                            administrative=bounds is not None and any(intersection(bounds,a) for a in annotations)))
                words,lines=spans(glyphs,ref,space);tables=simple_tables(words,ref,space)
                native_time=(time.perf_counter()-ns)*1000
                body=[g for g in glyphs if g.bbox is not None and not g.hidden and not g.administrative and not g.raw_text.isspace() and crop.contains(g.bbox)]
                if any(g.hidden for g in glyphs):risks.append("HIDDEN_TEXT_NOT_VERIFIED")
                visible_lines=[line for line in lines if not line.hidden and not line.administrative]
                if "FORM_OBJECT_GEOMETRY_UNRESOLVED" in risks:route="UNSUPPORTED";reasons=tuple(dict.fromkeys(risks));plan=("render_composed","request_ocr","review_structure")
                elif risks:route="AMBIGUOUS";reasons=tuple(dict.fromkeys(risks));plan=("render_composed","review_structure")
                elif images and not body:route="SCANNED";reasons=("NO_NATIVE_BODY",);plan=("render_composed","request_ocr")
                elif images and body:route="HYBRID";reasons=("IMAGE_AND_NATIVE_BODY",);plan=("extract_native_candidates","render_composed","request_ocr")
                elif body and (tables or len(visible_lines)>=2):route="NATIVE";reasons=("VISIBLE_GEOMETRIC_BODY",);plan=("extract_native_candidates","render_composed")
                else:route="AMBIGUOUS";reasons=("INSUFFICIENT_BODY_STRUCTURE",);plan=("render_composed","review_structure")
                required=("ocr_text_and_geometry",) if images or route in ("SCANNED","UNSUPPORTED") else ()
                coverage=min(1.0,sum(g.bbox.width*g.bbox.height for g in body)/(crop.width*crop.height))
                decision=RouteDecision(page=ref,route=route,reasons=reasons,required_capabilities=required,
                    evidence_refs=tuple(g.glyph_id for g in body)+tuple(im.occurrence_id for im in images),extraction_plan=plan,
                    body_glyphs=len(body),body_bbox_coverage=coverage)
                regional=[]
                # All overlapping image planes share one composed region, not independent votes.
                if images:
                    covered=intersection(union([im.bbox for im in images]),crop)
                    if covered:
                        regional.append(decision.model_copy(update={"region":region(ref,space,covered,"image-area-"+ref.page_id.root),
                            "route":"HYBRID" if body else "SCANNED","reasons":("COMPOSED_IMAGE_AREA_UNREAD",)}))
                for table in tables[:128]:
                    regional.append(decision.model_copy(update={"region":table.region,"route":"HYBRID" if images else "NATIVE",
                        "reasons":("NATIVE_TABLE_CANDIDATE_UNVERIFIED",)}))
                scale=limits.render_dpi/72;expected_w=math.ceil(w*scale);expected_h=math.ceil(h*scale)
                if expected_w*expected_h>min(limits.max_raster_pixels,request.budget.max_inflight_pixels):raise ContractError("RASTER_PIXEL_LIMIT")
                if expected_w*expected_h*4>request.budget.ram_bytes//2:raise ContractError("RASTER_RAM_LIMIT")
                rs=time.perf_counter()
                with closing(page.render(scale=scale)) as bitmap:
                    image=bitmap.to_pil()
                    if image.mode!="RGB":
                        with image:
                            converted=image.convert("RGB")
                        image=converted
                    raster_bytes+=bitmap.stride*bitmap.height
                    transform=actual_transform(page,bitmap.width,bitmap.height)
                    # Hash identifies stored PNG bytes, not a plane or nominal DPI sample.
                    import io
                    encoded=io.BytesIO();image.save(encoded,format="PNG");png=encoded.getvalue()
                    atomic_write(output/f"page-{index}.png",png)
                    provenance=RasterProvenance(raster_id="raster-"+ref.page_id.root,page=ref,kind="composed_page_raster",sha256=digest(png),
                        width=bitmap.width,height=bitmap.height,channels=3,stride_bytes=image.width*3,
                        render_dpi_x=bitmap.width/w*72,render_dpi_y=bitmap.height/h*72,embedded_dpi_x=None,embedded_dpi_y=None,
                        placement_ppi_x=None,placement_ppi_y=None,source_space=space.space_id,raster_space="pixels-"+ref.page_id.root,
                        transform=transform,source_coverage=crop,clipped=crop!=media,clip_reason="PDF_CROPBOX" if crop!=media else None,
                        clip_box=crop if crop!=media else None,composition_status="recorded",composition_refs=("pdfium-page-display-list",),
                        image_occurrences=tuple(im.occurrence_id for im in images))
                    render_time=(time.perf_counter()-rs)*1000
                    cs=time.perf_counter()
                    sample=box((crop.x0+crop.width/4,crop.y0+crop.height/4,crop.x1-crop.width/4,crop.y1-crop.height/4))
                    cropped,_=crop_raster(image,provenance,sample);cropped.close();crop_time=(time.perf_counter()-cs)*1000;image.close()
                pages.append(PageInspection(geometry=geometry,source_space=space,raw_text=raw,glyphs=tuple(glyphs),words=words,lines=lines,
                    images=tuple(images),annotation_boxes=tuple(annotations),risks=tuple(dict.fromkeys(risks)),route=decision,tables=tables,
                    raster=provenance,renderer="pypdfium2-5.15.2",metadata=metadata_candidates(lines,tables,crop),region_routes=tuple(regional)))
                if required and (window is None or handoff):
                    handoffs.append(OcrRequirement(task_id=request.attempt.task_id.root+f"-p{index}",item_id=f"ocr-item-{ref.page_id.root}",source=request.source,
                        region=region(ref,space,crop,"ocr-region-"+ref.page_id.root),raster=provenance,attempt=request.attempt,
                        execution=request.execution,budget=request.budget,required_capabilities=required,reasons=reasons))
                for key,value in (("inspection_ms",(time.perf_counter()-inspect_start)*1000-native_time-render_time-crop_time),
                                  ("native_extraction_ms",native_time),("render_ms",render_time),("crop_ms",crop_time)):
                    times[key]=times.get(key,0.0)+max(0.0,value)
    times.update(cpu_ms=(time.process_time()-cpu)*1000,total_ms=(time.perf_counter()-started)*1000,raster_buffer_bytes=float(raster_bytes),
                 temporary_bytes=float(sum(p.stat().st_size for p in output.iterdir() if p.is_file())))
    if times["temporary_bytes"]>request.budget.temp_bytes:raise ContractError("TEMP_BUDGET_EXCEEDED")
    return total_pages, pages, handoffs, times
