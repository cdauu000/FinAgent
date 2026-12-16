"""Typed HTML observations and document-only reasoning. No financial admission."""
from datetime import date
from decimal import Decimal
import re
from typing import Annotated, Literal, NamedTuple, Protocol

from pydantic import Field, StringConstraints

from .contracts.base import ContractError, FrozenModel, IdText, PositiveInt, ShortText
from .contracts.execution import AttemptRef, Deadline, ExecutionContext
from .contracts.identity import SourceRef
from .evidence_retrieval import bm25


MAX_HTML_BYTES = 2_000_000
MAX_HTML_REGIONS = 12_000
MAX_HTML_RESPONSE_BYTES = 8_000_000
MAX_HTML_TABLES = 512
MAX_HTML_CELLS = 64
MONTHS = ("", "January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
ReportingBoundary = Literal["corporate", "department", "trust"]


class HtmlObservationRequest(FrozenModel):
    source: SourceRef
    attempt: AttemptRef
    deadline: Deadline


class HtmlRegion(FrozenModel):
    anchor: Annotated[str, StringConstraints(min_length=1,max_length=256,pattern=r"^[A-Za-z0-9_.:-]+$")]
    hierarchy: tuple[ShortText, ...] = Field(min_length=1,max_length=4)
    tag: Literal["tr", "p", "li"]
    cells: tuple[Annotated[str, StringConstraints(max_length=16_384)], ...] = Field(min_length=1,max_length=MAX_HTML_CELLS)
    table: Annotated[PositiveInt, Field(le=MAX_HTML_TABLES)] | None
    row: Annotated[PositiveInt, Field(le=MAX_HTML_REGIONS)] | None
    spans: bool


class HtmlObservation(FrozenModel):
    request: HtmlObservationRequest
    regions: tuple[HtmlRegion, ...] = Field(max_length=MAX_HTML_REGIONS)


class HtmlObserver(Protocol):
    def observe(self, ctx: ExecutionContext, request: HtmlObservationRequest, *, cancel) -> HtmlObservation:
        """Dispatch to the configured isolated worker or raise HTML_RUNTIME_UNAVAILABLE."""
        ...


class HtmlToolStep(NamedTuple):
    targets: tuple[str, ...]
    tool: Literal["observe_html"] = "observe_html"


class HtmlToolResult(NamedTuple):
    status: str
    observation: HtmlObservation | None = None


def verify_observation(request, observation):
    report = HtmlObservation.model_validate(observation)
    if report.request != request:
        raise ContractError("HTML_OBSERVATION_STALE")
    if sum(len(text.encode("utf-8")) for region in report.regions for text in region.cells)>MAX_HTML_BYTES:
        raise ContractError("HTML_OBSERVATION_SIZE")
    anchors, table_anchors, table, last_row = {}, {}, 0, 0
    for region in report.regions:
        if anchors.setdefault(region.anchor,region.hierarchy)!=region.hierarchy:
            raise ContractError("HTML_OBSERVATION_ANCHOR_CONFLICT")
        if region.tag!="tr":
            if region.table is not None or region.row is not None or len(region.cells)!=1 or region.spans:
                raise ContractError("HTML_OBSERVATION_REGION")
            continue
        if region.table is None or region.row is None or region.table<table or region.table==table and region.row<=last_row:
            raise ContractError("HTML_OBSERVATION_TABLE_ORDER")
        if table_anchors.setdefault(region.table,region.anchor)!=region.anchor:
            raise ContractError("HTML_OBSERVATION_TABLE_SCOPE")
        table,last_row=region.table,region.row
    return report

ROWS = {
    "Operating": r"(?:cash flows?|cash (?:in|out)flow(?:/\((?:in|out)flow\))?)(?: (?:from|by))? (?:operating|operations|revenue activities)\b",
    "NetCash": r"net (?:cash (?:movement|change)|(?:movement|change) in cash)|(?:increase|decrease)(?:\s*/?\s*\(?(?:decrease|increase)\)?)? in cash|net change in cash",
    "ClosingCash": r"closing (?:cash|balance)|(?:cash (?:and cash equivalents )?|net funds )at (?:the )?end of the year",
    "CashRemittance": r"(?:cash )?remittances?|cash paid to (?:the )?consolidated fund",
    "FundNetRevenue": r"net revenue for (?:the )?consolidated fund",
    "NonCashAssetAdjustment": r"non.cash assets|(?:movement|increase|decrease) in .*receivables",
    "LiabilityAdjustment": r"(?:movement|increase|decrease)\b.{0,30}\bin liabilities",
}
QUESTIONS = {
    **ROWS,
    "Operating": ROWS["Operating"] + r"|operating cash flow|cash generated (?:by|from) operations",
    "NetCash": ROWS["NetCash"] + r"|net movement in cash",
    "FundNetRevenue": r"net revenue",
}
CAPTIONS = re.compile(r"statement of cash flows?|cash flow statement", re.I)
RECONCILIATION = re.compile(r"^(?:[a-z][.:]\s*)?reconciliation\b", re.I)
GBP_PERIOD = re.compile(r"(20\d{2})\s*(?:to|[-–/])\s*(20\d{2}|\d{2})(?:\s*\(?£[’']?000\)?)?", re.I)
GBP_THOUSAND = re.compile(r"£[’']?000")
INTEGER = re.compile(r"[0-9]{1,18}|[0-9]{1,3}(?:,[0-9]{3}){1,5}")
DATE = re.compile(r"(?:year (?:ended|ending)|at)\s+(\d{1,2})\s+([a-z]+)\s+(20\d{2})", re.I)
TRUST = re.compile(r"\btrust statement\b|\btrust account\b", re.I)
DEPARTMENT = re.compile(r"\bdepartment(?:al)?(?: accounts)?\b|\bmain accounts?\b", re.I)
ENTITY_CAPTION = re.compile(r"^(?!notes\b)(.+?)\s+trust statement$",re.I)


def scope_of(hierarchy) -> ReportingBoundary | None:
    if any(TRUST.search(title) for title in hierarchy):
        return "trust"
    if any(re.search(r"\b(?:corporate accounts|(?:consolidated|group) (?:financial statements|accounts|cash flow statement))\b",title,re.I)
           for title in hierarchy):
        return "corporate"
    if any(re.fullmatch(r"(?:the |departmental )?accounts|(?:the )?financial statements", title, re.I)
           for title in hierarchy):
        return "department"
    return None


def amount(raw):
    signed = raw.startswith("(") and raw.endswith(")") or raw.startswith(("-", "−"))
    digits = raw[1:-1] if raw.startswith("(") and raw.endswith(")") else raw[1:] if signed else raw
    if not INTEGER.fullmatch(digits):
        return None
    return Decimal(("-" if signed else "") + digits.replace(",", ""))


def columns(cells):
    if len(cells) < 3:
        return None
    matches = [GBP_PERIOD.fullmatch(cell) for cell in cells[-2:]]
    if not all(matches):
        return None
    years = [(int(match[1]), int(match[2]) if len(match[2]) == 4 else 2000 + int(match[2])) for match in matches]
    current, prior = years
    if not (current[1] == current[0]+1 and prior[1] == prior[0]+1 and current[0] == prior[1]):
        return None
    return tuple(f"{start}-{end % 100:02d}" for start,end in years), all(GBP_THOUSAND.search(cell) for cell in cells[-2:])


def source_index(regions, source_sha):
    """Preserve physical table ownership and column headers before ranking rows."""
    rows, binding = [], {}
    for index, region in enumerate(regions):
        anchor,tag,cells=region.anchor,region.tag,region.cells
        table,line,spans=region.table,region.row,region.spans
        hierarchy=region.hierarchy
        heading=hierarchy[-1]
        scope = scope_of(hierarchy)
        row = dict(id=index, snapshot=source_sha, scope=scope, heading=heading, hierarchy=hierarchy,
                   tag=tag, cells=cells, lexical=" ".join((*hierarchy, *cells)),
                   region=dict(anchor=anchor, table=table, row=line, source_sha256=source_sha))
        rows.append(row)
        if tag != "tr" or table is None or len(cells) < 3 or not scope:
            continue
        if not spans and (header := columns(cells)):
            binding[table] = (header[0], header[1], len(cells), row["region"])
            continue
        if table not in binding:
            continue
        periods, unit, width, head = binding[table]
        if not spans and len(cells)==width and all(GBP_THOUSAND.fullmatch(cell) for cell in cells[-2:]):
            binding[table] = (periods, True, width, head)
            continue
        if spans or len(cells)!=width or not unit or not cells[0]:
            continue
        label = cells[0].casefold()
        in_cash = bool(CAPTIONS.search(heading))
        purpose = "note" if in_cash and "notes to" in heading.casefold() else "statement"
        concepts = [name for name,pattern in ROWS.items() if re.search(pattern,label)]
        if (len(concepts)==1 and (in_cash or concepts[0]=="FundNetRevenue" and "statement of revenue" in heading.casefold())):
            row.update(concept=concepts[0], purpose=purpose, periods=periods, unit="GBP", scale=1000,
                       header_region=head, values=tuple(map(amount,cells[-2:])), raw=cells[-2:])
    return rows


def objective(question):
    if len(question)>500:
        return [],[],{}
    scopes = [scope for scope,pattern in (("trust",TRUST),("department",DEPARTMENT),
              ("corporate",re.compile(r"\bcorporate accounts\b|\bconsolidated (?:accounts|statements)\b",re.I)))
              if pattern.search(question)]
    matches = sorted((m.start(), concept) for concept,pattern in QUESTIONS.items() if (m:=re.search(pattern,question,re.I)))
    concepts = [concept for _,concept in matches]
    premise = {}
    for index,(start,concept) in enumerate(matches):
        stop = matches[index+1][0] if index+1<len(matches) else len(question)
        words = question[max(0,start-10):stop].casefold()
        direction = re.search(r"\b(rise|rose|higher|increase(?:d)?|fall|fell|lower|declin(?:e|ed)|decreased)\b",words)
        if direction:
            premise[concept] = -1 if direction[1] in {"fall","fell","lower","decline","declined","decreased"} else 1
    return scopes,concepts,premise


def evidence(row):
    return dict(concept=row["concept"], scope=row["scope"], label=row["cells"][0], region=row["region"],
                header_region=row["header_region"], raw=row["raw"],
                values=[str(value) if value is not None else None for value in row["values"]],
                amount_columns=(len(row["cells"])-1,len(row["cells"])), periods=row["periods"])


def change(row):
    return row["values"][0]-row["values"][1]


def aligned(row, total):
    return all(row[field] == total[field] for field in ("scope","snapshot","periods","unit","scale"))


def financial_candidate(rows, question):
    scopes, concepts, claimed = objective(question)
    result = dict(question=question, concepts=concepts, scope=scopes[0] if len(scopes)==1 else None,
                  retrieval={}, delta={}, evidence={}, status="TYPED_ABSTAIN",
                  financial_status="BLOCKED_ADMISSION_POLICY", f6_admission="NOT_RUN", financial_receipt=False)
    if not concepts:
        return dict(result, reason="UNSUPPORTED_FINANCIAL_OBJECTIVE")
    if len(scopes)!=1:
        return dict(result, status="ASK_CLARIFICATION", reason="AMBIGUOUS_REPORTING_SCOPE")
    scope, = scopes
    all_rows = [row for row in rows if row["tag"]=="tr"]
    selected = {}
    unresolved = {}
    ranked = bm25(all_rows,question)
    top = ranked[:5]
    for concept in concepts:
        options = [row for row in all_rows if row.get("concept")==concept and row["scope"]==scope
                   and (row["purpose"]=="statement" or concept=="ClosingCash")]
        result["retrieval"][concept] = dict(bm25=[dict(id=row["id"], concept=row.get("concept"),scope=row["scope"]) for row in top],
            grounded=[dict(id=row["id"],concept=row["concept"],scope=row["scope"]) for row in options],
            top_rejected=bool(top) and top[0] not in options)
        if len(options)!=1:
            unresolved[concept] = "EVIDENCE_CONFLICT" if options else "MISSING_FINANCIAL_DEPENDENCY"
            continue
        selected[concept] = options[0]
        result["evidence"][concept] = evidence(options[0])
    result["unresolved"] = unresolved
    if not selected:
        return dict(result,reason=next(iter(unresolved.values())))
    base = next(iter(selected.values()))
    if not all(aligned(row,base) for row in selected.values()):
        return dict(result, reason="CONFLICTING_FINANCIAL_CONTEXT")
    dates = {tuple(match.groups()) for row in rows if row["scope"]==scope and CAPTIONS.search(row["heading"])
             and (match:=DATE.search(row["heading"])) and base["periods"][0].endswith(match[3][-2:])}
    if len(dates)!=1:
        return dict(result, reason="PERIOD_ENDPOINT_UNRESOLVED")
    (day,month,end_year), = dates
    try:
        ends = [date(year,MONTHS.index(month.title()),int(day)).isoformat()
                for year in (int(end_year),int(end_year)-1)]
    except ValueError:
        return dict(result, reason="PERIOD_ENDPOINT_UNRESOLVED")
    entities = {match[1] for row in rows for title in row["hierarchy"] if (match:=ENTITY_CAPTION.fullmatch(title))}
    basis = [row for row in rows if row["tag"]=="p" and row["scope"]==scope
             and "Financial Reporting Manual" in row["cells"][0] and "Financial Reporting Standards" in row["cells"][0]
             and re.search(r"adapt",row["cells"][0],re.I)]
    if len(entities)!=1 or not basis:
        return dict(result, reason="REPORTING_CONTEXT_UNRESOLVED")
    entity, = entities
    result.update(context=dict(entity=entity,scope=scope,currency=base["unit"],scale=base["scale"],period_endpoints=ends,
                               basis="FReM (IFRS adapted for public sector)",basis_region=basis[0]["region"]))
    available = {}
    for concept,row in selected.items():
        if None not in row["values"]:
            available[concept] = change(row)
        elif concept=="ClosingCash" and "N/A" in row["raw"]:
            notes = [row for row in rows if row["tag"]=="p" and row["scope"]==scope
                     and "cash and cash equivalents" in row["heading"].casefold()
                     and re.search(r"(?:£nil|no cash balance remained)",row["cells"][0],re.I)]
            result["nil_note_regions"] = [note["region"] for note in notes]
            unresolved[concept] = "CLOSING_INTERPRETATION_NOT_APPROVED"
        else:
            unresolved[concept] = "UNREADABLE_SOURCE_VALUE"
    signs = {concept:(delta>0)-(delta<0) for concept,delta in available.items()}
    if not claimed:
        premise = "NOT_ASSERTED"
    elif any(name in signs and signs[name]!=sign for name,sign in claimed.items()):
        premise = "CONTRADICTED"
    else:
        premise = "SUPPORTED" if claimed.keys() <= signs.keys() else "UNRESOLVED"
    result.update(status="SOURCE_BOUND_CANDIDATE",delta={key:str(value) for key,value in available.items()},premise=premise,
                  trace=["resolve_scope_and_concepts", "reject_semantically_ineligible_rows", "verify_premise"])
    if unresolved:
        return dict(result,status="PARTIAL_ANSWER" if available else "TYPED_ABSTAIN",reason=next(iter(unresolved.values())))
    if premise!="CONTRADICTED" and re.search(r"\b(?:why|explain\w*|reconcil\w*)\b",question,re.I):
        if {"Operating","NetCash"} <= selected.keys():
            result.update(reconciliation(rows,selected))
        else:
            result.update(status="PARTIAL_ANSWER",reason="EXPLANATION_DEPENDENCY_UNRESOLVED")
    return result


def reconciliation(rows, selected):
    operating, net = selected["Operating"],selected["NetCash"]
    components = ("FundNetRevenue","NonCashAssetAdjustment","LiabilityAdjustment")
    related = [row for row in rows if row["scope"]==operating["scope"] and row["region"]["table"]
               and CAPTIONS.search(row["heading"]) and RECONCILIATION.search(row["cells"][0])]
    if len(related)!=1:
        return dict(status="PARTIAL_ANSWER",reason="RECONCILIATION_NOT_UNIQUE")
    note, = related
    block = [row for row in rows if row["region"]["table"]==note["region"]["table"] and row["id"]>note["id"]]
    totals = [row for row in block if row.get("concept")=="Operating"]
    if len(totals)!=1:
        return dict(status="PARTIAL_ANSWER",reason="RECONCILIATION_TOTAL_UNRESOLVED")
    total, = totals
    operands = [row for row in block if row["id"]<total["id"]]
    by_concept = {row.get("concept"):row for row in operands}
    outflows = [row for row in rows if row.get("concept")=="CashRemittance"
                and row["region"]["table"]==net["region"]["table"]]
    revenue = [row for row in rows if row.get("concept")=="FundNetRevenue" and row["purpose"]=="statement" and aligned(row,operating)]
    if (len(operands)!=len(components) or set(by_concept)!=set(components) or len(outflows)!=1 or len(revenue)!=1
            or not all(aligned(row,operating) and None not in row["values"] for row in (*operands,total,*outflows,*revenue))):
        return dict(status="PARTIAL_ANSWER",reason="MISSING_RECONCILIATION_DEPENDENCY")
    remittance, = outflows
    if (by_concept["FundNetRevenue"]["values"]!=revenue[0]["values"] or total["values"]!=operating["values"]
            or any(sum(row["values"][i] for row in operands)!=operating["values"][i]
                   or operating["values"][i]+remittance["values"][i]!=net["values"][i] for i in (0,1))):
        return dict(status="PARTIAL_ANSWER",reason="RECONCILIATION_DOES_NOT_CLOSE")
    contributions = {row["concept"]:change(row) for row in (*operands,remittance)}
    return dict(reconciliation=dict(kind="MATHEMATICAL_CONTRIBUTIONS", both_periods_close=True,
        region=note["region"], operating_crosscheck=evidence(total),net_revenue_crosscheck=evidence(revenue[0]),
        components=[evidence(row) for row in (*operands,remittance)],
        contributions={key:str(value) for key,value in contributions.items()},
        matches_reported_delta=sum(contributions.values())==change(net)))
