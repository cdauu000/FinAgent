"""Source-bound OCR table hypotheses for development inspection."""
import re
import unicodedata

from .contracts.base import ContractError
from .contracts.context import BindingEvidence, ContextBinding, EvidenceRef
from .contracts.geometry import Box
from .contracts.numeric import DecimalValue


STATEMENTS = {
    "balance_sheet": ("BANG CAN DOI KE TOAN","BAO CAO TINH HINH TAI CHINH","BALANCE SHEET"),
    "income_statement": ("BAO CAO KET QUA HOAT DONG KINH DOANH","BAO CAO KET QUA KINH DOANH","INCOME STATEMENT"),
    "cash_flow": ("BAO CAO LUU CHUYEN TIEN TE","STATEMENT OF CASH FLOWS"),
}
GROUPED_AMOUNT = re.compile(r"[-+]?\d{1,3}(?:[.,]\d{3}){1,8}|\(\d{1,3}(?:[.,]\d{3}){1,8}\)")
CELL_LITERAL = re.compile(r"[-+]?\d{1,26}|\(\d{1,26}\)|[-–—]")
DATE = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{4}\b")
UNIT = re.compile(r"^DON VI(?: TINH)?\s*[:\-]?\s*(?:(NGHIN|NGAN|TRIEU|TY)\s+)?(VND|DONG|USD|GBP)[.]?$")
SCALES={None:"1","NGHIN":"1000","NGAN":"1000","TRIEU":"1000000","TY":"1000000000"}
SCOPE_LABELS={"consolidated":("HOP NHAT","CONSOLIDATED"),"separate":("RIENG LE","SEPARATE")}


def folded(text):
    return " ".join("".join(c for c in unicodedata.normalize("NFD",text.upper().replace("đ","d").replace("Đ","D"))
                           if not unicodedata.combining(c)).split())


def reconstruct(words,region,transform):
    """Group in display order while retaining the original source coordinate references."""
    def display(bounds):
        points=[transform.apply(x,y) for x in (bounds.x0,bounds.x1) for y in (bounds.y0,bounds.y1)]
        xs,ys=zip(*points,strict=True)
        return min(xs),min(ys),max(xs),max(ys)

    rows=[]
    seen=set()
    placed=[(text,ref,display(ref.bbox)) for text,ref in words]
    for text,ref,(left,top,right,bottom) in sorted(placed,key=lambda w:(w[2][1],w[2][0])):
        bounds=ref.bbox
        if (ref.page!=region.page or ref.space!=region.space or not region.bbox.contains(bounds)
                or ref.region_id in seen or not text):
            raise ContractError("TABLE_WORD_BINDING")
        seen.add(ref.region_id)
        height=bottom-top
        center=(top+bottom)/2
        matching=next((r for r in rows if abs(center-r[0])<=min(height,r[1])*.45),None)
        if matching is None:
            rows.append((center,height,[(text,ref,left,right)]))
        else:
            matching[2].append((text,ref,left,right))
    lines=[sorted(items,key=lambda w:w[2]) for _,_,items in rows]
    labels=[folded(" ".join(text for text,_,_,_ in row)) for row in lines]
    heading_rows=[(i,name) for i,label in enumerate(labels)
                  for name,options in STATEMENTS.items() if any(option in label for option in options)]
    metadata={
        "statement":heading_rows,
        "scope":[i for i,text in enumerate(labels) if "HOP NHAT" in text or "CONSOLIDATED" in text
                 or "RIENG LE" in text or "SEPARATE" in text],
        "unit":[i for i,text in enumerate(labels) if "DON VI" in text or "CURRENCY" in text],
        "date":[i for i,text in enumerate(labels) if DATE.search(text)],
        "header":[i for i,text in enumerate(labels) if "CHI TIEU" in text or
                  ("MA SO" in text and "THUYET MINH" in text)],
    }
    left,_,right,_=display(region.bbox)
    tolerance=max(1.0,(right-left)*.008)
    clusters=[]
    for i,row in enumerate(lines):
        for text,_,_,right in row:
            if not GROUPED_AMOUNT.fullmatch(text):
                continue
            existing=next((indices for edge,indices in clusters if abs(right-edge)<=tolerance),None)
            if existing is None:
                clusters.append((right,{i}))
            else:
                existing.add(i)
    anchors=sorted(edge for edge,indices in clusters if len(indices)>=2)
    if not 2<=len(anchors)<=8:
        return lines,metadata,()

    cells=[]
    for i,row in enumerate(lines):
        hits={}
        for text,ref,_,right in row:
            possible=[j for j,edge in enumerate(anchors) if abs(right-edge)<=tolerance]
            if len(possible)==1 and (GROUPED_AMOUNT.fullmatch(text) or CELL_LITERAL.fullmatch(text)):
                hits.setdefault(possible[0],[]).append((text,ref))
        if not any(right<anchors[0]-tolerance and any(c.isalpha() for c in text) for text,_,_,right in row):
            continue
        for column,group in sorted(hits.items()):
            if len(group)==1:
                text,ref=group[0]
                cells.append((i,column,text,ref))
    rows_with_cells={}
    for row,_,_,_ in cells:
        rows_with_cells[row]=rows_with_cells.get(row,0)+1
    paired=sum(count>=2 for count in rows_with_cells.values())
    if paired<2:
        return lines,metadata,()
    first_body=min(row for row,count in rows_with_cells.items() if count>=2)
    title=max((row for row,_ in heading_rows if row<first_body),default=None)
    header_evidence=table_headers(lines,labels,title,first_body,anchors,tolerance,region)
    output=[]
    for i,column,text,ref in cells:
        if i<first_body:
            continue
        output.append((text,ref,unresolved_binding(region,i,column,header_evidence)))
    return lines,metadata,tuple(output)


def line_region(table,refs,identifier):
    boxes=[ref.bbox for ref in refs]
    return table.model_copy(update={"region_id":f"{table.page.page_id.root}-{identifier}",
        "bbox":Box(x0=min(b.x0 for b in boxes),y0=min(b.y0 for b in boxes),
                   x1=max(b.x1 for b in boxes),y1=max(b.y1 for b in boxes))})


def table_headers(lines,labels,title,end,anchors,tolerance,table):
    if title is None:
        return (),{},None,None
    scopes,units,dates={}, {}, {}
    for i in range(title,end):
        evidence=line_region(table,[ref for _,ref,_,_ in lines[i]],f"header-{i}")
        for scope,phrases in SCOPE_LABELS.items():
            if any(phrase in labels[i] for phrase in phrases):
                scopes.setdefault(scope,evidence)
        if match:=UNIT.match(labels[i]):
            scale,currency=match.groups()
            units.setdefault(("VND" if currency=="DONG" else currency,SCALES[scale]),evidence)
        for literal,ref,_,right in lines[i]:
            columns=[j for j,edge in enumerate(anchors) if abs(right-edge)<=tolerance]
            if len(columns)==1 and DATE.fullmatch(literal):
                dates.setdefault(columns[0],{}).setdefault(literal,ref)
    proofs=[]
    scope=next(iter(scopes)) if len(scopes)==1 else None
    proofs.extend(assertion("scope","header",ref,value) for value,ref in scopes.items())
    unit=next(iter(units)) if len(units)==1 else None
    for values,ref in units.items():
        proofs.extend(assertion(field,"header",ref,value)
                      for field,value in zip(("currency","unit_multiplier"),values,strict=True))
    return tuple(proofs),dates,scope,unit


def assertion(field,level,ref,value):
    return BindingEvidence(field=field,level=level,asserted_value=value,disposition="supports",
        evidence=EvidenceRef(evidence_id=ref.region_id.root,region=ref,kind="ocr_observation"))


def unresolved_binding(table,row,column,header):
    page=table.page
    root=page.page_id.root
    proofs,dates,scope,unit=header
    evidence=list(proofs)
    header_path=()
    if len(dates.get(column,{}))==1:
        literal,date_ref=next(iter(dates[column].items()))
        evidence.append(assertion("header_path","column",date_ref,literal))
        header_path=(date_ref.region_id.root,)
    known=({"scope"} if scope else set())|({"currency","unit_multiplier"} if unit else set())
    return ContextBinding(source=page.source,document_id=page.source.document_id,statement_id="statement-"+root,
        table_id="table-"+root,subtable_id=None,header_path=header_path,row_id=f"row-{root}-{row}",column_id=f"col-{root}-{column}",
        row_role="unknown",column_role="unknown",concept=None,period=None,scope=scope,measure=None,currency=unit[0] if unit else None,
        unit_multiplier=DecimalValue(value=unit[1],scale=0) if unit else None,precision=None,basis=None,state="AMBIGUOUS",
        ambiguities=tuple(field for field in ("concept","period","scope","measure","currency","unit_multiplier",
                                               "precision","basis","row_role","column_role") if field not in known),
        evidence=tuple(evidence))
