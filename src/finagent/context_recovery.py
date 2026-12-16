"""Source-bound metadata recovery from evidence supplied by the document broker."""
from datetime import date, timedelta
import re
from typing import NamedTuple

from pydantic import ValidationError

from .contracts.base import ContractError
from .contracts.context import ContextBinding, FlowPeriod
from .contracts.execution import require_current_authorization
from .contracts.geometry import RegionRef
from .evidence_retrieval import bm25, fuse_ranks
from .local_store import digest
from .statements import CONTINUED, review_heading
from .table_structure import SCALES, UNIT, assertion, folded


class ContextSpan(NamedTuple):
    text: str
    region: RegionRef
    level: str
    section: RegionRef | None = None
    heading: str = ""
    continuation: RegionRef | None = None
    continuation_text: str = ""

    @classmethod
    def from_note(cls,row):
        return cls(row["text"].removeprefix("Narrative "),RegionRef.model_validate(row["region"]),"document",
                   RegionRef.model_validate(row["section"]) if "section" in row else None,row.get("heading",""),
                   RegionRef.model_validate(row["continuation"]) if "continuation" in row else None,
                   row.get("continuation_text",""))


QUERIES = {
    "period":"kỳ kế toán năm niên độ năm tài chính fiscal year start end",
    "currency":"đơn vị tiền tệ currency đơn vị tính",
    "unit_multiplier":"đơn vị tính nghìn triệu tỷ reporting units",
    "basis":"cơ sở lập chuẩn mực kế toán VAS IFRS accounting standards",
    "scope":"báo cáo tài chính hợp nhất riêng consolidated separate",
    "restatement":"trình bày lại restated",
    "reclassification":"phân loại lại reclassified",
    "closing_cash_formula":"công thức tiền tương đương tiền cuối năm cash equivalents end period calculation",
}
PRINTED_CLOSING_FORMULA=re.compile(r"(?:TIEN VA CAC KHOAN TUONG DUONG TIEN )?CUOI (?:NAM|KY) "
    r"\((\d{2,3})(\s*=\s*|\s+)(\d{2,3}(?:\s*[+\-]\s*\d{2,3}){1,7})\)\.?$")
CALENDAR=re.compile(r"^(?:KY KE TOAN NAM|NIEN DO KE TOAN|NAM TAI CHINH)(?: CUA [A-Z ]{2,70})? "
    r"(?:BAT DAU )?TU NGAY (\d{1,2}) THANG (\d{1,2}) (?:VA KET THUC|DEN) NGAY (\d{1,2}) THANG (\d{1,2})\.?$")
EN_CALENDAR=re.compile(r"^(?:THE )?FISCAL YEAR (?:STARTS|BEGINS) ON (\d{1,2}) ([A-Z]+) AND ENDS ON (\d{1,2}) ([A-Z]+)\.?$")
EN_MONTHS={name:month for month,name in enumerate(("JANUARY","FEBRUARY","MARCH","APRIL","MAY","JUNE",
    "JULY","AUGUST","SEPTEMBER","OCTOBER","NOVEMBER","DECEMBER"),1)}
CURRENCY_NOTE=re.compile(r"^DON VI TIEN TE KE TOAN CUA (?:CONG TY|TAP DOAN) LA (DONG VIET NAM|DO LA MY|BANG ANH) "
    r"\((VND|USD|GBP)\) CUNG LA DON VI TIEN TE DUOC SU DUNG CHO MUC DICH LAP VA TRINH BAY BAO CAO TAI CHINH( HOP NHAT)?\.?$")
CAUSE_QUESTION=re.compile(r"^(?:VI SAO|TAI SAO|WHY|NGUYEN NHAN NAO KHIEN|DIEU GI KHIEN) (.+?)\s*[?.]?$")
CHANGE=re.compile(r"\s+(TANG|GIAM|THAY DOI|INCREASED|DECREASED|CHANGED)\b")
CAUSE_UNCERTAINTY=re.compile(r"\b(?:CO THE|DU KIEN|CHUA|KHONG|GIA DINH|MAY|MIGHT|EXPECTED|NOT|IF)\b")
CAUSE_CONDITION=re.compile(r"\b(?:IF|UNLESS|NEU|GIA DINH)\b")
CAUSE_OUTLOOK=re.compile(r"\b(?:FORECAST|PROJECTED|TARGET|PLAN|OUTLOOK|WILL|WOULD|SHOULD|"
                         r"DU BAO|MUC TIEU|KE HOACH|TRIEN VONG|SE)\b")
CAUSE_YEAR=re.compile(r"\b(?:FY\s*)?((?:19|20)[0-9]{2})\b")
NARRATIVE_YEAR=re.compile(r"\b(?:FY\s*|(?:IN|TRONG|NAM)\s+)((?:19|20)[0-9]{2})\b")
CAUSE_HEADING=re.compile(r"NOTE B09 \| ENTITY ([^|]+) \| SCOPE (SEPARATE|CONSOLIDATED) \| "
                         r"FY((?:19|20)[0-9]{2}) (RESULTS|OUTLOOK|FORECAST|TARGET|PLAN)")


def narrative_period(span,change_clause,entity,scope,verified_period=None):
    """Resolve explicit period evidence within the scoped narrative excerpt."""
    years=set(NARRATIVE_YEAR.findall(change_clause))
    if not set(CAUSE_YEAR.findall(change_clause))<=years:
        return "PERIOD_UNRESOLVED",years,None
    evidence=None
    section=review_heading(span.heading)
    if section is not None:
        key,owner,report_scope,period,mode=section
        if span.section is None or owner!=folded(entity) or report_scope!=scope:
            return "WRONG_CONTEXT",years,None
        if mode not in ("ACTUAL","THUC TE"):
            return "NON_ORIGINAL_ACTUAL",years,None
        year=str(period.fiscal_year)
        if (verified_period!=period or years and years!={year}):
            return "WRONG_PERIOD",years,None
        evidence=dict(region=span.section.model_dump(mode="json"),text_sha256=digest(span.heading.encode()),
                      interval=period.model_dump(mode="json"))
        if span.continuation:
            marker=CONTINUED.fullmatch(folded(span.continuation_text))
            if marker is None or marker[1]!=key:
                return "WRONG_CONTEXT",years,None
            evidence["continuation"]=dict(region=span.continuation.model_dump(mode="json"),
                                          text_sha256=digest(span.continuation_text.encode()))
        return "ACTUAL",{year},evidence
    if span.heading.startswith("Note B09 | "):
        match=CAUSE_HEADING.fullmatch(folded(span.heading))
        if (not match or span.section is None or span.section.region_id==span.region.region_id
                or span.section.page!=span.region.page or match[1]!=folded(entity) or match[2]!=scope.upper()):
            return "WRONG_CONTEXT",years,None
        if match[4]!="RESULTS":
            return "PROSPECTIVE",years,None
        if years and years!={match[3]}:
            return "PERIOD_CONFLICT",years,None
        evidence=dict(region=span.section.model_dump(mode="json"),text_sha256=digest(span.heading.encode()))
        years={match[3]}
    return "ACTUAL",years,evidence


class CauseObjective(NamedTuple):
    topic: str
    change: str | None
    prospective: bool
    years: tuple[str,...]
    aliases: tuple[str,...] = ()


def legacy_calendar_year(period):
    if period is None or period.kind!="flow" or period.period_type not in ("annual","other"):
        return None
    year=str(period.fiscal_year)
    return year if period.start.isoformat()==year+"-01-01" and period.end.isoformat()==year+"-12-31" else None


def cause_objective(question,*,source_labels=()):
    question=re.sub(r"^(?:THEO THUYET MINH|THEO BAO CAO|ACCORDING TO THE NOTES),? ","",question)
    match=CAUSE_QUESTION.fullmatch(question)
    if not match:
        return None
    change=CHANGE.search(match[1])
    topic=match[1][:change.start()].strip() if change else match[1].strip()
    prospective=topic.endswith(" SE")
    if prospective:
        topic=topic.removesuffix(" SE")
    for label in sorted(source_labels,key=len,reverse=True):
        if label:
            for suffix in (" CUA "+label," "+label):
                if topic.endswith(suffix):
                    topic=topic.removesuffix(suffix)
                    break
    if len(topic)<=100 and re.fullmatch(r"[A-Z ]+",topic):
        return CauseObjective(topic,change[1] if change else None,prospective,
                              tuple(dict.fromkeys(CAUSE_YEAR.findall(match[1]))))
    return None


def required_context_evidence(question):
    words=" "+folded(question)+" "
    if cause_objective(words.strip()):
        return None
    period=any(term in words for term in (" KY KE TOAN "," NIEN DO "," NAM TAI CHINH "," FISCAL YEAR "))
    formula=" CONG THUC " in words and any(term in words for term in (" CUOI NAM "," CUOI KY "))
    if period!=formula:
        return "period" if period else "closing_cash_formula"
    return None


def observed_metadata(field,span,scope=None):
    text=folded(span.text)
    if field=="closing_cash_formula" and span.level=="statement" and any(
            label in folded(span.heading) for label in ("BAO CAO LUU CHUYEN TIEN TE","STATEMENT OF CASH FLOWS")):
        formula=PRINTED_CLOSING_FORMULA.fullmatch(text)
        if formula:
            target,separator,expression=formula.groups()
            terms=tuple(re.findall(r"[+-]?\d+",re.sub(r"\s+","",expression)))
            if len({term.lstrip("+-") for term in terms})==len(terms) and target not in {
                    term.lstrip("+-") for term in terms}:
                return target,terms,"=" in separator
    if field=="period" and span.level in ("document","statement"):
        local=CALENDAR.fullmatch(text)
        english=EN_CALENDAR.fullmatch(text)
        if local:
            if scope=="consolidated" and " CUA " in text and " CUA TAP DOAN " not in text:
                return None
            start_day,start_month,end_day,end_month=map(int,local.groups())
        elif english and english[2] in EN_MONTHS and english[4] in EN_MONTHS:
            start_day,start_month,end_day,end_month=int(english[1]),EN_MONTHS[english[2]],int(english[3]),EN_MONTHS[english[4]]
        else:
            return None
        try:
            date(2000,start_month,start_day)
            date(2000,end_month,end_day)
        except ValueError:
            return None
        return (start_month,start_day,end_month,end_day)
    if field in ("currency","unit_multiplier") and span.level in ("header","column","statement"):
        match=UNIT.fullmatch(text)
        if match:
            scale,currency=match.groups()
            return SCALES[scale] if field=="unit_multiplier" else "VND" if currency=="DONG" else currency
    if field=="currency" and span.level=="document":
        match=CURRENCY_NOTE.fullmatch(re.sub(r'["“”]',"",text))
        if match and (match[3] is not None)==(scope=="consolidated"):
            code={"DONG VIET NAM":"VND","DO LA MY":"USD","BANG ANH":"GBP"}[match[1]]
            return code if code==match[2] else None
    if field=="basis" and span.level in ("document","statement"):
        if re.fullmatch(r"(?:CO SO LAP|LAP THEO):? (?:VAS|CHUAN MUC KE TOAN VIET NAM)\.?",text):
            return "VAS"
        if re.fullmatch(r"(?:PREPARED IN ACCORDANCE WITH|BASIS OF PREPARATION:?) IFRS\.?",text):
            return "IFRS"
    if field=="scope" and span.level in ("header","statement"):
        match=re.fullmatch(r"(?:BAO CAO TAI CHINH (HOP NHAT|RIENG LE)|(CONSOLIDATED|SEPARATE) FINANCIAL STATEMENTS)",text)
        if match:
            return "consolidated" if (match[1] or match[2]) in ("HOP NHAT","CONSOLIDATED") else "separate"
    if field in ("restatement","reclassification") and span.level=="column":
        labels={"restatement":"TRINH BAY LAI|RESTATED","reclassification":"PHAN LOAI LAI|RECLASSIFIED"}
        term=labels[field]
        if re.fullmatch(r"20\d{2}\s*(?:\((?:"+term+r")\)|(?:"+term+r"))",text):
            return True
    return None


def flow_period(year,calendar=None,*,annual_caption=None,interval=None,period_type="annual",quarter=None):
    """Use explicit intervals for short/interim periods and a caption to anchor recurring years."""
    if interval is not None:
        start,end=interval
        if end.year!=year or annual_caption is not None and end!=annual_caption or start>end:
            return None
    elif calendar is not None and annual_caption is not None and period_type=="annual" and year<=annual_caption.year:
        start_month,start_day,end_month,end_day=calendar
        try:
            if (annual_caption.month,annual_caption.day)!=(end_month,end_day):
                return None
            start=date(year-((start_month,start_day)>(end_month,end_day)),start_month,start_day)
            end=date(year,end_month,end_day)
        except ValueError:
            return None
        # A recurring single-year calendar must join to itself without a gap.
        try:
            next_day=end+timedelta(days=1)
        except OverflowError:
            return None
        if (next_day.month,next_day.day)!=(start_month,start_day):
            return None
        return FlowPeriod(start=start,end=end,fiscal_year=year,period_type="annual",months=12)
    else:
        return None
    return FlowPeriod(start=start,end=end,fiscal_year=year,period_type=period_type,quarter=quarter)


def bind_annual_period(binding,verified_metadata,column,caption,annual_caption):
    """Apply one verified field to an existing typed table hypothesis."""
    claim=verified_metadata.get("claim",{})
    if (verified_metadata.get("status")!="VERIFIED_DOCUMENT_METADATA" or claim.get("field")!="period"
            or claim.get("source")!=binding.source.model_dump(mode="json") or claim.get("scope")!=binding.scope
            or column["column_id"]!=binding.column_id):
        raise ContractError("CONTEXT_PERIOD_BINDING")
    region=RegionRef.model_validate(claim["region"])
    column_region=RegionRef.model_validate(column["region"])
    if any(ref.page.source!=binding.source for ref in (region,column_region,caption)) or column_region.page!=caption.page:
        raise ContractError("CONTEXT_PERIOD_BINDING")
    year=column["printed_year"]
    period=flow_period(year,claim["value"],annual_caption=annual_caption)
    if period is None or column.get("endpoint") not in (None,period.end.isoformat()):
        raise ContractError("CONTEXT_PERIOD_CONFLICT")
    if binding.state=="CONFLICTING" or binding.period is not None and binding.period!=period:
        raise ContractError("CONTEXT_PERIOD_CONFLICT")
    proof=(assertion("period","document",region,"fiscal-calendar"),
           assertion("period","column",column_region,str(year)),
           assertion("period","header",caption,annual_caption.isoformat()))
    ambiguities=tuple(k for k in binding.ambiguities if k!="period")
    updates=dict(period=period,ambiguities=ambiguities,evidence=tuple(dict.fromkeys((*binding.evidence,*proof))))
    if binding.state=="AMBIGUOUS" and not ambiguities:
        try:
            return ContextBinding.model_validate(binding.model_dump()|updates|{"state":"RESOLVED"})
        except ValidationError:
            updates["state"]="UNKNOWN"
    return ContextBinding.model_validate(binding.model_dump()|updates)


class ScopedContextRecovery:
    """Rank bound evidence, ask a trusted reader only when retrieval misses, and recheck authority."""

    def __init__(self,source,entity,scope,authorizer,lookup,*,expand=None,verify_lookup=None,native=None,ocr=None):
        self.source,self.entity,self.scope=source,entity,scope
        self.authorizer,self.lookup,self.native,self.ocr=authorizer,lookup,native,ocr
        self.expand,self.verify_lookup=expand,verify_lookup or lookup

    def authorize(self,ctx,operation):
        require_current_authorization(ctx,self.source.source_id.root,operation,self.authorizer)
        if ctx.source_tier!="public" or ctx.tenant_id!=self.source.tenant_id:
            raise ContractError("CONTEXT_RECOVERY_SCOPE")

    def read_spans(self,ctx,ledger,objective,reader,tool,*,verify=False):
        ledger.check(final=verify)
        ledger.debit("physical")
        ledger.debit("total")
        self.authorize(ctx,"read")
        self.authorize(ctx,"review" if tool in ("retrieve_context","expand_context") else "process")
        if tool=="read_context_ocr":
            self.authorize(ctx,"ocr-context")
        spans=[]
        for span in reader(ctx,objective):
            if len(spans)==256:
                raise ContractError("CONTEXT_RECOVERY_EVIDENCE")
            spans.append(span)
        self.authorize(ctx,"read")
        self.authorize(ctx,"review" if tool in ("retrieve_context","expand_context") else "process")
        if tool=="read_context_ocr":
            self.authorize(ctx,"ocr-context")
        ledger.check(final=verify)
        if (any(not isinstance(span,ContextSpan) for span in spans)
                or len({span.region.region_id for span in spans})!=len(spans)
                or any(span.region.page.source!=self.source or not 0<len(span.text)<=4096 or
                       span.level not in ("document","statement","header","column") or len(span.heading)>512 or
                       len(span.continuation_text)>512 or
                       (span.continuation is None)!=(not span.continuation_text) or
                       (span.continuation is not None and (span.section is None or span.continuation.page!=span.region.page
                        or span.continuation.region_id==span.region.region_id or span.section.page.source!=self.source
                        or span.section.page.physical_number+1!=span.region.page.physical_number)) or
                       (span.continuation is None and span.section is not None and span.section.page!=span.region.page)
                       for span in spans)):
            raise ContractError("CONTEXT_RECOVERY_EVIDENCE")
        return tuple(spans)

    def round(self,ctx,ledger,field,reader,tool,*,verify=False):
        spans=self.read_spans(ctx,ledger,field,reader,tool,verify=verify)
        docs=[dict(id=s.region.region_id.root,snapshot=self.source.sha256,lexical=s.heading+" "+s.text,span=s) for s in spans]
        ranked=fuse_ranks(bm25(docs,QUERIES[field]),bm25(docs,QUERIES[field],fold_accents=True))
        by_id={span.region.region_id.root:observed_metadata(field,span,self.scope) for span in spans}
        values={value for value in by_id.values() if value is not None}
        if not verify:
            ledger.trace.append(dict(tool=tool,field=field,ranked=len(ranked),values=len(values)))
        if len(values)!=1:
            return ("CONFLICTING" if values else "MISSING",None)
        supported=next((doc for doc in ranked if by_id[doc["id"]] is not None),None)
        if supported is None:
            return "MISSING",None
        span,value=supported["span"],by_id[supported["id"]]
        return "FOUND",dict(field=field,value=value,tool=tool,source=self.source.model_dump(mode="json"),
            entity=self.entity,scope=self.scope,region=span.region.model_dump(mode="json"),text_sha256=digest(span.text.encode()),
            section=span.section.model_dump(mode="json") if span.section else None)

    def cause_round(self,ctx,ledger,objective,reader,tool,*,verify=False,verified_year=None,verified_period=None):
        topic,change,prospective,years,aliases=objective
        spans=self.read_spans(ctx,ledger,"cause",reader,tool,verify=verify)
        docs=[dict(id=span.region.region_id.root,snapshot=self.source.sha256,lexical=span.heading+" "+span.text,span=span)
              for span in spans if span.level in ("document","statement")]
        topics=tuple(sorted((topic,*aliases),key=lambda label:(-len(label),label)))
        ranked=bm25(docs," ".join(topics),fold_accents=True)
        matches=[]
        bound=[]
        opposing=[]
        skipped={}
        increasing=("TANG","INCREASED")
        decreasing=("GIAM","DECREASED")
        if change in increasing:
            affirmative=increasing
            opposites=(*decreasing,"KHONG TANG","DID NOT INCREASE")
        elif change in decreasing:
            affirmative=decreasing
            opposites=(*increasing,"KHONG GIAM","DID NOT DECREASE")
        else:
            affirmative=(change,) if change else ()
            opposites=()
        opposition=re.compile(r"(?:"+"|".join(opposites)+r")\b") if opposites else None
        for doc in ranked:
            span=doc["span"]
            body=folded(span.text)
            structured=review_heading(span.heading) is not None
            excerpt=None
            if structured:
                # Retain the entire source region in the proof and classify its first sentence separately.
                excerpt=re.split(r"(?<=[.!?])\s+",span.text,maxsplit=1)[0]
                positive=re.split(r",? (?:not because of|khong phai do|không phải do)\b",excerpt,maxsplit=1,flags=re.I)[0]
                if positive!=excerpt:
                    excerpt=positive.rstrip(" ,")
                    body=folded(excerpt)+"."
                else:
                    body=folded(excerpt)
            subject=re.sub(r"\bCUA (?:CONG TY|TAP DOAN)\b ","",body.removeprefix("THEO DO "),count=1)
            surface=next((label for label in topics if subject.startswith(label+" ")),None)
            if surface is None:
                continue
            prefix=f"{surface}{' SE' if prospective else ''} "
            change_clause=re.split(r"\b(?:DO|VI|BECAUSE OF|DUE TO)\b|\. ",subject,maxsplit=1)[0]
            context,printed_years,period_evidence=narrative_period(span,change_clause,self.entity,self.scope,verified_period)
            if context!="ACTUAL" or CAUSE_CONDITION.search(body) or not prospective and CAUSE_OUTLOOK.search(body):
                reason=context if context!="ACTUAL" else "NON_ACTUAL_LANGUAGE"
                skipped[reason]=skipped.get(reason,0)+1
                continue
            year=verified_year if not structured else str(verified_period.fiscal_year)
            exact_year=year is not None and printed_years=={year}
            if (verified_year is not None and not exact_year and (printed_years or years)
                    or verified_year is None and not set(years)<=printed_years):
                skipped["WRONG_PERIOD"]=skipped.get("WRONG_PERIOD",0)+1
                continue
            if opposition and change_clause.startswith(prefix):
                counter=opposition.match(change_clause[len(prefix):])
                if (counter and not CAUSE_UNCERTAINTY.search(change_clause[len(prefix)+counter.end():])):
                    opposing.append(span)
            if change is None or CAUSE_UNCERTAINTY.search(body):
                continue
            if prospective:
                # Match the projected change and the explicit reason within the same excerpt.
                marker=f"{topic} SE {change} "
                before,separator,reason=body.removeprefix("THEO DO ").partition(". LY DO ")
                subject=re.sub(r"\bCUA (?:CONG TY|TAP DOAN)\b ","",before,count=1)
                if (separator and subject.startswith(marker) and ". " not in before and body.endswith(".")
                        and not re.search(r"\b(?:DO|VI|BOI)\b",subject[len(marker):])
                        and (stated:=re.fullmatch(rf"{change} ([A-Z ]{{2,70}}) LA ([^.!?]{{5,}})\.",reason))
                        and topic.startswith(stated[1]+" ")):
                    matches.append((span,period_evidence,excerpt))
                continue
            stated=next((word for word in affirmative if body.startswith(surface+" "+word+" ")),None)
            if stated is None:
                continue
            remainder=body[len(surface+" "+stated)+1:]
            if re.fullmatch(r"(?:(?:TRONG|NAM|IN|BY) [A-Z0-9 ,.%]+ )?(?:DO|VI|BECAUSE OF|DUE TO) [^.!?]{5,}\.?",remainder) and body.endswith("."):
                (bound if exact_year else matches).append((span,period_evidence,excerpt))
        if bound:
            matches=bound
        if not verify:
            ledger.trace.append(dict(tool=tool,field="cause",ranked=len(ranked),explicit=len(matches),opposing=len(opposing),
                                     period_bound=len(bound),excluded=skipped))
        if opposing:
            return "CONFLICTING",None
        if not matches:
            return "MISSING",None
        if len(matches)>1 and not all(evidence and "interval" in evidence for _,evidence,_ in matches):
            return "AMBIGUOUS",None
        claims=[]
        for span,evidence,excerpt in sorted(matches,key=lambda row:(row[0].region.page.physical_number,row[0].region.region_id.root)):
            claim=dict(claim_type="SOURCE_STATED_CAUSE",source=self.source.model_dump(mode="json"),entity=self.entity,
                       scope=self.scope,region=span.region.model_dump(mode="json"),
                       text_sha256=digest(span.text.encode()),quote=span.text)
            if prospective:
                claim["prospective"]=True
            if bound:
                claim["fiscal_year"]=str(verified_period.fiscal_year) if excerpt is not None else verified_year
                if evidence:
                    claim["period_evidence"]=evidence
            if excerpt is not None:
                claim["attributed_sentence"]=excerpt
            claims.append(claim)
        return "FOUND",claims[0] | ({"additional_explanations":claims[1:]} if len(claims)>1 else {})

    def recover(self,ctx,ledger,field):
        if field not in QUERIES:
            raise ContractError("RECOVERY_FIELD_UNSUPPORTED")
        for tool,reader in (("retrieve_context",self.lookup),("expand_context",self.expand),
                            ("extract_context_native",self.native),("read_context_ocr",self.ocr)):
            if reader is None or tool=="read_context_ocr" and ledger.usage["ocr"]>=ledger.profile["ocr"]:
                continue
            if tool=="read_context_ocr":
                ledger.debit("ocr")
            state,result=self.round(ctx,ledger,field,reader,tool)
            if state!="MISSING":
                return state,result
        return "MISSING",None
