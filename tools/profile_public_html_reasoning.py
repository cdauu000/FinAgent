"""Run a bounded navigation probe on a rights-reviewed, revision-pinned public HTML report."""
from argparse import ArgumentParser
from datetime import datetime, timezone
from decimal import Context, Decimal, localcontext
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from time import perf_counter
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import urlsplit

from evidence_runs import new_run, save
from finagent.evidence_retrieval import bm25
from finagent.local_store import digest


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class FinancialHTML(HTMLParser):
    headings = {"h2", "h3", "h4", "h5"}
    inert = {"script", "style", "template", "noscript", "iframe", "object", "svg"}

    def __init__(self, *, structured=False):
        super().__init__()
        self.structured = structured
        self.section = None
        self.capture = None
        self.buffer = []
        self.rows = []
        self.heading_stack = {}
        self.parents = {}
        self.row_regions = []
        self.table_count = 0
        self.table = None
        self.table_row = 0
        self.spans = False
        self.ignored = None

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            return
        if tag in self.inert:
            self.ignored = tag
            return
        if self.structured and tag == "table":
            if self.table is not None or self.table_count >= 512:
                raise ValueError("HTML_TABLE_STRUCTURE_LIMIT")
            self.table_count += 1
            self.table = self.table_count
            self.table_row = 0
        if tag == "tr" and self.table is not None:
            self.table_row += 1
            self.spans = False
        if tag in self.headings and (anchor := dict(attrs).get("id")):
            self.section = anchor
            self.capture = tag
            self.buffer = []
        elif self.section and (tag == "tr" or self.capture is None and tag in {"p", "li"}):
            self.capture = tag
            self.buffer = []
        elif self.capture == "tr" and tag in {"td", "th"}:
            self.buffer.append("\t")
            self.spans |= any(key in {"rowspan", "colspan"} and value != "1" for key, value in attrs)

    def handle_data(self, data):
        if self.capture and not self.ignored:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = None
            return
        if tag == "table":
            self.table = None
        if tag != self.capture:
            return
        cells = tuple(" ".join(cell.split()) for cell in "".join(self.buffer).split("\t"))
        if tag in self.headings:
            self.title = cells[0]
            level=int(tag[1])
            self.heading_stack={k:v for k,v in self.heading_stack.items() if k<level}
            self.parents[self.section]=tuple(self.heading_stack.values())
            self.heading_stack[level]=self.title
        elif any(cells):
            if len(self.rows) >= 12_000 or len(cells) > 65 or any(len(cell) > 16_384 for cell in cells):
                raise ValueError("HTML_REGION_LIMIT")
            self.rows.append((self.section, self.title, tag, cells[1:] if tag == "tr" else cells))
            self.row_regions.append((self.table, self.table_row if self.table else None, self.spans))
        self.capture = None


def select_statement(rows, label):
    for item in rows:
        cells = item["cells"]
        if (item["tag"] == "tr" and cells[0].casefold() == label.casefold()
                and re.search(r"\b(?:group|consolidated)\b", item["heading"], re.I)):
            context = [row for row in item["context"] if len(row) >= 4]
            periods = next((row[-2:] for row in context if all(re.fullmatch(r"20\d\d[-–]\d\d", x) for x in row[-2:])), None)
            unit = next((row[-2:] for row in context if all(re.fullmatch(r"£[’']000", x) for x in row[-2:])), None)
            if not periods or not unit or len(cells) < 4:
                continue
            current, prior = [Decimal(value.replace(",", "")) for value in cells[-2:]]
            return dict(anchor=item["anchor"], heading=item["heading"], periods=periods,
                        unit="GBP thousand", delta=str(current-prior), row=label)
    raise ValueError("Group, endpoint, unit or exact row unavailable: " + label)


def fetch_report(url, expected, *, document_only=False, max_bytes=1_200_000):
    if urlsplit(url).netloc != "www.gov.uk" or urlsplit(url).scheme != "https":
        raise ValueError("Unreviewed origin")
    with build_opener(NoRedirect).open(Request(url, headers={"Accept": "text/html"}), timeout=12) as response:
        if response.geturl() != url or response.headers.get_content_type() != "text/html":
            raise ValueError("Unexpected origin or representation")
        raw = response.read(max_bytes+1)
    observed = digest(raw)
    if len(raw) > max_bytes or observed != expected and not document_only:
        raise ValueError(f"Body differs from reviewed revision ({len(raw)} bytes, SHA-256 {observed})")
    return parse_report(raw),observed,len(raw)


def parse_report(raw, *, structured=False):
    if len(raw) > 2_000_000:
        raise ValueError("HTML_SOURCE_LIMIT")
    html = raw.decode("utf-8")
    if ("nationalarchives.gov.uk/doc/open-government-licence/version/3" not in html
            or "This publication is licensed under the terms of the Open Government Licence v3.0" not in html):
        raise ValueError("Licence reference unavailable")
    parser = FinancialHTML(structured=structured)
    parser.feed(html)
    parser.close()
    return parser


def probe(url, expected, *, document_only=False):
    parser,observed,size=fetch_report(url,expected,document_only=document_only)
    rows = []
    context = {}
    for number, (anchor, heading, tag, cells) in enumerate(parser.rows):
        prior = context.setdefault(anchor, [])
        rows.append(dict(id=number, snapshot=observed, anchor=anchor, heading=heading, tag=tag, cells=cells,
                         context=tuple(prior[:5]), lexical=heading+" "+" ".join(cells)))
        if tag == "tr":
            prior.append(cells)

    question = "Did operating cash flow fall even though revenue rose, and what explanation does management give?"
    totals = [select_statement(bm25(rows, query)[:120], label) for query, label in (
        ("consolidated group cash flow operating activities", "Net cash inflow from operating activities"),
        ("consolidated statement comprehensive income group revenue", "Revenue"),
    )]
    notes = [row for row in rows if row["tag"] == "p" and re.search(r"\b(?:due to|because of)\b", row["cells"][0], re.I)]
    ranked = bm25(notes, "cash flow operating activities down primarily due to")[:5]
    explanation = next(row for row in ranked if re.search(r"cash flow from operating activities was down", row["cells"][0], re.I))
    directions = [Decimal(row["delta"]).compare(0) for row in totals]
    linked = directions == [-1, 1] and "cash flow" in explanation["heading"].casefold()
    basis_candidates = bm25([row for row in rows if row["tag"] == "p" and "compliance" in row["heading"].casefold()],
                            "consolidated statements UK adopted International Accounting Standards")
    basis = next(row for row in basis_candidates[:5] if "UK adopted International Accounting Standards" in row["cells"][0])
    return dict(source=url, sha256=observed, prior_sha256=expected, byte_match=observed==expected,
                bytes=size, source_persisted=False, question=question, indexed_rows=len(rows),
                attribution="Contains public sector information licensed under the Open Government Licence v3.0.",
                operations=totals, reporting_basis="UK-adopted IAS", basis_anchor=basis["anchor"],
                explanation=dict(anchor=explanation["anchor"], heading=explanation["heading"], direction_agrees=linked,
                                 shortlist=[row["anchor"] for row in ranked]),
                financial_receipt=False, financial_status="BLOCKED_ADMISSION_POLICY", ocr_calls=0)


def trust_reconciliation(url,question):
    """Locate the trust statements first, then follow their own reconciliation."""
    objective=re.search(r"\btrust statement\b.*?\bcash from revenue activities (rise|fall) despite (lower|higher) net revenue\b",
                        question,re.I)
    if objective is None:
        raise ValueError("Trust-statement objective required")
    parser,sha,size=fetch_report(url,None,document_only=True,max_bytes=2_000_000)
    rows=[]
    for number,(anchor,heading,tag,cells) in enumerate(parser.rows):
        parent=parser.parents[anchor]
        if not any("trust statement" in title.casefold() for title in parent):
            continue
        rows.append(dict(id=number,snapshot=sha,anchor=anchor,heading=heading,tag=tag,cells=cells,
                         lexical=heading+" "+" ".join(cells)))

    def exact_value(row):
        literals=row["cells"][-2:]
        if any(re.fullmatch(r"(?:-?\d[\d,]*|\(\d[\d,]*\))",value) is None for value in literals):
            raise ValueError("Unrecognized financial signs or values")
        return tuple(Decimal(value.replace(",","").replace("(","-").removesuffix(")")) for value in literals)

    def pick(query,statement,label):
        matches=[row for row in bm25(rows,query) if row["tag"]=="tr" and row["cells"][0].casefold()==label
                 and statement in row["heading"].casefold()]
        if not matches:
            raise ValueError("Missing trust-statement dependency: "+label)
        first=matches[0]
        headings=[row["cells"][-2:] for row in rows if row["anchor"]==first["anchor"] and row["id"]<first["id"]
                  and len(row["cells"])>=4 and all(re.fullmatch(r"20\d\d/\d\d £[’']000",x) for x in row["cells"][-2:])]
        if len(headings)!=1:
            raise ValueError("Financial column ownership ambiguous")
        return first,tuple(x.split()[0] for x in headings[0]),exact_value(first)

    cash,periods,cash_values=pick("cash flow from revenue activities","statement of cash flows","net cash flow from revenue activities")
    revenue,revenue_periods,revenue_values=pick("net revenue consolidated fund","statement of revenue","net revenue for the consolidated fund")
    if periods!=revenue_periods:
        raise ValueError("Trust statement windows differ")
    movements=tuple((values[0]>values[1])-(values[0]<values[1]) for values in (cash_values,revenue_values))
    requested=tuple({"rise":1,"fall":-1,"lower":-1,"higher":1}[part.casefold()] for part in objective.groups())
    premise=movements==requested
    trace=[dict(operation="verify_premise_against_tables",cash=cash["id"],revenue=revenue["id"],
                requested=requested,observed=movements,supported=premise)]
    reconciliation=None
    if premise:
        local=[row for row in rows if row["anchor"]==cash["anchor"] and row["id"]>cash["id"]]
        note=next(row for row in bm25(local,"reconciliation net cash flow movement") if re.search(
            r"^[A-Z]\. Reconciliation\b",row["cells"][0],re.I))
        ending=next(row for row in local if row["id"]>note["id"] and row["cells"][0]==cash["cells"][0])
        components=[row for row in local if note["id"]<row["id"]<ending["id"]]
        operands=[exact_value(row) for row in components]
        if len(operands)<2 or operands[0]!=revenue_values or tuple(map(sum,zip(*operands)))!=cash_values or exact_value(ending)!=cash_values:
            raise ValueError("Reconciliation does not close against both source statements")
        reconciliation=dict(anchor=note["anchor"],row=note["id"],components=[row["cells"][0] for row in components],
                            contribution_deltas=[str(a-b) for a,b in operands],sum_verified=True)
        trace.append(dict(operation="resolve_reconciliation_from_verified_premise",anchor=note["anchor"],row=note["id"]))
    basis=next(row for row in bm25(rows,"Trust Statement Financial Reporting Manual International Accounting Standard") if
               row["tag"]=="p" and "Financial Reporting Manual (FReM)" in row["cells"][0])
    return dict(source=url,sha256=sha,bytes=size,attribution="Contains public sector information licensed under the Open Government Licence v3.0.",
        question=question,periods=periods,scope="trust statement",unit="GBP thousand",basis_anchor=basis["anchor"],
        cash_anchor=cash["anchor"],revenue_anchor=revenue["anchor"],premise=premise,reconciliation=reconciliation,trace=trace,
        usable_as_financial_candidate=True,financial_receipt=False,financial_status="BLOCKED_ADMISSION_POLICY",ocr_calls=0,source_persisted=False)


def cash_probe(raw, url, expected, questions):
    from html_cash_reasoning import financial_candidate, source_index

    origin = urlsplit(url)
    if origin.scheme != "https" or origin.netloc != "www.gov.uk" or origin.query or origin.fragment:
        raise ValueError("HTML_ORIGIN_NOT_REVIEWED")
    start = perf_counter()
    sha = digest(raw)
    if sha != expected:
        raise ValueError("HTML_SOURCE_PIN_MISMATCH")
    if not 0 < len(questions) <= 32 or any(not isinstance(q,str) or not 0 < len(q) <= 500 for q in questions):
        raise ValueError("HTML_QUESTION_LIMIT")
    rows = source_index(parse_report(raw,structured=True),sha)
    indexed_at = perf_counter()
    with localcontext(Context(prec=24)):
        answers = [financial_candidate(rows,question) for question in questions]
    return dict(source=url, sha256=sha, bytes=len(raw), parsed_at_utc=datetime.now(timezone.utc).isoformat(),
                source_persisted=False, indexed_regions=len(rows), parse_index_ms=(indexed_at-start)*1000,
                reasoning_ms=(perf_counter()-indexed_at)*1000, financial_admission=False, ocr_calls=0,
                attribution="Contains public sector information licensed under the Open Government Licence v3.0.",
                answers=answers)


if __name__ == "__main__":
    arguments = ArgumentParser(description=__doc__)
    arguments.add_argument("url")
    arguments.add_argument("sha256",nargs="?")
    arguments.add_argument("--document-only", action="store_true")
    modes = arguments.add_mutually_exclusive_group()
    modes.add_argument("--trust-question")
    modes.add_argument("--cash-questions",type=Path,help="JSON list of questions; exact HTML received on stdin")
    args = arguments.parse_args()
    if args.cash_questions:
        if args.document_only or not args.sha256:
            arguments.error("Cash probe needs an exact SHA-256 and receives source bytes only on stdin")
        with args.cash_questions.open("rb") as handle:
            questions = json.loads(handle.read(32_769))
        if not isinstance(questions,list):
            arguments.error("Expected a list of financial questions")
        result = cash_probe(sys.stdin.buffer.read(2_000_001),args.url,args.sha256,questions)
    else:
        result = trust_reconciliation(args.url,args.trust_question) if args.trust_question else probe(
            args.url,args.sha256,document_only=args.document_only)
    run = new_run(Path(__file__).resolve().parents[1], "m7")
    save(run, "PUBLIC_HTML_REASONING.json", result)
    print(run.name)
