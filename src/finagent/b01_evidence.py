"""Vietnamese consolidated B 01–DN/HN layout for observation and mapping."""
import re
from datetime import date,datetime,timedelta

from .contracts.base import ContractError

from .table_structure import CELL_LITERAL, GROUPED_AMOUNT, UNIT, folded, line_region


B01_TEMPLATE = "vas-b01-dn-hn-1"
B003_ROWS = {
    "CurrentAssets":("100",("TAI SAN NGAN HAN",)),
    "NoncurrentAssets":("200",("TAI SAN DAI HAN",)),
    "Assets":("270",("TONG CONG TAI SAN","TONG TAI SAN")),
    "Debt":("300",("NO PHAI TRA",)),  # Total liabilities, as used by the approved Debt Ratio definition.
    "Equity":("400",("VON CHU SO HUU",)),
    "Capital":("440",("TONG CONG NGUON VON","TONG NGUON VON")),
}
B003_DEPENDENCIES = {
    "B003.assets": ("Assets","CurrentAssets","NoncurrentAssets"),
    "B003.capital": ("Capital","Debt","Equity"),
    "B003.balance": ("Assets","Capital"),
}
FLOW_ROWS = {
    "B02": {"01":("Sales",("DOANH THU BAN HANG VA CUNG CAP DICH VU",)),
            "02":("Returns",("CAC KHOAN GIAM TRU DOANH THU",)),
            "10":("Revenue",("DOANH THU THUAN VE BAN HANG VA CUNG CAP DICH VU",)),
            "11":("Cost",("GIA VON HANG BAN","GIA VON HANG BAN VA DICH VU CUNG CAP")),
            "20":("Gross",("LOI NHUAN GOP VE BAN HANG VA CUNG CAP DICH VU",)),
            "60":("NetProfit",("LOI NHUAN SAU THUE THU NHAP DOANH NGHIEP",))},
    "B03": {"20":("Operating",("LUU CHUYEN TIEN THUAN TU HOAT DONG KINH DOANH",)),
            "30":("Investing",("LUU CHUYEN TIEN THUAN TU HOAT DONG DAU TU",)),
            "40":("Financing",("LUU CHUYEN TIEN THUAN TU HOAT DONG TAI CHINH",)),
            "50":("NetCash",("LUU CHUYEN TIEN THUAN TRONG KY",)),
            "60":("OpeningCash",("TIEN VA TUONG DUONG TIEN DAU KY","TIEN VA TUONG DUONG TIEN DAU NAM")),
            "61":("Exchange",("ANH HUONG CUA THAY DOI TY GIA HOI DOAI QUY DOI NGOAI TE",)),
            "70":("ClosingCash",("TIEN VA TUONG DUONG TIEN CUOI KY","TIEN VA TUONG DUONG TIEN CUOI NAM"))},
}
PRINTED_DATE = re.compile(r"\b(?:\d{1,2}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{4}|\d{1,2} THANG \d{1,2} NAM \d{4})\b")
FORM_CODE = re.compile(r"\bB\s*01\s*[-–—]?\s*DN\s*/\s*HN\b")
BALANCE_TITLE = "BANG CAN DOI KE TOAN HOP NHAT"


def labelled_periods(lines, region, first_value_row):
    """Bind explicitly labelled year-end/current and opening/prior columns."""
    header=lines[:first_value_row]
    labels=[folded(" ".join(word[0] for word in line)) for line in header]
    text=" ".join(labels)
    form=re.search(r"\bB\s*(0[123])\s*[-–—]?\s*DN\s*/\s*HN\b",text)
    if form is None or "HOP NHAT" not in text:
        return None
    stock=form[1]=="01"
    expected="BANG CAN DOI KE TOAN" if stock else (
        "BAO CAO KET QUA HOAT DONG KINH DOANH" if form[1]=="02" else "BAO CAO LUU CHUYEN TIEN TE")
    caption=re.search(r"\b(?:VAO NGAY|TAI NGAY|KET THUC NGAY) (\d{1,2}) THANG (\d{1,2}) NAM (20\d{2})\b",text)
    left,right=("SO CUOI NAM","SO DAU NAM") if stock else ("NAM NAY","NAM TRUOC")
    labels_seen=re.search(r"\b"+left+r"\b.*\b"+right+r"\b",text)
    if expected not in text or caption is None or labels_seen is None:
        return None
    try:
        endpoint=date(int(caption[3]),int(caption[2]),int(caption[1])).isoformat()
    except ValueError:
        return None
    def phrase_words(needle):
        matches=[]
        for line in header:
            offsets=[]
            tokens=[]
            cursor=0
            for word in line:
                token=folded(word[0])
                offsets.append((cursor,cursor+len(token)))
                tokens.append(token)
                cursor+=len(token)+1
            for match in re.finditer(r"(?<!\w)"+re.escape(needle)+r"(?!\w)"," ".join(tokens)):
                matches.append([word for word,(lo,hi) in zip(line,offsets,strict=True)
                                if lo<match.end() and hi>match.start()])
        return matches[0] if len(matches)==1 else ()
    endpoint_words,left_words,right_words=map(phrase_words,(caption[0],left,right))
    if (not endpoint_words or not left_words or not right_words
            or max(word[3] for word in left_words)>=min(word[2] for word in right_words)):
        return None
    evidence={key:line_region(region,[word[1] for word in words],f"period-{key}").model_dump(mode="json")
              for key,words in (("endpoint",endpoint_words),("left",left_words),("right",right_words))}
    return dict(statement="B"+form[1],scope="consolidated",current_endpoint=endpoint,
                columns=("closing","opening") if stock else ("current","prior"),prior_endpoint=None,
                continuation="TIEP THEO" in text,evidence=evidence)


def dated_stock_columns(lines, region, first_value_row):
    """Read separately printed stock dates on a consolidated financial-position statement."""
    header=lines[:first_value_row]
    text=" ".join(folded(" ".join(w[0] for w in line)) for line in header)
    if "BAO CAO TINH HINH TAI CHINH HOP NHAT" not in text:
        return None
    caption_pattern=re.compile(r"\bTAI NGAY (\d{1,2}) THANG (\d{1,2}) NAM (20\d{2})(?: \(TIEP THEO\))?$")
    captions=[(i,match) for i,line in enumerate(header)
              if (match:=caption_pattern.search(folded(" ".join(w[0] for w in line))))]
    if len(captions)!=1:
        return None
    caption_index,match=captions[0]
    labels=header[caption_index+1:]
    dates=[w for line in labels for w in line if re.fullmatch(r"\d{1,2}/\d{1,2}/20\d{2}",w[0])]
    units=[w for line in labels for w in line if folded(w[0])=="VND"]
    if len(dates)!=2 or len(units)!=2:
        return None
    dates.sort(key=lambda w:w[2])
    units.sort(key=lambda w:w[2])
    if dates[0][3]>=dates[1][2] or any(not day[2]<=unit[2]<unit[3]<=day[3] for day,unit in zip(dates,units,strict=True)):
        return None
    try:
        parsed=[datetime.strptime(word[0],"%d/%m/%Y").date() for word in dates]
        day,month,year=map(int,match.groups())
        if parsed[0]!=date(year,month,day) or parsed[1]>=parsed[0]:
            return None
    except (ValueError,TypeError):
        return None
    adjustments=[]
    for line in labels:
        choice={"SO DIEU CHINH LAI":"restatement","DA PHAN LOAI LAI":"reclassification"}.get(
            folded(" ".join(w[0] for w in line)).strip("() "))
        if (choice and dates[0][3]<min(w[2] for w in line)<=dates[1][3]
                and max(w[3] for w in line)>=dates[1][2]):
            adjustments.append((choice,line))
    evidence={side:w[1].model_dump(mode="json") for side,w in zip(("left","right"),dates,strict=True)}
    evidence["endpoint"]=line_region(region,[w[1] for w in header[caption_index]],"stock-caption").model_dump(mode="json")
    evidence["units"]=[w[1].model_dump(mode="json") for w in units]
    if len(adjustments)==1:
        adjustment,line=adjustments[0]
        evidence[adjustment]=line_region(region,[w[1] for w in line],"stock-"+adjustment).model_dump(mode="json")
    return dict(statement="B01",scope="consolidated",current_endpoint=parsed[0].isoformat(),prior_endpoint=parsed[1].isoformat(),
                columns=("closing","comparative"),explicit_dates=True,
                prior_restated=True if "restatement" in evidence else None,
                prior_reclassified=True if "reclassification" in evidence else None,
                currency="VND",continuation="TIEP THEO" in text,evidence=evidence)


def annual_flow_columns(lines, region, first_value_row):
    """Keep a printed comparative year distinct from an explicitly dated endpoint."""
    header=lines[:first_value_row]
    labels=[folded(" ".join(w[0] for w in line)) for line in header]
    text=" ".join(labels)
    form=re.search(r"\bB\s*(0[23])\s*[-–—]?\s*DN\s*/\s*HN\b",text)
    titles={"02":"BAO CAO KET QUA HOAT DONG KINH DOANH HOP NHAT",
            "03":"BAO CAO LUU CHUYEN TIEN TE HOP NHAT"}
    caption=re.compile(r"\bCHO NAM(?: TAI CHINH)? KET THUC NGAY (\d{1,2}) THANG (\d{1,2}) NAM (20\d{2})\b")
    captions=[]
    for i,(line,label) in enumerate(zip(header,labels,strict=True)):
        match=caption.search(label)
        if match:
            captions.append((tuple(line),match,(i,)))
        elif i+1<len(header):
            match=caption.search(label+" "+labels[i+1])
            if match and match.start()<len(label)<match.end():
                captions.append(((*line,*header[i+1]),match,(i,i+1)))
    if form is None or titles[form[1]] not in text or len(captions)!=1:
        return None
    caption_words,match,caption_lines=captions[0]
    day,month,year=map(int,match.groups())
    try:
        endpoint=date(year,month,day).isoformat()
    except ValueError:
        return None
    years=[[w for w in line if re.fullmatch(r"20\d{2}",w[0])] for i,line in enumerate(header) if i not in caption_lines]
    pairs=[sorted(pair,key=lambda w:w[2]) for pair in years if len(pair)==2]
    units=[w for line in header for w in line if folded(w[0])=="VND"]
    units.sort(key=lambda w:w[2])
    if (len(pairs)!=1 or len(units)!=2 or int(pairs[0][0][0])!=year or int(pairs[0][1][0])>=year
            or pairs[0][0][3]>=pairs[0][1][2]
            or any(label[2]>unit[3] or unit[2]>label[3] for label,unit in zip(pairs[0],units,strict=True))):
        return None
    left,right=pairs[0]
    evidence={side:word[1].model_dump(mode="json") for side,word in zip(("left","right"),(left,right),strict=True)}
    evidence.update(endpoint=line_region(region,[w[1] for w in caption_words],"annual-flow-caption").model_dump(mode="json"),
                    units=[w[1].model_dump(mode="json") for w in units])
    return dict(statement="B"+form[1],scope="consolidated",current_endpoint=endpoint,prior_endpoint=None,
                current_year=year,prior_year=int(right[0]),columns=("current","prior"),explicit_years=True,
                currency="VND",continuation="TIEP THEO" in text,evidence=evidence)


def interim_cash_flow_columns(lines,region,first_value_row):
    """Resolve only the two cumulative B03 leaves supported by a dated caption and printed year labels."""
    from .contracts.context import FlowPeriod

    header=lines[:first_value_row]
    labels=[folded(" ".join(w[0] for w in line)) for line in header]
    titles=[(i,line) for i,line in enumerate(labels) if "BAO CAO LUU CHUYEN TIEN TE HOP NHAT" in line]
    if len(titles)!=1:
        return dict(status="B03_TITLE_SCOPE_UNRESOLVED")
    title_index,title=titles[0]
    captions=[]
    for index,label in enumerate(labels[title_index+1:],title_index+1):
        match=re.search(r"\bCHO GIAI DOAN TU (\d{1,2}/\d{1,2}/20\d{2}) DEN (\d{1,2}/\d{1,2}/20\d{2})\b",label)
        if match:
            captions.append((index,match.groups()))
    if len(captions)!=1:
        return dict(status="B03_INTERVAL_CAPTION_UNRESOLVED")
    caption,(start_text,end_text)=captions[0]
    try:
        start,end=(datetime.strptime(raw,"%d/%m/%Y").date() for raw in (start_text,end_text))
    except ValueError:
        return dict(status="B03_INTERVAL_CAPTION_UNRESOLVED")
    if (start!=date(end.year,1,1) or end.month>=12 or end+timedelta(days=1)!=date(end.year,end.month+1,1)):
        return dict(status="B03_INTERIM_CALENDAR_UNRESOLVED")
    words=[w for group in header[caption+1:] for w in group]
    evidence=dict(caption=line_region(region,[w[1] for w in header[caption]],"cash-flow-interval").model_dump(mode="json"),
                  title=line_region(region,[w[1] for w in header[title_index]],"cash-flow-title").model_dump(mode="json"))
    context=dict(caption_range=[start.isoformat(),end.isoformat()],scope="consolidated",statement="B03",
                 continuation="TIEP THEO" in title,evidence=evidence)
    if any(re.search(r"\b(?:NGHIN|NGAN|TRIEU|TY)\s+(?:DONG|VND)\b",label) for label in labels):
        return context|dict(status="B03_SCALED_UNIT_UNRESOLVED")
    units=sorted((w for w in words if folded(w[0])=="VND"),key=lambda w:w[2])
    if len(units)!=2:
        return context|dict(status="B03_COLUMN_UNITS_UNRESOLVED")
    centers=[(w[2]+w[3])/2 for w in units]
    spacing=centers[1]-centers[0]
    if spacing<=max(w[3]-w[2] for w in units)*2:
        return context|dict(status="B03_LEAF_OWNERSHIP_UNRESOLVED")
    leaves=[]
    for index,center in enumerate(centers):
        side=[w for w in words if abs((w[2]+w[3])/2-center)<=spacing*.47]
        years=[w for w in side if re.fullmatch(r"20\d{2}",w[0])]
        hits=[]
        for line in header[caption+1:]:
            block=[w for w in line if w in side]
            label=folded(" ".join(w[0] for w in block))
            duration=re.search(r"\b(\d{1,2}) THANG NAM (20\d{2})\b",label)
            if duration:
                hits.append((tuple(map(int,duration.groups())),block))
        expected=end.year-index
        if (len(years)>1 or any(int(word[0])!=expected for word in years) or len(hits)>1
                or any(parsed!=(end.month,expected) for parsed,_ in hits)
                or index==1 and not hits):
            return context|dict(status="B03_LEAF_PERIOD_UNRESOLVED",column=index)
        period=FlowPeriod(start=date(expected,1,1),end=date(expected,end.month+1,1)-timedelta(days=1),
                          period_type="ytd",fiscal_year=expected,months=end.month)
        ownership=hits[0][1] if hits else years
        leaf=line_region(region,[w[1] for w in ownership],f"cash-flow-leaf-{index}") if ownership else None
        if leaf and leaf.bbox==units[index][1].bbox:
            return context|dict(status="B03_LEAF_UNIT_REGION_COLLISION",column=index)
        leaves.append(dict(period=period.model_dump(mode="json"),column_role="comparative" if index else "current",
            x=center,leaf=leaf.model_dump(mode="json") if leaf else None,
            unit=units[index][1].model_dump(mode="json"),currency="VND",unit_multiplier="1",
            reporting_variant=None,year_printed_on_leaf=bool(years),
            calendar_support="PRINTED_DURATION" if hits else "DATED_CAPTION_WITH_COLUMN_UNIT_ANCHOR"))
    return context|dict(status="INTERIM_COLUMN_CANDIDATES",columns=leaves)


INTERIM_BRIDGE_ROWS={
    "01":("ProfitBeforeTax",("LOI NHUAN LO TRUOC THUE","LOI NHUAN TRUOC THUE")),
    "02":("DepreciationAndAllocation",("KHAU HAO VA PHAN BO",)),
    "09":("OperatingReceivablesMovement",("BIEN DONG CAC KHOAN PHAI THU","TANG GIAM CAC KHOAN PHAI THU")),
    "10":("InventoryAndBiologicalAssetsMovement",("BIEN DONG HANG TON KHO VA TAI SAN SINH HOC",)),
    "11":("PayablesAndOtherLiabilitiesMovement",("BIEN DONG CAC KHOAN PHAI TRA VA NO PHAI TRA KHAC",)),
    **FLOW_ROWS["B03"],
    "20":("Operating",("LUU CHUYEN TIEN THUAN TU HOAT DONG KINH DOANH",
                      "LUU CHUYEN TIEN THUAN TU CAC HOAT DONG KINH DOANH")),
}
INTERIM_SINGLE_ROWS={
    "10":("InventoryMovement",("BIEN DONG HANG TON KHO","TANG GIAM HANG TON KHO")),
    "11":("OperatingPayablesMovement",("TANG GIAM CAC KHOAN PHAI TRA","BIEN DONG CAC KHOAN PHAI TRA")),
}


def interim_cash_flow_rows(lines,region,columns,transform):
    """Map code, wording and amount ownership from composed geometry, retaining OCR spellings."""
    words=[w for line in lines for w in line]
    def vertical(w):
        box=w[1].bbox
        return transform.apply((box.x0+box.x1)/2,(box.y0+box.y1)/2)[1]
    def height(w):
        box=w[1].bbox
        ys=[transform.apply(x,y)[1] for x in (box.x0,box.x1) for y in (box.y0,box.y1)]
        return max(ys)-min(ys)
    spacing=columns[1]["x"]-columns[0]["x"]
    unit=columns[0]["unit"]["bbox"]
    floor=max(transform.apply(unit[x],unit[y])[1] for x in ("x0","x1") for y in ("y0","y1"))
    body=[w for w in words if vertical(w)>floor]
    markers=[w for w in body if re.fullmatch(r"\d{2}",w[0]) and w[3]<columns[0]["x"]-spacing*.25]
    clusters=[]
    for marker in sorted(markers,key=lambda w:w[3]):
        if not clusters or marker[3]-clusters[-1][0][3]>spacing*.08:
            clusters.append([])
        clusters[-1].append(marker)
    clusters=[group for group in clusters if len({w[0] for w in group})>=4]
    if len(clusters)!=1:
        return ()
    markers=sorted(clusters[0],key=vertical)
    split=(columns[0]["x"]+columns[1]["x"])/2
    amount_bands=((columns[0]["x"]-spacing*.15,split+spacing*.09),(split+spacing*.55,split+spacing*1.10))
    anchors=[]
    for left,right in amount_bands:
        tokens=[w[3] for w in body if left<=w[3]<=right and GROUPED_AMOUNT.fullmatch(w[0].strip())]
        if len(tokens)<3:
            return ()
        anchors.append(sorted(tokens)[len(tokens)//2])
    results=[]
    for i,marker in enumerate(markers):
        code=marker[0]
        if code not in INTERIM_BRIDGE_ROWS:
            continue
        y=vertical(marker); glyph=height(marker)
        lo=(vertical(markers[i-1])+y)/2 if i else y-glyph*1.4
        hi=(vertical(markers[i+1])+y)/2 if i+1<len(markers) else y+glyph*1.4
        left=[w for w in body if w[3]<marker[2] and lo<=vertical(w)<=hi+glyph*.36 and any(c.isalpha() for c in w[0])]
        visual=[]
        for word in sorted(left,key=vertical):
            if not visual or vertical(word)-vertical(visual[-1][0])>glyph*.95:
                visual.append([])
            visual[-1].append(word)
        labels=[w for line in visual for w in sorted(line,key=lambda w:w[2])]
        label=folded(" ".join(w[0] for w in labels))
        definitions=(INTERIM_BRIDGE_ROWS[code],)
        if code in INTERIM_SINGLE_ROWS:
            definitions+=INTERIM_SINGLE_ROWS[code],
        concepts=[concept for concept,aliases in definitions if matches_flow_label(label,aliases)]
        if len(concepts)!=1:
            continue
        choices=[[w for w in body if abs(w[3]-anchor)<=spacing*.10 and lo<vertical(w)<hi
                  and re.fullmatch(r"[0-9.,()\-+–— ]+",w[0]) and (sum(c.isdigit() for c in w[0])>=4 or w[0] in ("-","–","—"))]
                 for anchor in anchors]
        if any(len(group)!=1 for group in choices):
            continue
        results.append(dict(concept=concepts[0],printed_code=code,source_label=label,code_region=marker[1],
            row=line_region(region,[marker[1],*(w[1] for w in labels)],f"b03-interim-{code}"),
            columns=tuple((group[0][0],group[0][1]) for group in choices)))
    return tuple(results)


def link_period_columns(header,cells,raster):
    """Associate source label spans with the repeated physical amount-column anchors."""
    if header is None:
        return ()
    def horizontal(box):
        positions=[raster.transform.apply(box[f"x{x}"],box[f"y{y}"])[0] for x in (0,1) for y in (0,1)]
        return min(positions),max(positions)

    columns={}
    for _,region,binding in cells:
        if region.page!=raster.page or region.space.space_id!=raster.source_space:
            raise ContractError("TABLE_COLUMN_SOURCE")
        columns.setdefault(binding.column_id,[]).append(horizontal(region.bbox.model_dump())[1])
    if len(columns)!=2 or min(map(len,columns.values()))<2:
        return ()
    anchors=sorted((sorted(edges)[len(edges)//2],identifier,len(edges)) for identifier,edges in columns.items())
    explicit=header.get("explicit_dates") or header.get("explicit_years")
    if explicit:
        label_boxes=[horizontal(header["evidence"][side]["bbox"]) for side in ("left","right")]
        centers=[(left+right)/2 for left,right in label_boxes]
        pitch=centers[1]-centers[0]
        if pitch<=0 or any(abs(anchor-center)>=pitch/2 for (anchor,_,_),center in zip(anchors,centers,strict=True)):
            return ()
    links=[]
    for (anchor,identifier,count),side,role in zip(anchors,("left","right"),header["columns"],strict=True):
        proof=header["evidence"][side]
        left,right=horizontal(proof["bbox"])
        margin=(right-left)*0.08
        if not explicit and not left-margin<=anchor<=right+margin:
            return ()
        link=dict(column_id=identifier,column_role=role,candidate_cells=count,region=proof,
                  endpoint=header["current_endpoint"] if side=="left" else header["prior_endpoint"])
        if "prior_year" in header:
            link["printed_year"]=header["current_year"] if side=="left" else header["prior_year"]
        if role=="comparative":
            for kind in ("restatement","reclassification"):
                if kind in header["evidence"]:
                    link["adjustment"]=dict(kind=kind,region=header["evidence"][kind])
        links.append(link)
    return tuple(links)


def unscaled_vnd_flow_units(lines,header):
    """Read bare VND from both printed amount columns, with no competing unit header."""
    labels=[folded(" ".join(word[0] for word in line)) for line in lines]
    scale_hint=r"\b(?:DON VI|(?:TRIEU|NGHIN|NGAN|TY|THOUSAND|MILLION|BILLION|000)\s+(?:VND|DONG))\b"
    if re.search(scale_hint," ".join(labels)) or any(UNIT.fullmatch(text) for text in labels):
        return ()
    matches=[tuple(word[1] for word in line[-2:]) for line in lines if len(line)>=2
             and all(folded(word[0])=="VND" for word in line[-2:])
             and [ref.model_dump(mode="json") for _,ref,*_ in line[-2:]]==header["evidence"]["units"]]
    return matches[0] if len(matches)==1 else ()


def printed_flow_formula(lines,table,row,formula):
    """Require the exact printed expression adjacent to the mapped row label."""
    label,code=row["label_region"].bbox,row["code_region"].bbox
    strip=[word for line in lines for word in line
           if label.x0<=word[1].bbox.x0 and word[1].bbox.x1<=code.x0
           and label.y0-code.height<=word[1].bbox.y0<=label.y1+code.height
           and label.y0-code.height<=word[1].bbox.y1<=label.y1+code.height]
    starts=[word for word in strip if word[0].startswith("(") and word[0][1:2].isdecimal()]
    matches=[]
    for start in starts:
        box=start[1].bbox
        mid=(box.y0+box.y1)/2
        peers=sorted((word for word in strip if word[1].bbox.x0>=box.x0
                      and abs((word[1].bbox.y0+word[1].bbox.y1)/2-mid)<=box.height*.75),
                     key=lambda w:w[1].bbox.x0)
        end=next((i for i,part in enumerate(peers) if part[0].endswith(")")),None)
        if end is not None and "".join(w[0].strip() for w in peers[:end+1])==formula:
            matches.append(line_region(table,[w[1] for w in peers[:end+1]],"formula-"+row["printed_code"]))
    return matches[0] if len(matches)==1 else None


def mapped_concept(label, printed_code):
    """An observation needs both the printed code and its authorized row label."""
    label=re.sub(r"^[A-D]\.\s+","",folded(label).strip(" .:")).replace(" ","")
    return next((concept for concept,(code,names) in B003_ROWS.items()
                 if code==printed_code and any(label==name.replace(" ","") for name in names)),None)


def matches_flow_label(label,names):
    return any(folded(label).replace(" ","")==name.replace(" ","") for name in names)


def page_header(lines, region, first_value_row):
    """Read the shared day/month caption and physical year/currency columns."""
    header=lines[:first_value_row]
    labels=[folded(" ".join(word[0] for word in line)) for line in header]
    joined=" ".join(labels)
    continuation=bool(re.search(r"\bTIEP THEO\b",joined))
    exact=next((line for line,label in zip(header,labels,strict=True) if BALANCE_TITLE in label),None)
    # Tesseract read DOI as BOI on a continuation with a repeated form and column headings.
    title=exact or next((line for line,label in zip(header,labels,strict=True)
                         if continuation and BALANCE_TITLE.replace("DOI","BOI") in label),None)
    form=next((line for line,label in zip(header,labels,strict=True) if FORM_CODE.search(label)),None)
    caption=re.search(r"\bTAI NGAY (\d{1,2}) THANG (\d{1,2}) NAM\b",joined)
    years=[(text,ref,left,right) for line in header for text,ref,left,right in line
           if re.fullmatch(r"20\d{2}",text)]
    currencies=[(ref,left,right) for line in header for text,ref,left,right in line if folded(text)=="VND"]
    if title is None or form is None or caption is None or len(years)!=2 or len(currencies)!=2:
        return None
    years.sort(key=lambda word:word[2])
    currencies.sort(key=lambda word:word[1])
    if years[0][0]==years[1][0] or any(
            abs((year[2]+year[3]-unit[1]-unit[2])/2)>2*max(year[3]-year[2],unit[2]-unit[1])
            for year,unit in zip(years,currencies,strict=True)):
        return None
    try:
        dates=tuple(date(int(year[0]),int(caption[2]),int(caption[1])).isoformat() for year in years)
    except ValueError:
        return None
    def evidence(line,label):
        return line_region(region,[word[1] for word in line],label).model_dump(mode="json")

    caption_line=next((line for line,label in zip(header,labels,strict=True)
                       if "TAI NGAY" in label and "THANG" in label),None)
    if caption_line is None:
        return None
    scaled=bool(re.search(r"\b(?:TRIEU|NGHIN|NGAN|TY|THOUSAND|MILLION|BILLION|000)\s+(?:VND|DONG)\b",joined))
    return dict(template=B01_TEMPLATE,scope="consolidated",currency="VND",periods=dates,
                unit_multiplier=None if scaled else "1",
                continuation=continuation,title_state="READ" if exact else "OCR_VARIANT",page=region.page,
                evidence=dict(title=evidence(title,"b01-title"),form=evidence(form,"b01-form"),
                    caption=evidence(caption_line,"b01-caption"),
                    years=[word[1].model_dump(mode="json") for word in years],
                    currencies=[word[0].model_dump(mode="json") for word in currencies]))


def accounting_basis(lines, region):
    """Locate a source assertion that the consolidated report follows Vietnamese standards."""
    for i,(line,following) in enumerate(zip(lines,lines[1:])):
        text=folded(" ".join(word[0] for word in (*line,*following)))
        if ("HOP VOI CAC CHUAN MUC KE TOAN VIET NAM" in text
                and "CHE DO KE TOAN DOANH NGHIEP VIET NAM" in text
                and "TRINH BAY BAO CAO TAI CHINH HOP NHAT" in text):
            return line_region(region,[word[1] for word in (*line,*following)],f"vas-basis-{i}")
    return None


def stitch_headers(headers):
    """Require a consecutive, same-source continuation with matching printed columns."""
    if not headers or headers[0] is None or headers[0]["continuation"]:
        raise ContractError("B01_HEADER_MISSING")
    first=headers[0]
    for left,right in zip(headers,headers[1:]):
        if (right is None or not right["continuation"] or right["page"].source!=first["page"].source
                or right["page"].physical_index!=left["page"].physical_index+1
                or any(right[key]!=first[key] for key in ("template","scope","currency","unit_multiplier","periods"))):
            raise ContractError("B01_CONTINUATION_UNRESOLVED")
    return tuple(header["evidence"] for header in headers)


def mapped_rows(lines, region, transform, *, inspect_lexical_defects=False):
    """Recover split OCR baselines only when bands overlap and left/right roles agree."""
    def band(line):
        ys=[transform.apply(x,y)[1] for _,ref,_,_ in line
            for x in (ref.bbox.x0,ref.bbox.x1) for y in (ref.bbox.y0,ref.bbox.y1)]
        return min(ys),max(ys)

    bands=[band(line) for line in lines]
    result=[]
    for i,line in enumerate(lines):
        low,high=bands[i]
        for text,code_ref,_,code_right in line:
            if not any(text==code for code,_ in B003_ROWS.values()):
                continue
            nearby=[]
            for j in range(max(0,i-1),min(len(lines),i+2)):
                bottom,top=bands[j]
                if j==i or min(high,top)-max(low,bottom)>0.65*min(high-low,top-bottom):
                    nearby.extend(lines[j])
            amounts=sorted((word for word in nearby if word[2]>code_right and (
                GROUPED_AMOUNT.fullmatch(word[0]) or inspect_lexical_defects and
                re.fullmatch(r"[\d.,]+",word[0]) and sum(c.isdecimal() for c in word[0])>=6)),
                           key=lambda word:word[2])
            if (len(amounts)!=2 or amounts[0][3]>=amounts[1][2]
                    or not any(GROUPED_AMOUNT.fullmatch(w[0]) for w in amounts)):
                continue
            label_words=sorted((word for word in nearby if code_right<=word[2]
                               and word[3]<=amounts[0][2] and any(c.isalpha() for c in word[0])),
                              key=lambda word:word[2])
            concept=mapped_concept(" ".join(word[0] for word in label_words),text)
            if concept is not None:
                result.append(dict(concept=concept,printed_code=text,
                    row=line_region(region,[code_ref,*(word[1] for word in label_words)],f"b01-row-{i}"),
                    columns=tuple((word[0],word[1]) for word in amounts)))
    return result


def mapped_flow_rows(lines, region, cells, columns, statement, transform, *, inspect_lexical_defects=False):
    """Bind exact flow row labels, including bounded continuations before the next code."""
    definitions=FLOW_ROWS.get(statement,{})
    if len(columns)!=2:
        return ()
    column_ids=tuple(column["column_id"] for column in columns)
    cell_columns={ref:binding.column_id for _,ref,binding in cells}
    anchors={}
    if inspect_lexical_defects:
        for line in lines:
            for _,ref,_,right in line:
                if ref in cell_columns:
                    anchors.setdefault(cell_columns[ref],[]).append(right)
        if any(len(anchors.get(key,()))<2 for key in column_ids):
            return ()
        anchors={key:sorted(values)[len(values)//2] for key,values in anchors.items()}
        tolerance=(anchors[column_ids[1]]-anchors[column_ids[0]])*.12
        if tolerance<=0:
            return ()
    bands=[]
    for line in lines:
        ys=[transform.apply(x,y)[1] for _,ref,_,_ in line
            for x in (ref.bbox.x0,ref.bbox.x1) for y in (ref.bbox.y0,ref.bbox.y1)]
        bands.append((min(ys),max(ys)))
    all_words=[word for line in lines for word in line]

    def preceding_code_labels(code_word):
        _,ref,left,right=code_word
        # A repeated code column fences labels that wrap above or below the amount.
        def vertical(word):
            box=word[1].bbox
            ys=[transform.apply(x,y)[1] for x in (box.x0,box.x1) for y in (box.y0,box.y1)]
            return min(ys),max(ys)

        def center(word):
            low,high=vertical(word)
            return (low+high)/2

        codes=[word for word in all_words if re.fullmatch(r"\d{2}",word[0])
               and abs(word[2]-left)<(right-left)/2]
        if len(codes)<3:
            return []
        y=center(code_word)
        top,bottom=vertical(code_word)
        previous=max((center(word) for word in codes if center(word)<y),default=y-2*(bottom-top))
        following=min((center(word) for word in codes if center(word)>y),default=y+2*(bottom-top))
        labels=[word for word in all_words if word[3]<=left and (previous+y)/2<center(word)<(following+y)/2
                and any(char.isalpha() for char in word[0])]
        heights=sorted(high-low for low,high in map(vertical,labels))
        if not heights:
            return []
        tolerance=heights[len(heights)//2]*.65
        visual=[]
        for word in sorted(labels,key=center):
            if visual and center(word)-center(visual[-1][0])<=tolerance:
                visual[-1].append(word)
                continue
            visual.append([word])
        return [word for row in visual for word in sorted(row,key=lambda w:w[2])]

    result=[]
    for i,line in enumerate(lines):
        for code_word in line:
            code,code_ref,left,right=code_word
            if code not in definitions:
                continue
            block=list(line)
            for j,following in enumerate(lines[i+1:i+3],i+1):
                previous,neighbor=bands[j-1],bands[j]
                if neighbor[0]-previous[1]>max(previous[1]-previous[0],neighbor[1]-neighbor[0]):
                    break
                if any(re.fullmatch(r"\d{2}",t) and abs(x-left)<right-left for t,_,x,_ in following):
                    break
                block.extend(following)
            if inspect_lexical_defects:
                per_column=[
                    [(text,ref,x) for text,ref,x,end in block if x>=right and
                     (cell_columns.get(ref)==key or ref not in cell_columns and abs(end-anchors[key])<=tolerance
                      and (CELL_LITERAL.fullmatch(text.strip()) or re.fullmatch(r"[|().,\d+\-]+",text.strip())
                           and sum(c.isdecimal() for c in text)>=4))]
                    for key in column_ids]
                if any(len(options)!=1 for options in per_column):
                    continue
                amounts=[options[0] for options in per_column]
            else:
                amounts=sorted(((text,ref,x) for text,ref,x,_ in block if GROUPED_AMOUNT.fullmatch(text)
                                and ref in cell_columns),key=lambda a:a[2])
                if len(amounts)!=2 or tuple(cell_columns[a[1]] for a in amounts)!=column_ids:
                    continue
            label_words=[w for w in block if right<=w[2] and w[3]<=amounts[0][2] and any(c.isalpha() for c in w[0])]
            concept,labels=definitions[code]
            label=folded(" ".join(w[0].strip("|") for w in label_words))
            if not matches_flow_label(label,labels) and inspect_lexical_defects:
                label_words=preceding_code_labels(code_word)
                label=folded(" ".join(w[0].strip("|") for w in label_words))
            if not matches_flow_label(label,labels):
                continue
            result.append(dict(concept=concept,printed_code=code,
                row=line_region(region,[code_ref,*(w[1] for w in label_words)],f"{statement.lower()}-row-{i}"),
                columns=tuple((text,ref) for text,ref,_ in amounts),source_label=label,code_region=code_ref,
                label_region=line_region(region,[w[1] for w in label_words],f"{statement.lower()}-label-{i}")))
    return tuple(result)


def locate(lines,headers,region):
    """Locate printed labels and headers; retain original page coordinates."""
    balance=any(kind=="balance_sheet" for _,kind in headers["statement"])
    results=[]
    for index,line in enumerate(lines):
        tokens=[folded(text) for text,_,_,_ in line]
        label=" ".join(tokens)
        tags=[]
        if any(i==index and kind=="balance_sheet" for i,kind in headers["statement"]):
            tags.append(("statement",None,True))
        if FORM_CODE.search(label):
            tags.append(("form",None,True))
        if "CHUAN MUC KE TOAN VIET NAM" in label or "CHE DO KE TOAN DOANH NGHIEP VIET NAM" in label:
            tags.append(("accounting_basis",None,True))
        if index in headers["unit"] or re.search(r"\b(?:DON VI TINH|DON VI)\s*[:\-]",label):
            tags.append(("unit",None,True))
        if PRINTED_DATE.search(label) and (balance or index<15):
            tags.append(("date",None,True))
        if balance:
            for concept,(code,aliases) in B003_ROWS.items():
                if any(label.startswith(alias) or (code in tokens and alias in label) for alias in aliases):
                    tags.append(("row",concept,code in tokens))
                elif code in tokens and any(re.fullmatch(r"\(?\d[\d.,]+\)?", token)
                        and len(token)>5 for token in tokens):
                    tags.append(("printed_code_hint",concept,True))
        if tags:
            area=line_region(region,[ref for _,ref,_,_ in line],f"b01-locator-{index}")
            results.extend(dict(kind=kind,concept=concept,printed_code_observed=code_seen,
                line=index,region=area.model_dump(mode="json")) for kind,concept,code_seen in tags)
    return results
