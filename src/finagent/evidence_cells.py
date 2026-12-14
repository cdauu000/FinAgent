"""Lexical comparison for source-bound cell observations with unresolved semantics."""
from math import hypot
import re

from .contracts.base import ContractError
from .contracts.geometry import Box
from .contracts.native import LocaleProfile
from .local_store import digest
from .native_numbers import normalize


def rejoin_grouped_cell(observation, raster):
    """Reconnect detector fragments on one baseline while preserving every printed separator."""
    if (observation.status!="READ" or observation.input_sha256!=raster.sha256
            or observation.region.page!=raster.page or observation.region.space.space_id!=raster.source_space
            or not raster.source_coverage.contains(observation.region.bbox)):
        return None
    fragments=(observation.raw_text or "").strip().splitlines()
    if not 2<=len(fragments)<=8 or len(fragments)!=len(observation.detected_regions):
        return None
    fragments=[part.strip() for part in fragments]
    if any(not left.endswith(".") and not right.startswith(".") for left,right in zip(fragments,fragments[1:])):
        return None
    joined="".join(fragments)
    if not re.fullmatch(r"(?:[-+]?\d{1,3}(?:\.\d{3})+|\(\d{1,3}(?:\.\d{3})+\))",joined):
        return None
    boxes=[]
    for region in observation.detected_regions:
        b=region.bbox
        corners=[raster.transform.apply(x,y) for x in (b.x0,b.x1) for y in (b.y0,b.y1)]
        xs,ys=zip(*corners,strict=True)
        boxes.append((min(xs),max(xs),min(ys),max(ys)))
    for a,b in zip(boxes,boxes[1:]):
        height=min(a[3]-a[2],b[3]-b[2])
        overlap=min(a[3],b[3])-max(a[2],b[2])
        gap=b[0]-a[1]
        if (b[0]<=a[0] or overlap<height*2/3 or gap>height/2
                or gap< -min(a[1]-a[0],b[1]-b[0])/4):
            return None
    return joined


def reconstruct_grouped_symbols(observation, raster, symbols):
    """Join separator-adjacent fragments only when one cell owns the original ink boxes."""
    if (observation.status!="READ" or observation.input_sha256!=raster.sha256
            or observation.region.page!=raster.page or observation.region.space.space_id!=raster.source_space
            or not raster.source_coverage.contains(observation.region.bbox) or not 3<=len(symbols)<=128):
        return None
    raw=(observation.raw_text or "").strip()
    if not re.fullmatch(r"[0-9.()+\-]+(?:[ \t]+[0-9.()+\-]+){1,7}",raw):
        return None
    parts=raw.split()
    if any(not (left.endswith(".") or right.startswith(".")) for left,right in zip(parts,parts[1:])):
        return None
    joined="".join(parts)
    if not re.fullmatch(r"(?:[-+]?[0-9]{1,3}(?:\.[0-9]{3})+|\([0-9]{1,3}(?:\.[0-9]{3})+\))",joined):
        return None
    if len(joined)!=len(symbols) or any(symbol.get("text")!=char for char,symbol in zip(joined,symbols,strict=True)):
        return None
    baseline=symbols[0].get("baseline")
    if (not isinstance(baseline,(list,tuple)) or len(baseline)!=2 or
            any(not isinstance(point,(list,tuple)) or len(point)!=2 or any(type(v) is not int for v in point)
                for point in baseline)):
        return None
    (bx0,by0),(bx1,by1)=baseline
    if not (0<=bx0<bx1<=raster.width and 0<by0<raster.height and 0<by1<raster.height):
        return None
    boxes=[]
    for symbol in symbols:
        box=symbol.get("box")
        if (not isinstance(box,(list,tuple)) or len(box)!=4 or any(type(v) is not int for v in box)
                or symbol.get("baseline")!=baseline or symbol.get("line")!=symbols[0].get("line")):
            return None
        x0,y0,x1,y1=box
        ink=symbol.get("ink_pixels")
        if not (0<x0<x1<raster.width and 0<y0<y1<raster.height and type(ink) is int and 0<ink<=(x1-x0)*(y1-y0)):
            return None
        corners=[raster.inverse_transform.apply(x,y) for x in (x0,x1) for y in (y0,y1)]
        source=Box(x0=min(x for x,_ in corners),y0=min(y for _,y in corners),
                   x1=max(x for x,_ in corners),y1=max(y for _,y in corners))
        if not observation.region.bbox.contains(source):
            return None
        boxes.append(box)
    digits=[box for char,box in zip(joined,boxes,strict=True) if char.isdigit()]
    middle=len(digits)//2
    width=sorted(b[2]-b[0] for b in digits)[middle]
    height=sorted(b[3]-b[1] for b in digits)[middle]
    if abs(by0-by1)>height/4 or any(left[0]>=right[0] or right[0]-left[2]<-width/4
                                  for left,right in zip(boxes,boxes[1:])):
        return None
    if any(abs(y1-(by0+(by1-by0)*((x0+x1)/2-bx0)/(bx1-bx0)))>height/3 for x0,_,x1,y1 in digits):
        return None
    position=0
    for part in parts[:-1]:
        position+=len(part)
        if boxes[position][0]-boxes[position-1][2]>max(2,width*0.60):
            return None
    return joined


def isolate_cell_words(words, target):
    """Use whole recognizer words inside the cell, withholding any boundary conflict."""
    selected=[]
    for text, region in words:
        if region.page!=target.page or region.space!=target.space:
            raise ContractError("OCR_CELL_WORD_SOURCE")
        if target.bbox.contains(region.bbox):
            selected.append((text,region))
        elif crosses_cell_boundary(region,target):
            return ()
    return tuple(selected)


def crosses_cell_boundary(region,target):
    b,t=region.bbox,target.bbox
    return (not t.contains(b) and b.x0<t.x1 and t.x0<b.x1 and b.y0<t.y1 and t.y0<b.y1)


def resegment_cell(target,peers,raster,*,edge_trim=False):
    """Plan a fresh cell crop from verified column anchors, never from crossing text."""
    if (not peers or target.page!=raster.page or target.space.space_id!=raster.source_space
            or not raster.source_coverage.contains(target.bbox)):
        return None

    def projected(box,transform):
        xs,ys=zip(*(transform.apply(x,y) for x in (box.x0,box.x1) for y in (box.y0,box.y1)),strict=True)
        return Box(x0=min(xs),y0=min(ys),x1=max(xs),y1=max(ys))

    cell=projected(target.bbox,raster.transform)
    xmargin,ymargin=cell.height/(10 if edge_trim else 2),cell.height/5
    left,right=max(0.0,cell.x0-xmargin),min(float(raster.width),cell.x1+xmargin)
    for peer in peers:
        if peer.page!=target.page or peer.space!=target.space or not raster.source_coverage.contains(peer.bbox):
            return None
        other=projected(peer.bbox,raster.transform)
        overlap=min(other.y1,cell.y1)-max(other.y0,cell.y0)
        if overlap<min(cell.height,other.height)/2:
            return None
        if other.x1<cell.x0:
            left=max(left,(other.x1+cell.x0)/2)
        elif cell.x1<other.x0:
            right=min(right,(cell.x1+other.x0)/2)
        else:
            return None
    pixels=Box(x0=left,x1=right,y0=max(0.0,cell.y0-ymargin),y1=min(float(raster.height),cell.y1+ymargin))
    source=projected(pixels,raster.inverse_transform)
    if source==target.bbox or not raster.source_coverage.contains(source):
        return None
    return target.model_copy(update={"bbox":source})


def rule_free_cell_columns(image):
    """Trim detached outer rules that extend beyond the text band."""
    width,height=image.size
    if not 24<=width<=4096 or not 16<=height<=128:
        return None
    with image.convert("L") as gray:
        pixels=gray.load()
        counts=[sum(pixels[x,y]<128 for y in range(height)) for x in range(width)]
        text_rows=[y for y in range(height) if any(pixels[x,y]<128 for x in range(width//4,3*width//4))]
    if not text_rows or text_rows[0]<2 or text_rows[-1]>height-3:
        return None
    margin=min(12,width//5)

    def strip_edge(edge):
        strong=[x for x in range(margin) if edge[x]>=height-2]
        if not strong or strong[-1]-strong[0]>=3 or strong[-1]+1>=margin:
            return 0
        after=strong[-1]+1
        if any(edge[x]>1 for x in range(strong[0])) or edge[after]>1:
            return 0
        return after

    left,right=strip_edge(counts),width-strip_edge(counts[::-1])
    if (left,right)==(0,width) or right-left<width*0.8 or not any(v>=4 for v in counts[left:right]):
        return None
    return left,right


def detached_rule_crop(image, raw, symbols):
    """Return a pixel rectangle only when every removed glyph is a detached rule."""
    if not 1 <= len(symbols) <= 128 or len(raw) > 256:
        return None
    columns = rule_free_cell_columns(image)
    if columns is None:
        return None
    left, right = columns
    width, height = image.size
    if any(not isinstance(symbol, dict) for symbol in symbols):
        return None
    glyphs = [symbol.get("text") for symbol in symbols]
    if any(type(char) is not str or len(char) != 1 for char in glyphs):
        return None
    if glyphs != list("".join(raw.split())) or "|" not in glyphs:
        return None
    if not any(char.isascii() and char.isdecimal() for char in glyphs):
        return None
    if any(re.fullmatch(r"[0-9.,()+|−-]", char) is None for char in glyphs):
        return None
    line = symbols[0].get("line")
    if type(line) is not int:
        return None
    with image.convert("L") as gray:
        for symbol, char in zip(symbols, glyphs, strict=True):
            box = symbol.get("box")
            if (symbol.get("line") != line or not isinstance(box, (tuple, list)) or len(box) != 4
                    or any(type(edge) is not int for edge in box)):
                return None
            x0, y0, x1, y1 = box
            if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
                return None
            with gray.crop(tuple(box)) as glyph:
                if not sum(glyph.histogram()[:128]):
                    return None
            if char == "|":
                if not ((x1 <= left or x0 >= right) and y0 <= 1 and y1 >= height - 1):
                    return None
            elif not left <= x0 < x1 <= right:
                return None
    return left, 0, right, height


def recovery_targets(comparison, rows, source, physical_page):
    """Choose only unresolved cells from a prior source-bound engine comparison."""
    if (comparison.get("source")!=source or comparison.get("page")!=physical_page
            or comparison.get("financial_admission") is not False):
        raise ContractError("CELL_RECOVERY_SCOPE")
    entries=comparison.get("cells",())
    pins={cell["item_id"]:cell for cell in entries}
    if len(pins)!=len(entries) or set(pins)!=set(rows):
        raise ContractError("CELL_RECOVERY_ITEM_SET")
    pending={}
    for identifier,row in rows.items():
        cell=pins[identifier]
        if (cell["row"],cell["column"])!=(row["row"],row["column"]):
            raise ContractError("CELL_RECOVERY_BINDING")
        lexical=cell["locales"]
        supported=any(v["numeric_match"] is True or (v.get("marks") in
                      (["DASH","DASH"],["BLANK","BLANK"],["N_A","N_A"])) for v in lexical.values())
        if cell["literal_match"] is not True or not supported:
            pending[identifier]=cell["input_sha256"]
    return pending


def recovery_sampling(comparison, rows, raster, current_dpi):
    """Resample small glyphs with a lexical parsing defect, within the DEV DPI cap."""
    pending=recovery_targets(comparison,rows,raster.page.source.model_dump(mode="json"),raster.page.physical_number)
    transform=raster.transform
    x_scale,y_scale=hypot(transform.a,transform.b),hypot(transform.c,transform.d)
    small_glyphs=[]
    for cell in comparison["cells"]:
        identifier=cell["item_id"]
        if identifier not in pending or cell["statuses"]!=["READ","READ"]:
            continue
        parse_defect=any(
            "NUMERIC" in pair["statuses"] and any(status in {"AMBIGUOUS","INVALID"} for status in pair["statuses"])
            for pair in cell["locales"].values())
        bounds=rows[identifier]["region"]["bbox"]
        estimated_pixels=min((bounds["x1"]-bounds["x0"])*x_scale,(bounds["y1"]-bounds["y0"])*y_scale)
        if parse_defect and 0<estimated_pixels<22:
            small_glyphs.append(estimated_pixels)
    if not small_glyphs:
        return None
    return next((dpi for dpi in (180,200,216) if dpi>current_dpi and
                 min(small_glyphs)*dpi/current_dpi>=22),None)


def lexical_comparison(observation,profile):
    if observation.status not in {"READ","EMPTY"}:
        return {"status":observation.status,"literal_sha256":None,"locales":{}}
    text=(observation.raw_text or "").strip()
    interpretations={}
    for locale in ("vi-VN","en-US"):
        parsed=normalize(text,role="amount",locale=LocaleProfile(locale=locale),profile=profile)
        number=parsed.number
        value=number.value if number is not None else None
        interpretations[locale]={"status":parsed.status,"mark":number.mark if number else None,
            "presence":number.presence if number else None,
            "value_sha256":digest(value.value.encode()) if value is not None else None}
    return {"status":observation.status,"literal_sha256":digest(text.encode()),
            "sign":"negative" if text not in ("","-","–","—") and (text.startswith("-") or
                       text.startswith("(") and text.endswith(")")) else "explicit_positive" if text.startswith("+") else None,
            "period_separators":text.count("."),"comma_separators":text.count(","),"locales":interpretations}
