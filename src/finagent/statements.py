"""Versioned synthetic layout. The declarative rows and signed sums have no real-use authority."""
from datetime import date, timedelta
import hashlib
import json
import re

from .contracts.base import ContractError
from .contracts.context import BindingEvidence, ContextBinding, EvidenceRef, FlowPeriod, SourcePrecision, StockPeriod
from .contracts.native import LocaleProfile
from .contracts.numeric import parse_integer, parse_decimal
from .contracts.ocr import EvidenceSupportSet, OcrCandidate
from .native_numbers import normalize
from .table_structure import folded

POLICY = "synthetic-m3-v1"
TEMPLATE = "synthetic-statements-1.0"
LAYOUT = {"id":TEMPLATE, "authority":"CONTROLLED_SYNTHETIC_DEVELOPMENT", "policy":POLICY,
          "currency":"VND","basis":"book","precision":"exact","scope":("consolidated","separate"),
          "repeated_headers":"same-labels-and-column-origins",
          "period_kind":{"B01":"stock","B02":"flow","B03":"flow","TM14":"flow"}}

# The authored indirect layout prints already-signed adjustments and both subtotals.
# These optional rows carry no mapping authority for a public source.
INDIRECT_START = "CashStartPretax"
INDIRECT_SUBTOTAL = "CashBeforeWorkingCapital"
INDIRECT_NONCASH = {
    "DepreciationAmortization":"02", "CashProvisionsAdjustment":"03", "CashUnrealizedExchangeAdjustment":"04",
    "CashInvestmentResultAdjustment":"05", "CashInterestExpenseAdjustment":"06",
}
INDIRECT_CASH_MOVEMENTS = {
    "CashReceivablesMovement":"09", "CashInventoryMovement":"10", "CashPayablesMovement":"11",
    "CashOtherWorkingCapitalMovement":"12", "CashTradingSecuritiesMovement":"13", "OperatingInterestPaid":"14",
    "OperatingTaxesPaid":"15", "OtherOperatingReceipts":"16", "OtherOperatingPayments":"17",
}
INDIRECT_ROWS = {INDIRECT_START:("01","movement"), INDIRECT_SUBTOTAL:("08","total")} | {
    name:(code,"movement") for name,code in (INDIRECT_NONCASH|INDIRECT_CASH_MOVEMENTS).items()}
# label -> printed code, semantic role. None permits a row without a code.
ROWS = {
    "B01": {"CurrentAssets": ("100", "detail"), "FixedAssets": ("200", "detail"),
            "Assets": ("280", "total"), "Debt": ("300", "detail"), "Equity": ("400", "detail"),
            "Capital": ("440", "total"), "Cash": ("110", "closing"), "PeriodProfit": ("420b", "movement"),
            "CurrentLiabilities": ("310", "detail")},
    "B02": {"Sales": ("01", "detail"), "Returns": ("02", "detail"), "Revenue": ("10", "total"),
            "Cost": ("11", "detail"), "Gross": ("20", "total"), "NetProfit": ("60", "total"),
            "InterestMemo": ("24", "memo"), "InterestDetail": ("24", "memo"), "OtherMemo": (None, "memo"),
            "FinancialIncome": ("22","detail"), "FinancialCost": ("23","detail"), "Selling": ("25","detail"),
            "Administration": ("26","detail"), "OperatingProfit": ("30","total"), "OtherIncome": ("31","detail"),
            "OtherCost": ("32","detail"), "OtherProfit": ("40","total"), "Pretax": ("50","total"),
            "CurrentTax": ("51","detail"), "DeferredTax": ("52","detail")},
    "B03": {"Operating": ("20", "movement"), "Investing": ("30", "movement"),
            "Financing": ("40", "movement"), "NetCash": ("50", "total"), "OpeningCash": ("60", "opening"),
            "Exchange": ("61", "movement"), "ClosingCash": ("70", "closing")},
    "TM14": {"NoteProfit": (None, "movement")},
}
# Supplemental template rows are validated when observed. Legacy complete
# statements do not need to contain them to remain complete.
SUPPLEMENTAL_ROWS = frozenset({("B01","CurrentLiabilities")})
INDIRECT_TEMPLATE_ROWS = ROWS | {"B03":ROWS["B03"] | INDIRECT_ROWS}

# An equation has a scope, target and ordered signed terms. No user expressions.
EQUATIONS = (
    ("B003.assets", "B01", "Assets", ((1,"CurrentAssets"), (1,"FixedAssets"))),
    ("B003.capital", "B01", "Capital", ((1,"Debt"), (1,"Equity"))),
    ("B003.balance", "B01", "Assets", ((1,"Capital"),)),
    ("B004.revenue", "B02", "Revenue", ((1,"Sales"), (-1,"Returns"))),
    ("B004.gross", "B02", "Gross", ((1,"Revenue"), (-1,"Cost"))),
    ("B005.operating","B02","OperatingProfit",((1,"Gross"),(1,"FinancialIncome"),(-1,"FinancialCost"),(-1,"Selling"),(-1,"Administration"))),
    ("B006.other","B02","OtherProfit",((1,"OtherIncome"),(-1,"OtherCost"))),
    ("B006.pretax","B02","Pretax",((1,"OperatingProfit"),(1,"OtherProfit"))),
    ("B006.net","B02","NetProfit",((1,"Pretax"),(-1,"CurrentTax"),(-1,"DeferredTax"))),
    ("B008.net", "B03", "NetCash", ((1,"Operating"), (1,"Investing"), (1,"Financing"))),
    ("B008.close", "B03", "ClosingCash", ((1,"NetCash"), (1,"OpeningCash"), (1,"Exchange"))),
)
COLUMNS = ("Current", "Comparative")
META = ("Statement", "Entity", "Scope", "Currency", "Unit", "Precision", "Basis", *COLUMNS)
MOVEMENT_HEADERS = tuple("Movement"+col for col in COLUMNS)


def validate_rules(rules):
    edges = {}
    seen = set()
    if not isinstance(rules,(list,tuple)) or not 1<=len(rules)<=64:
        raise ContractError("RULE_LIMIT")
    for rule in rules:
        if not isinstance(rule,(list,tuple)) or len(rule)!=4:
            raise ContractError("INVALID_RULE")
        name,scope,target,terms=rule
        if (not all(type(v) is str for v in (name,scope,target)) or not re.fullmatch("[A-Za-z][A-Za-z0-9_.]{0,63}",name)
                or name in seen or scope not in ROWS or target not in ROWS[scope] or not isinstance(terms,(tuple,list))
                or not 1<=len(terms)<=16 or any(not isinstance(t,(tuple,list)) or len(t)!=2 or type(t[0]) is not int
                or t[0] not in (-1,1) or type(t[1]) is not str or t[1] not in ROWS[scope] for t in terms)
                or len({ref for _,ref in terms})!=len(terms)):
            raise ContractError("INVALID_RULE")
        seen.add(name)
        edges.setdefault((scope,target),set()).update((scope,r) for _,r in terms)
    complete=set()
    def visit(node, path):
        if node in path:
            raise ContractError("RULE_CYCLE")
        if node in complete:
            return
        for child in edges.get(node, ()):
            visit(child, path | {node})
        complete.add(node)
    for node in edges:
        visit(node, set())


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",",":")).encode()).hexdigest()


def explicit_flow_period(raw):
    """Decode an explicitly printed fiscal label and calendar interval."""
    matched=re.fullmatch(r"FY(\d{4})(Q[1-4]|YTD)?:([\d-]{10})/([\d-]{10})",raw)
    if matched is None:
        raise ValueError("Fiscal label and dated interval required")
    year,label,start,end=matched.groups()
    first,last=date.fromisoformat(start),date.fromisoformat(end)
    months=(last.year-first.year)*12+last.month-first.month+1
    lengths=(3,) if label and label.startswith("Q") else (3,6,9,12) if label=="YTD" else (12,)
    month_ends=last==date.max or (last+timedelta(days=1)).day==1
    if first.day!=1 or not month_ends or months not in lengths:
        raise ValueError("Fiscal interval and printed period kind disagree")
    quarter=int(label[1]) if label and label.startswith("Q") else None
    kind="quarter" if quarter is not None else "ytd" if label=="YTD" else "annual"
    return FlowPeriod(start=first,end=last,fiscal_year=int(year),period_type=kind,quarter=quarter,months=months)


def period(statement, raw):
    if LAYOUT["period_kind"][statement]=="stock":
        end = date.fromisoformat(raw)
        return StockPeriod(as_of=end, fiscal_year=end.year)
    if raw.startswith("FY"):
        return explicit_flow_period(raw)
    if statement=="B03" and raw.startswith("YTD:"):
        first,last=map(date.fromisoformat,raw.removeprefix("YTD:").split("/"))
        if (first,last)!=(date(last.year,1,1),date(last.year,9,30)):
            raise ValueError("Unsupported synthetic YTD interval")
        return FlowPeriod(start=first,end=last,fiscal_year=last.year,period_type="ytd",months=9)
    first, last = map(date.fromisoformat, raw.split("/"))
    return FlowPeriod(start=first, end=last, fiscal_year=last.year, period_type="other")


def map_pages(result, profile, *, hybrid_slots=None, hybrid_native=False, native_targets=None,
              checkpoint_b01=False,narrative_pages=(),indirect_cash_flow=False):
    """Resolve only printed synthetic layouts. Every page repeats its context."""
    observations, candidates, issues = [], [], []
    mapping=INDIRECT_TEMPLATE_ROWS if indirect_cash_flow else ROWS
    if sum(len(p.words) for p in result.pages)>4096:
        raise ContractError("SYNTHETIC_TEMPLATE_WORD_LIMIT")
    for page in result.pages:
        if page.geometry.page.page_id in narrative_pages or note_evidence(page):
            continue
        words_by_glyph = {g:w for w in page.words for g in w.glyph_ids}
        glyphs = {g.glyph_id:g for g in page.glyphs}
        rows = []
        for line in page.lines:
            words = {words_by_glyph[g].span_id:words_by_glyph[g] for g in line.glyph_ids if g in words_by_glyph}
            rows.append(sorted(words.values(),key=lambda w:w.region.bbox.x0))
        metadata, headers, body = {}, [], []
        malformed_header=False
        for words in rows:
            if not words:
                continue
            key = words[0].raw_text
            if key in (*META,*MOVEMENT_HEADERS):
                if len(words)!=2:
                    malformed_header=True
                metadata.setdefault(key,[]).extend(words[1:] if len(words)==2 else words)
            elif key=="Code":
                headers.append(words)
            else:
                body.append(words)
        statement = metadata.get("Statement",[])
        scope = statement[0].raw_text if len(statement)==1 else "UNKNOWN"
        def problem(code):
            issues.append({"reason":code,"scope":scope,"page":page.geometry.page.page_id.root,
                           "binding_state":"CONFLICTING" if any(len(v)>1 for v in metadata.values()) else
                           "AMBIGUOUS" if code in ("AMBIGUOUS_ROW","UNSUPPORTED_LAYOUT_OR_CONTEXT") else "UNKNOWN",
                           "header_refs":[w.model_dump(mode="json") for group in metadata.values() for w in group]})
        if malformed_header or scope not in ROWS or any(len(metadata.get(k,()))!=1 for k in META) or any(len(v)!=1 for v in metadata.values()):
            problem("MISSING_OR_CONFLICTING_HEADER")
            continue
        fields = {k:v[0] for k,v in metadata.items()}
        m = {k:v.raw_text for k,v in fields.items()}
        hybrid = (hybrid_slots is not None and page.route.route=="HYBRID"
                  and scope==("B01" if checkpoint_b01 else "B02")
                  and m["Scope"]=="separate" and m["Unit"]=="1")
        # Repeated captions are admissible only when they prove the same column assignment.
        header_valid=bool(headers) and all(
            [w.raw_text for w in header]==["Code","Label",*COLUMNS]
            and [w.region.bbox.x0 for w in header]==[w.region.bbox.x0 for w in headers[0]]
            for header in headers)
        if ((page.route.route!="NATIVE" and not hybrid) or not header_valid
                or m["Scope"] not in LAYOUT["scope"] or m["Currency"]!=LAYOUT["currency"]
                or m["Precision"]!=LAYOUT["precision"] or m["Basis"]!=LAYOUT["basis"] or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,63}",m["Entity"])
                or not re.fullmatch("1(?:0{1,12})?",m["Unit"])):
            problem("UNSUPPORTED_LAYOUT_OR_CONTEXT")
            continue
        try:
            multiplier = parse_decimal(m["Unit"],profile)
            periods = {col:period(scope,m[col]) for col in COLUMNS}
            ends = [getattr(t,"as_of",None) or t.end for t in periods.values()]
            if ends[0]<=ends[1]:
                raise ValueError("columns")
        except ValueError:
            problem("PERIOD_OR_UNIT_INVALID")
            continue
        anchors = headers[0]
        for row in body:
            cells = {}
            for w in row:
                col = min(anchors,key=lambda h:abs(h.region.bbox.x0-w.region.bbox.x0))
                # Synthetic template aligns left edges within one glyph height.
                if abs(col.region.bbox.x0-w.region.bbox.x0)>col.region.bbox.height or col.raw_text in cells:
                    problem("AMBIGUOUS_ROW")
                    cells.clear()
                    break
                cells[col.raw_text]=w
            label = cells.get("Label")
            if label is None or label.raw_text not in mapping[scope]:
                problem("UNKNOWN_ROW")
                continue
            concept = label.raw_text
            code,role = mapping[scope][concept]
            if (cells["Code"].raw_text if "Code" in cells else None)!=code:
                problem("CONFLICTING_PRINTED_CODE")
                continue
            ocr_slot=hybrid and concept==("Debt" if checkpoint_b01 else "Gross") and set(cells)=={"Code","Label"}
            if hybrid and not ocr_slot and (not hybrid_native
                    or not checkpoint_b01 and concept not in {"Sales","Returns","Revenue","Cost"}):
                continue
            for col in COLUMNS:
                word = cells.get(col)
                if word is None and not ocr_slot:
                    issues.append({"reason":"MISSING_CELL","scope":scope,"concept":concept,"column":col})
                    continue
                def ref(w):
                    return EvidenceRef(evidence_id=w.span_id, region=w.region, kind="native_observation")
                required = list(fields.values())+[w for header in headers for w in header]+list(cells.values())
                if len(candidates)>=512:
                    raise ContractError("SYNTHETIC_TEMPLATE_CELL_LIMIT")
                clean = not page.raster.clipped and all(not w.hidden and not w.administrative and page.raster.source_coverage.contains(w.region.bbox)
                            and "".join(glyphs[g].raw_text for g in w.glyph_ids if g in glyphs)==w.raw_text
                            and all(g in glyphs and glyphs[g].bbox and w.region.bbox.contains(glyphs[g].bbox)
                                    and glyphs[g].font_name and not glyphs[g].hidden
                                    and not glyphs[g].administrative for g in w.glyph_ids) for w in required)
                if clean and hybrid:
                    clean = all(not (w.region.bbox.x0 < image.bbox.x1 and image.bbox.x0 < w.region.bbox.x1
                                     and w.region.bbox.y0 < image.bbox.y1 and image.bbox.y0 < w.region.bbox.y1)
                                for w in required for image in page.images)
                cell_period=periods[col]
                period_word=fields[col]
                if concept=="PeriodProfit":
                    period_word=fields.get("Movement"+col)
                    try:
                        if period_word is None:
                            raise ValueError
                        movement=period("TM14",period_word.raw_text)
                        if movement.end!=cell_period.as_of:
                            raise ValueError
                    except ValueError:
                        if native_targets is None:
                            observations.append(word.model_dump(mode="json"))
                        issues.append(dict(scope=scope,concept=concept,column=col,reason="MISSING_CELL",
                                           binding_state="UNKNOWN",observation=word.span_id))
                        continue
                    cell_period=movement
                if native_targets is not None and (m["Entity"],m["Scope"],concept,cell_period) not in native_targets:
                    continue
                if word is not None:
                    observations.append(word.model_dump(mode="json"))
                field_words = {"concept":label,"period":period_word,"scope":fields["Scope"],"measure":label,
                               "currency":fields["Currency"],"unit_multiplier":fields["Unit"],"precision":fields["Precision"],
                               "basis":fields["Basis"],"row_role":label,"column_role":anchors[2+COLUMNS.index(col)]}
                if ocr_slot:
                    field_words.update(header_path=fields["Statement"])
                ev = tuple(BindingEvidence(field=k,level="row" if v==label else "header", evidence=ref(v),
                                           asserted_value=v.raw_text,disposition="supports") for k,v in field_words.items())
                if ocr_slot:
                    ev += (BindingEvidence(field="concept",level="row",evidence=ref(cells["Code"]),
                                            asserted_value=code,disposition="supports"),)
                binding = ContextBinding(source=result.source,document_id=result.source.document_id,statement_id=scope,
                    table_id="table-"+scope,subtable_id="amounts",header_path=("amounts",col),row_id=label.span_id,column_id=col,
                    row_role=role,column_role="value",concept=concept,period=cell_period,scope=m["Scope"],measure="amount",
                    currency=m["Currency"],unit_multiplier=multiplier,precision=SourcePrecision(kind="exact",display_increment="0",
                    evidence_refs=(fields["Precision"].span_id,)),basis=m["Basis"],state="RESOLVED",ambiguities=(),evidence=ev)
                if ocr_slot:
                    if clean:
                        anchor = anchors[2+COLUMNS.index(col)]
                        other = anchors[2+COLUMNS.index(COLUMNS[1-COLUMNS.index(col)])]
                        y = (label.region.bbox.y0+label.region.bbox.y1)/2
                        for image in page.images:
                            box=image.bbox
                            if (abs(box.x0-anchor.region.bbox.x0)<=anchor.region.bbox.height
                                    and box.y0<y<box.y1 and not box.x0<=other.region.bbox.x0<=box.x1
                                    and page.raster.source_coverage.contains(box)
                                    and sum(any(box.y0<w.region.bbox.y0<box.y1 for w in line) for line in body)==1):
                                key=(page.geometry.page,box)
                                hybrid_slots.setdefault(key,[]).append((binding,image.occurrence_id))
                    continue
                token=normalize(word.raw_text,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
                value=None
                if token.status=="NUMERIC":
                    try:
                        value=parse_integer(str(int(token.number.value.value)*int(m["Unit"])),profile).value
                    except ContractError:
                        pass
                support=None
                if token.number:
                    candidate=OcrCandidate(candidate_id=word.span_id,region=word.region,binding=binding,
                        numeric_profile=profile.profile_id,number=token.number,reading_ids=())
                    support=EvidenceSupportSet(candidate=candidate,path="native",supports=(),native_evidence=(ref(word),),human_evidence=None)
                candidates.append(dict(id=word.span_id,statement=scope,concept=concept,column=col,code=code,
                    entity=m["Entity"],entity_ref=ref(fields["Entity"]).model_dump(mode="json"),context=binding.model_dump(mode="json"),
                    token=token.model_dump(mode="json"),support=support.model_dump(mode="json") if support else None,
                    scaled=value,clean=bool(clean)))
    return observations,candidates,issues


def visible_line(page,line,glyphs):
    return (not line.hidden and not line.administrative and bool(line.glyph_ids)
            and page.raster.source_coverage.contains(line.region.bbox)
            and all(g in glyphs and glyphs[g].bbox is not None and glyphs[g].font_name
                    and not glyphs[g].hidden and not glyphs[g].administrative
                    and line.region.bbox.contains(glyphs[g].bbox) for g in line.glyph_ids))


def note_evidence(page):
    """One declared B09 text layout, with no numeric assertion or derived value."""
    if page.route.route!="NATIVE" or page.raster.clipped:
        return []
    lines=[line for line in page.lines if line.raw_text.strip()]
    if len(lines)!=2:
        return []
    heading,body=lines
    title=heading.raw_text.strip()
    contextual=(page.geometry.page.source.tenant_id.root=="synthetic" and title.startswith("Note B09 | ")
                and len(title)<=160)
    if title!="Note B09" and not contextual:
        return []
    glyphs={g.glyph_id:g for g in page.glyphs}
    text=body.raw_text
    if body.region.page.source.tenant_id.root=="synthetic":
        text=re.sub(r"(?<= in )FY(?:19|20)[0-9]{2}(?= because of )","",text,count=1)
    if not text.startswith("Narrative ") or any(c.isnumeric() for c in text):
        return []
    if not all(visible_line(page,line,glyphs) for line in (heading,body)):
        return []
    context=dict(heading=title,section=heading.region.model_dump(mode="json")) if contextual else {}
    return [dict(id=body.span_id,text=body.raw_text,statement="B09",kind="NARRATIVE_OBSERVATION",
                 region=body.region.model_dump(mode="json"),**context)]


REVIEW_HEADING=re.compile(r"(?:REVIEW|PHAN TICH) ([A-Z0-9_-]{1,32}) \| ([^|]{1,64}) \| "
    r"(CONSOLIDATED|SEPARATE|HOP NHAT|RIENG LE) \| (FY\d{4})(?: (Q[1-4]|YTD))? \| "
    r"([\d-]{10}/[\d-]{10}) \| (ACTUAL|THUC TE|OUTLOOK|DU BAO|RESTATED|TRINH BAY LAI)")
CONTINUED=re.compile(r"(?:CONTINUED|TIEP THEO) ([A-Z0-9_-]{1,32})")


def review_heading(text):
    match=REVIEW_HEADING.fullmatch(folded(text))
    if match is None:
        return None
    key,entity,scope,year,kind,interval,mode=match.groups()
    try:
        report_period=explicit_flow_period(f"{year}{kind or ''}:{interval}")
    except (ValueError,OverflowError):
        return None
    return key,entity,"consolidated" if scope in ("CONSOLIDATED","HOP NHAT") else "separate",report_period,mode


def review_notes(pages):
    """Collect context-only review sections with an explicit adjacent-page continuation marker."""
    previous=None
    handled=set()
    notes=[]
    for page in pages:
        active=previous
        previous=None
        ref=page.geometry.page
        text_metadata_only=(page.route.route=="AMBIGUOUS" and page.route.reasons==("INSUFFICIENT_BODY_STRUCTURE",)
                            and not (page.images or page.annotation_boxes or page.risks))
        if (ref.source.tenant_id.root!="synthetic" or page.raster.clipped
                or page.route.route!="NATIVE" and not text_metadata_only):
            continue
        lines=tuple(line for line in page.lines if line.raw_text.strip())
        if not lines or len(lines)>64:
            continue
        first=lines[0]
        marker=CONTINUED.fullmatch(folded(first.raw_text))
        if text_metadata_only and (len(lines)!=1 or marker):
            continue
        if not marker and review_heading(first.raw_text) is None:
            continue
        glyphs={g.glyph_id:g for g in page.glyphs}
        # A financial table must still pass the ordinary mapping/validation path.
        if any(re.match(r"^(?:CODE |STATEMENT )|^[0-9]",folded(line.raw_text)) for line in lines):
            continue
        if not all(visible_line(page,line,glyphs) and len(line.raw_text)<=512 for line in lines):
            continue
        handled.add(ref.page_id)
        heading=continuation=None
        if marker:
            if (active is None or active.region.page.source!=ref.source
                    or active.region.page.physical_number+1!=ref.physical_number
                    or marker[1]!=review_heading(active.raw_text)[0]):
                continue
            heading,continuation=active,first
            lines=lines[1:]
        for line in lines:
            if review_heading(line.raw_text) is not None:
                heading,continuation=line,None
            elif re.match(r"^(?:REVIEW|PHAN TICH|CONTINUED|TIEP THEO)\b",folded(line.raw_text)):
                heading=continuation=None
            elif heading is not None:
                notes.append(dict(id=line.span_id,text=line.raw_text,statement="B09",kind="NARRATIVE_OBSERVATION",
                    region=line.region.model_dump(mode="json"),heading=heading.raw_text,
                    section=heading.region.model_dump(mode="json"),
                    **(dict(continuation=continuation.region.model_dump(mode="json"),
                            continuation_text=continuation.raw_text) if continuation else {})))
        if heading is not None and heading.region.page==ref:
            previous=heading
    return handled,notes
