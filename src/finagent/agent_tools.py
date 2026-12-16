"""Finite local tool inventory and exact-context calls to M3/M4."""
import re
import unicodedata
from typing import NamedTuple

from .contracts.agent import PlanStep, ToolName
from .contracts.analytics import Availability, PublicDevAvailability, Requirement
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .financial_analysis import MARGIN_CONTRIBUTIONS,PERIOD_COMPARISONS,assessment,compare_b02,comparison_concepts,piotroski,trend
from .financial_kernel import FLOW,REGISTRY,SELECTORS,calculate,operands,DEFINITIONS_SHA256
from .html_observation import HtmlToolResult, MAX_HTML_BYTES, verify_observation
from .manifest import eligible_availability,pin_manifest
from .statements import fingerprint
from .table_structure import folded


class ToolResult(NamedTuple):
    tool: ToolName
    status: str
    rows: tuple[dict,...] = ()


class IntentSubgoal(NamedTuple):
    clause: int
    text: str
    actions: tuple[tuple[str,str],...]


class ToolSpec(NamedTuple):
    name: ToolName
    evidence: str
    enabled: bool = True
    permission: str = "read"
    effect: str = "read_only"
    version: str = "1.0.0"
    purpose: tuple[str,...] = ("interactive","official")
    logical_cost: int = 1
    role: str = "current_grant"
    input_type: type = PlanStep
    output_type: type = ToolResult
    unavailable: str = "TOOL_UNAVAILABLE"


TOOLS={t.name:t for t in (
    ToolSpec("list_documents","document_metadata"),ToolSpec("get_document_status","document_metadata"),
    ToolSpec("list_periods","snapshot_availability"),ToolSpec("get_statement","admitted_fact"),
    ToolSpec("get_note_table","note_table",False),ToolSpec("search_evidence","admitted_fact"),
    ToolSpec("get_validation_report","validation_status",permission="review"),
    ToolSpec("compute_ratios","calculation"),ToolSpec("compute_trend","comparison"),
    ToolSpec("compute_piotroski","component_status"),ToolSpec("compare_periods","comparison"),
    ToolSpec("get_industry_context","industry_context",False),
    ToolSpec("assess_health","policy_status"),ToolSpec("request_review","review_receipt",False,"review","write"),
    ToolSpec("explain_ratio","registry_definition"),ToolSpec("export_result","verified_export",False,"export","write"),
)}


RATIO_ALIASES={"biên lợi nhuận gộp":"gross_margin","tỷ lệ nợ":"debt_ratio",
               "biên lợi nhuận ròng":"net_margin","tỷ suất lợi nhuận sau thuế":"net_margin",
               "hệ số thanh toán hiện hành":"current_ratio","tỷ số thanh toán hiện hành":"current_ratio",
               "tỷ lệ thanh toán hiện hành":"current_ratio","vòng quay tài sản":"asset_turnover"}
PREFIX={
    "ratio":"compute_ratios","tính":"compute_ratios","fact":"get_statement","số liệu":"get_statement",
    "evidence":"search_evidence","bằng chứng":"search_evidence","explain":"explain_ratio",
    "giải thích":"explain_ratio","trend":"compute_trend","xu hướng":"compute_trend","compare":"compare_periods",
    "so sánh":"compare_periods","verify":"verify","kiểm chứng":"verify","negative":"negative","âm":"negative",
}
COMMANDS={"assessment":"assess_health","đánh giá":"assess_health","piotroski":"compute_piotroski",
          "validation":"get_validation_report","kiểm tra đối soát":"get_validation_report",
          "periods":"list_periods","list documents":"list_documents","document status":"get_document_status",
          "note table":"get_note_table","industry context":"get_industry_context","request review":"request_review",
          "export":"export_result"}
FACT_CONCEPTS=set(SELECTORS)|{"Sales","Returns","OperatingProfit"}
FACTS={k.casefold():k for k in SELECTORS}
FACTS.update({"tổng tài sản":"Assets","doanh thu thuần":"Revenue","tiền":"Cash","operatingprofit":"OperatingProfit"})
FLOW_FACT_ALIASES={"sales":"Sales","returns":"Returns","doanh thu bán hàng":"Sales","các khoản giảm trừ doanh thu":"Returns",
                   "giảm trừ doanh thu":"Returns","giá vốn":"Cost","giá vốn hàng bán":"Cost","lợi nhuận gộp":"Gross",
                   "lợi nhuận sau thuế":"NetProfit","net profit":"NetProfit","lợi nhuận trước thuế":"Pretax",
                   "pretax profit":"Pretax","lợi nhuận hoạt động":"OperatingProfit","operating profit":"OperatingProfit",
                   "operating cash flow":"Operating","dòng tiền hoạt động kinh doanh":"Operating"}
CASH_EQUIVALENTS=("tiền và tương đương tiền","tiền và các khoản tương đương tiền","cash and cash equivalents")
FACTS.update(dict.fromkeys(CASH_EQUIVALENTS,"Cash"))
LOCAL_FACTS={label:concept for label,concept in FACTS.items() if label!="tiền"} | {
    "operating cash flow":"Operating",
    "lưu chuyển tiền thuần từ hoạt động kinh doanh":"Operating",
}
CLAUSE_TOKENS=re.compile(
    r"\b(?:"+"|".join(re.escape(phrase) for phrase in (*CASH_EQUIVALENTS,*(folded(p).lower() for p in CASH_EQUIVALENTS)))+
    r"|(?:đầu|dau) (?:năm|nam|kỳ|ky) (?:và|va) (?:(?:số dư|so du) )?(?:cuối|cuoi) (?:năm|nam|kỳ|ky)"
    r"|(?:bắt đầu|bat dau) (?:và|va) (?:kết thúc|ket thuc)|(?:starts?|begins?) and ends?)\b"
    r"|(?P<separator>,|\s+(?:and|và|va)\s+)"
)

# This menu offers existing read-only tools to the model when a multipart request has no lexical match.
MULTIPART_ACTIONS = {
    "get_statement":("Assets","Cash","Revenue"),
    "search_evidence":("Revenue",),
    "compute_ratios":("current_ratio","debt_ratio","gross_margin"),
    "compute_trend":("debt_ratio","gross_margin"),
}


def local_intent_actions(question,*,preceding_assets=False):
    def mentions(clause,aliases):
        return [(target,*match.span()) for label,target in aliases.items()
                for match in re.finditer(r"(?<!\w)"+re.escape(folded(label))+r"(?!\w)",clause)]

    ratio_aliases={name.replace("_"," "):name for name,variant in REGISTRY if variant=="default"}
    actions={tool:set() for tool in ("get_statement","search_evidence","compute_ratios","compute_trend")}
    for clause in map(folded,intent_clauses(question)):
        if re.search(r"\b(?:THUYET MINH|GIAI TRINH)\b",clause):
            continue
        evidence_requested=bool(re.search(r"\b(?:BANG CHUNG|DAN CHUNG|TRICH DAN|NGUON|EVIDENCE)\b"
                                         r"|\bCO SO\b.*\bO DAU\b",clause))
        trend_requested=bool(re.search(r"\b(?:XU HUONG|BIEN DONG|SO SANH|TREND|COMPARE)\b",clause)
            or (re.search(r"\b(?:THAY DOI|TANG|GIAM)\b",clause)
                and re.search(r"\b(?:QUA|GIUA|SO VOI|THEO)\b.*\b(?:KY|NAM|QUY)\b",clause)))
        metric_mentions=mentions(clause,ratio_aliases | RATIO_ALIASES | {
            "tỷ suất lợi nhuận gộp":"gross_margin","tỷ suất lãi gộp":"gross_margin"})
        ratios={target for target,_,_ in metric_mentions}
        fact_mentions=mentions(clause,LOCAL_FACTS)
        occurrences=[(target,start,end) for target,start,end in fact_mentions
                     if not any(a<=start and end<=b for _,a,b in metric_mentions)
                     and not any(a<=start and end<=b and (a<start or end<b) for _,a,b in fact_mentions)]
        facts={target for target,_,_ in occurrences}
        if not evidence_requested and re.search(r"\b(?:GROWTH|TANG TRUONG)\b",clause) and facts=={"Revenue"}:
            # A reported revenue amount cannot answer a revenue-growth request.
            facts.clear()
        debt_share=re.search(r"\bNO(?: PHAI TRA)? CHIEM (?:BAO NHIEU PHAN(?: TRAM)?|TY TRONG BAO NHIEU)"
                             r"\b.*\bTONG TAI SAN\b",clause)
        if debt_share and not evidence_requested:
            ratios.add("debt_ratio")
            facts.difference_update(("Assets","Debt"))
        if re.search(r"\b(?:WHAT|WHICH) (?:PROPORTION|SHARE|PERCENTAGE|FRACTION)\b.*\bFINANCED BY DEBT\b",clause):
            if not evidence_requested and (preceding_assets or "Assets" in facts):
                ratios.add("debt_ratio")
            facts.difference_update(("Assets","Debt"))
        if (not evidence_requested and not trend_requested and len(ratios)==1
                and (separator:=re.search(r"\s+(?:TREN|OVER|DIVIDED BY)\s+",clause))):
            definition=REGISTRY[(next(iter(ratios)),"default")]
            denominator_only={target for target,start,_ in occurrences if start>=separator.end()}-{
                target for target,_,end in occurrences if end<=separator.start()}
            facts-=denominator_only & set(definition.denominator)
        actions["search_evidence" if evidence_requested else "get_statement"].update(facts)
        preceding_assets=not evidence_requested and not ratios and facts=={"Assets"}
        actions["compute_trend" if trend_requested else "compute_ratios"].update(
            ratios)
    return {tool:tuple(sorted(targets)) for tool,targets in actions.items()}


def explicit_single_action(question,actions):
    text=folded(question)
    eligible=tuple((tool,target) for tool,targets in actions.items() for target in targets)
    if (len(eligible)!=1 or re.search(r"\bđừng\b",question.casefold())
            or re.search(r"\b(?:DUNG (?:TINH|HOI|NEU|CHO BIET|CHO TOI|DAN NGUON)|KHONG (?:CAN|TINH|HOI|CHO BIET|DAN NGUON)|"
                                    r"DO NOT|DON['’]T)\b",text)
            or not re.search(r"\b(?:CHO (?:BIET|TOI)|XIN|BAO NHIEU|TINH|DAN NGUON|DAN CHUNG|TRICH DAN|BANG CHUNG|SO LIEU|"
                             r"PLEASE|PROVIDE|COMPUTE|CALCULATE|WHAT|GIVE ME|SHOW|CITE|HOW (?:MUCH|LARGE))\b",text)):
        return ()
    return eligible


def intent_clauses(question):
    normalized=unicodedata.normalize("NFC",question.casefold()).strip().rstrip("?.!")
    clauses=[]
    start=0
    for token in CLAUSE_TOKENS.finditer(normalized):
        if token.lastgroup=="separator":
            clauses.append(normalized[start:token.start()])
            start=token.end()
    clauses.append(normalized[start:])
    return [clause for clause in clauses if clause.strip()] or [""]


def explicit_multipart_actions(question):
    clauses=intent_clauses(question)
    if not 2<=len(clauses)<=4:
        return ()
    choices=[]
    for clause,task,goal in zip(clauses,intent(question),intent_subgoals(question),strict=True):
        if task[0] in MULTIPART_ACTIONS:
            choices.append((task,))
        else:
            choices.append(explicit_single_action(clause,{tool:(target,) for tool,target in goal.actions})
                           if len(goal.actions)==1 else ())
    if any(len(choice)!=1 for choice in choices):
        return ()
    actions=tuple(choice[0] for choice in choices)
    return actions if len(set(actions))==len(actions) else ()


def intent(question):
    clauses=intent_clauses(question)
    if len(clauses)>8:
        raise ContractError("INTENT_LIMIT")
    for clause in clauses:
        part=clause.strip()
        if part in COMMANDS:
            yield COMMANDS[part],COMMANDS[part]
            continue
        if re.fullmatch(r"(?:WHAT (?:WAS|IS) THE GROWTH IN REVENUE|(?:COMPARE |SHOW |CALCULATE )?REVENUE GROWTH|"
                        r"(?:TINH |CHO BIET )?TANG TRUONG DOANH THU(?: THUAN)?)",folded(part)):
            yield "compute_trend","Revenue"
            continue
        prefix,target=next(((p,part[len(p)+1:]) for p in PREFIX if part.startswith(p+" ")),("",part))
        ratio=RATIO_ALIASES.get(target,target.replace(" ","_"))
        fact=FACTS.get(target) or FLOW_FACT_ALIASES.get(target)
        comparison=next((name for name in PERIOD_COMPARISONS if name.casefold()==target),None) or fact
        if prefix and PREFIX[prefix]=="compare_periods" and comparison in PERIOD_COMPARISONS:
            yield "compare_periods",comparison
            continue
        if (ratio,"default") in REGISTRY:
            if not prefix or PREFIX[prefix] in ("compute_ratios","compute_trend","compare_periods","explain_ratio","verify"):
                yield PREFIX.get(prefix,"compute_ratios"),ratio
                continue
        if fact and prefix and PREFIX[prefix] in ("get_statement","search_evidence","verify","negative"):
            yield PREFIX[prefix],fact
        else:
            yield "unsupported","unsupported"


def b02_comparison_intent(question):
    """Resolve change questions without substituting quoted values or a causal claim."""
    label = folded(question)
    if (not re.search(r"\b(?:TANG TRUONG|BIEN DONG|THAY DOI|DIEM PHAN TRAM|CAI THIEN)\b",label)
            or re.search(r"\b(?:TAI SAO|VI SAO|NGUYEN NHAN|KHONG CAN|DUNG TINH|KHONG TINH)\b",label)):
        return (),()
    years = tuple(int(year) for year in re.findall(r"\bFY\s*((?:19|20)\d{2})\b",label))
    aliases = ("BIEN LOI NHUAN GOP","TY SUAT LOI NHUAN GOP","BIEN LOI NHUAN")
    margin = any(re.search(r"\b"+alias+r"\b",label) for alias in aliases)
    for alias in aliases:
        label = re.sub(r"\b"+alias+r"\b","",label)
    targets = [target for phrase,target in (("DOANH THU","Revenue"),("LOI NHUAN GOP","Gross"),("GIA VON","Cost"))
               if re.search(r"\b"+phrase+r"\b",label)]
    if margin:
        targets.append("gross_margin")
    for alias,target in FLOW_FACT_ALIASES.items():
        if target in PERIOD_COMPARISONS and re.search(r"\b"+re.escape(folded(alias))+r"\b",label) and target not in targets:
            targets.append(target)
    return tuple(("compare_periods",target) for target in targets),years


def causal_aliases():
    ratios={folded(name.replace("_"," ")):name for name,variant in REGISTRY if variant=="default"}
    ratios.update({folded(alias):name for alias,name in RATIO_ALIASES.items()})
    ratios.update(dict.fromkeys(("BIEN LOI NHUAN GOP","TY SUAT LOI NHUAN GOP","BIEN LAI GOP"),"gross_margin"))
    ratios["HE SO KHA NANG THANH TOAN LAI VAY"]="interest_coverage"
    facts={folded(alias):concept for alias,concept in (LOCAL_FACTS|FLOW_FACT_ALIASES).items()}
    facts.update({"DOANH THU":"Revenue","NO PHAI TRA":"Debt","DONG TIEN HOAT DONG KINH DOANH":"Operating",
                  "TIEN CUOI KY":"Cash","CHI PHI TAI CHINH":"FinancialCost","FINANCIAL COST":"FinancialCost",
                  "HANG TON KHO":"Inventory","CAC KHOAN PHAI THU":"TotalReceivables"})
    return ratios,facts


def narrative_topics(topic):
    ratios,facts=causal_aliases()
    labels=ratios|facts
    concept=labels.get(topic)
    return tuple(sorted(label for label,name in labels.items() if concept==name and label!=topic))


def causal_financial_dependencies(topic):
    """Resolve the requested measure to the existing Kernel's actual inputs."""
    ratios,facts=causal_aliases()
    if topic in ratios:
        target=ratios[topic]
        spec=REGISTRY[(target,"default")]
        concepts=tuple(dict.fromkeys(term.lstrip("-").split("@")[0] for term in spec.numerator+spec.denominator))
        return "compute_trend",target,concepts
    if topic in facts:
        target=facts[topic]
        tool="compare_periods" if target in PERIOD_COMPARISONS else "get_statement"
        return tool,target,(target,)
    return None,None,()


FLOW_MONTHS={name:number for number,name in enumerate(
    ("MOT","HAI","BA","BON","NAM","SAU","BAY","TAM","CHIN","MUOI","MUOI MOT","MUOI HAI"),1)}
FLOW_DURATION=re.compile(r"(?<!NGAY )\b(?P<months>1[0-2]|0?[1-9]|"+"|".join(FLOW_MONTHS)+
                         r") THANG(?: (?:NAM )?(?P<year>(?:19|20)\d{2}))?\b")


def financial_change_objectives(question):
    """Resolve comparison clauses without treating the user's direction as evidence."""
    return financial_change_plan(question)[0]


def financial_change_plan(question):
    label=folded(question)
    if re.search(r"\bTHANH PHAN TOAN HOC\b",label) and "BIEN LOI NHUAN GOP" in label:
        return tuple(("compare_periods",target,None,None) for target in ("gross_margin",*MARGIN_CONTRIBUTIONS)),()
    pieces=re.split(r"\s+(?:NHUNG|TRONG KHI|CO DI KEM|CON)\s+",label)
    if len(pieces)>3:
        return (),()
    aliases=("DONG TIEN HOAT DONG KINH DOANH","LUU CHUYEN TIEN THUAN TU HOAT DONG KINH DOANH",
             "BIEN LOI NHUAN GOP","BIEN LOI NHUAN RONG","HE SO THANH TOAN HIEN HANH",
             "TY LE NO","LOI NHUAN SAU THUE","LOI NHUAN TRUOC THUE","LOI NHUAN HOAT DONG","LOI NHUAN GOP",
             "DOANH THU THUAN","DOANH THU","GIA VON","CHI PHI TAI CHINH","HANG TON KHO",
             "CAC KHOAN PHAI THU","HE SO KHA NANG THANH TOAN LAI VAY")
    objectives=[]
    unresolved=[]
    for index,piece in enumerate(pieces,1):
        matches=[]
        for topic in aliases:
            match=re.search(r"\b"+topic+r"\b",piece)
            if match:
                matches.append((match.start(),-len(topic),topic,match.end()))
        if not matches:
            unresolved.append(index)
            continue
        start,_,topic,end=min(matches)
        tool,target,_=causal_financial_dependencies(topic)
        suffix=piece[end:]
        duration=FLOW_DURATION.match(suffix.lstrip())
        if duration:
            suffix=suffix.lstrip()[duration.end():]
        direction=re.match(r"\s+(TANG|GIAM|SUY GIAM|CAI THIEN)\b",suffix)
        prefix_direction=re.search(r"\b(TANG TRUONG|SUY GIAM|CAI THIEN)\b",piece[:start])
        asserted=direction[1] if direction else prefix_direction[1] if prefix_direction else None
        expected={"SUY GIAM":"GIAM","CAI THIEN":"TANG","TANG TRUONG":"TANG"}.get(asserted,asserted)
        objective=(tool,target,topic,expected)
        if tool not in ("compute_trend","compare_periods") or any(o[1]==target for o in objectives):
            return (),()
        objectives.append(objective)
    return tuple(objectives),tuple(unresolved)


def intent_subgoals(question):
    goals=[]
    preceding_assets=False
    for number,(clause,task) in enumerate(zip(intent_clauses(question),intent(question),strict=True),1):
        choices=(task,) if task[0]!="unsupported" else tuple((tool,target)
            for tool,targets in local_intent_actions(clause,preceding_assets=preceding_assets).items() for target in targets)
        goals.append(IntentSubgoal(number,clause,choices))
        preceding_assets=choices==(("get_statement","Assets"),)
    return tuple(goals)


def clause_objectives(question):
    return tuple((goal.text,goal.actions) for goal in intent_subgoals(question))


def uncovered_clauses(question, selected):
    selected=set(selected)-{("unsupported","unsupported")}
    comparisons,_ = b02_comparison_intent(question)
    missing = []
    for goal in intent_subgoals(question):
        if goal.actions and set(goal.actions)<=selected:
            continue
        if comparisons:
            comparison,_ = b02_comparison_intent(goal.text)
            if not comparison and re.fullmatch(r"(?:DOANH THU(?: THUAN)?|LOI NHUAN GOP|GIA VON(?: HANG BAN)?)",
                                               folded(goal.text)):
                comparison,_ = b02_comparison_intent(goal.text+" biến động")
            if comparison and set(comparison)<=selected and {
                    target for _,target in goal.actions}<={target for _,target in comparison}:
                continue
        missing.append(goal.clause)
    return tuple(missing)


def complete_grounded_clauses(question, selected):
    missing=tuple(objectives[0] for clause,objectives in clause_objectives(question)
                  if len(objectives)==1 and objectives[0] not in selected
                  and explicit_single_action(clause,{objectives[0][0]:(objectives[0][1],)})==objectives)
    return tuple(dict.fromkeys((*selected,*missing)))


def period_for(target,periods):
    if (target,"default") in REGISTRY:
        spec=REGISTRY[(target,"default")]
        kind="flow" if any(t in FLOW for t in spec.numerator+spec.denominator) else "stock"
    else:
        kind="flow" if target in FLOW or target in MARGIN_CONTRIBUTIONS else "stock"
    candidates=tuple(p for p in periods if p.kind==kind)
    return candidates


def requirements(tool,target,selection):
    if selection is None:
        return ()
    periods=period_for(target,selection.periods)
    if tool in ("get_statement","search_evidence","verify","negative") and target in FACT_CONCEPTS:
        if len(periods)==1:
            return (Requirement(concept=target,period=periods[0]),)
    elif tool in ("compute_ratios","verify") and len(periods)==1:
        return tuple(operands(target,"default",periods[0]))
    elif tool in ("compare_periods","compute_trend") and len(periods)>=2:
        if tool=="compare_periods" and target in PERIOD_COMPARISONS:
            return tuple(Requirement(concept=concept,period=p) for p in periods
                         for concept in comparison_concepts(target)) if len(periods)==2 else ()
        if target=="Revenue":
            return tuple(Requirement(concept=target,period=p) for p in periods) if len(periods)==2 else ()
        return tuple(r for p in periods for r in operands(target,"default",p))
    elif tool=="compute_piotroski":
        selected=tuple(p for p in selection.periods if p.kind=="flow")
        if len(selected)==2:
            from .contracts.context import StockPeriod
            flows=tuple(Requirement(concept=c,period=p) for p in selected for c in ("Operating","NetProfit"))
            return flows+tuple(r for p in selected for ratio in ("gross_margin","asset_turnover") for r in operands(ratio,"default",p))+tuple(
                r for p in selected for r in operands("current_ratio","default",StockPeriod(as_of=p.end,fiscal_year=p.end.year)))
    return ()


READ_ANSWER_TOOLS={"get_statement":"fact","search_evidence":"evidence","compute_ratios":"ratio",
                   "compute_trend":"trend","compare_periods":"compare"}


def answer_objectives(request,*,reasoning=False):
    """Resolve independently of the proposed tool calls."""
    text=folded(request.question)
    selected=request.selection
    year_pattern=(r"\b(?:FY\s*|NAM\s+)?((?:19|20)\d{2})\b" if reasoning
                  else r"\b(?:FY\s*|NAM\s+)((?:19|20)\d{2})\b")
    years={int(year) for year in re.findall(year_pattern,text)}
    durations=tuple(FLOW_DURATION.finditer(text))
    duration_years={int(match["year"]) for match in durations if match["year"]}
    years.update(duration_years)
    month_counts={int(raw) if raw.isdecimal() else FLOW_MONTHS[raw] for raw in (m["months"] for m in durations)}
    if selected is None or not (selected.entity and selected.scope and selected.cutoff and selected.periods):
        return (),(),"SELECT_ENTITY_SCOPE_PERIOD_CUTOFF"
    if years and not years<=set(p.fiscal_year for p in selected.periods):
        return (),(),"QUESTION_PERIOD_MISMATCH"
    if re.search(r"\b(?:CHUA (?:CHON|RO|BIET) KY|CHUA RO CHI TIEU|UNSPECIFIED PERIOD)\b",text):
        return (),(),"QUESTION_OBJECTIVE_AMBIGUOUS"

    def flow_months(period):
        if period.kind!="flow":
            return None
        if period.months is not None:
            return period.months
        if period.start.year==period.end.year and (period.start.month,period.start.day)==(1,1) and (
                period.end.month,period.end.day)==(12,31):
            return 12
        return None

    def matches_periods(tasks):
        for tool,target in tasks:
            periods=period_for(target,selected.periods)
            if years and not years<={p.fiscal_year for p in periods}:
                return False
            if month_counts and (len(month_counts)!=1 or not periods or any(flow_months(p) not in month_counts
                                                                           for p in periods)):
                return False
            if tool in ("compare_periods","compute_trend") and len(duration_years)==1 and (
                    len(periods)<2 or max(p.fiscal_year for p in periods) not in duration_years):
                return False
        return True

    if reasoning:
        objectives,unresolved=financial_change_plan(request.question)
        tasks=tuple((tool,target) for tool,target,_,_ in objectives)
        if not matches_periods(tasks):
            return (),(),"QUESTION_PERIOD_MISMATCH"
        return tasks,unresolved,None if tasks else "QUESTION_OBJECTIVE_AMBIGUOUS"
    known=[]
    unresolved=[]
    for goal in intent_subgoals(request.question):
        candidates=tuple((tool,target) for tool,target in goal.actions if tool in READ_ANSWER_TOOLS)
        comparisons,_=b02_comparison_intent(goal.text)
        if comparisons:
            known.extend(comparisons)
            if {target for _,target in candidates}-{target for _,target in comparisons}:
                unresolved.append(goal.clause)
        elif len(candidates)==1:
            known.extend(candidates)
        else:
            unresolved.append(goal.clause)
    tasks=tuple(dict.fromkeys(known))
    if not matches_periods(tasks):
        return (),(),"QUESTION_PERIOD_MISMATCH"
    return tasks,tuple(unresolved),None if tasks else "QUESTION_OBJECTIVE_AMBIGUOUS"


def check_answer_plan(request,steps,*,reasoning=False):
    wanted,unresolved,blocked=answer_objectives(request,reasoning=reasoning)
    accepted={}
    for step in steps:
        step=PlanStep.model_validate(step)
        if (blocked or step.tool not in READ_ANSWER_TOOLS or not TOOLS[step.tool].enabled
                or len(step.targets)!=1 or step.optional or step.depends_on):
            raise ContractError("QUESTION_PLAN_UNRELATED")
        target,=step.targets
        matches=[(tool,target) for tool,name in wanted if name==target and (tool==step.tool
            or {tool,step.tool}=={"get_statement","search_evidence"} and tool=="get_statement"
            or tool=="compute_trend" and step.tool=="compare_periods" and (
                (target,"default") in REGISTRY or target=="Revenue"))]
        if len(matches)!=1 or matches[0] in accepted:
            raise ContractError("QUESTION_PLAN_UNRELATED")
        canonical,=matches
        needed=requirements(*canonical,request.selection)
        actual=requirements(step.tool,target,request.selection)
        if not needed or set(needed)!=set(actual) or set(step.essential)!=set(needed) or len(step.essential)!=len(needed):
            raise ContractError("QUESTION_PLAN_DEPENDENCIES")
        accepted[canonical]=(step.tool,target)
    return wanted,unresolved,blocked,accepted


def calculation_request(request,actions):
    question=", ".join(f"{READ_ANSWER_TOOLS[tool]} {target}" for tool,target in actions)
    return request.model_copy(update={"question":question})


class ToolRegistry:
    def __init__(self,store,index,*,html_observer=None,html_authorizer=None):
        self.store=store
        self.index=index
        self.html_observer=html_observer
        self.html_authorizer=html_authorizer

    def authorize_html(self,ctx,source):
        if ctx.source_tier!="public" or source.tenant_id!=ctx.tenant_id:
            raise ContractError("HTML_OBSERVATION_SCOPE")
        for operation in ("read","observe-html"):
            require_current_authorization(ctx,source.source_id.root,operation,self.html_authorizer)

    def observe_html(self,ctx,request,*,cancel):
        if self.html_observer is None or self.html_authorizer is None:
            return HtmlToolResult("RUNTIME_UNAVAILABLE")
        self.authorize_html(ctx,request.source)
        ctx.deadline.require_child(request.deadline)
        if (request.source.byte_length>MAX_HTML_BYTES or request.attempt.source_revision!=request.source.revision_id
                or request.attempt.owner_id!=ctx.principal_id.root):
            raise ContractError("HTML_OBSERVATION_SCOPE")
        try:
            response=self.html_observer.observe(ctx,request,cancel=cancel)
        except ContractError as error:
            if error.code=="HTML_RUNTIME_UNAVAILABLE":
                return HtmlToolResult("RUNTIME_UNAVAILABLE")
            raise
        self.authorize_html(ctx,request.source)
        return HtmlToolResult("OK",verify_observation(request,response))

    def recover_native(self,ctx,port,manifest,ledger):
        """Broker a first F.6 publication for one server-bound synthetic parent."""
        if port.store is not self.store or self.index.store is not self.store or not port.applies(manifest):
            raise ContractError("RECOVERY_SCOPE")
        parent=port.parent
        request="native-recovery-"+fingerprint([parent.job_id,parent.result_sha256])
        port.check_parent(ctx,ledger)
        with self.store.transaction() as db:
            head=self.store.head(db,parent.source)
        observations=[]
        if head is not None:
            self.store.authorize(ctx,parent.source,"publish")
            self.store.authorize(ctx,parent.source,"consume")
            if head["rev"]!=1 or head["removed"] or head["request"]!=request:
                raise ContractError("STALE_FINANCIAL_REVISION")
            ref=self.store.snapshot_ref(parent.source,1,head["pin"])
        else:
            observations=port.observe(ctx,manifest,ledger)
            self.store.authorize(ctx,parent.source,"publish")
            self.store.authorize(ctx,parent.source,"consume")
            if not observations:
                return None
            ledger.debit("physical")
            ledger.debit("total")
            # F.6 re-reads the committed job and all mandatory financial dependencies.
            ref=self.store.publish(ctx,parent.job_id,0,request,ocr_jobs=port.checkpoint_jobs,
                                   commit_guard=lambda:port.check_parent(ctx,ledger))
        port.check_parent(ctx,ledger)
        ledger.debit("physical")
        ledger.debit("total")
        self.index.apply(ctx,ref)
        port.check_parent(ctx,ledger)
        ledger.trace.append(dict(event="NATIVE_CANDIDATES" if observations else "CURRENT_PUBLICATION",
                                 parent=parent.job_id,result=parent.result_sha256,candidates=observations))
        release_type=PublicDevAvailability if port.checkpoint_jobs else Availability
        return release_type(snapshot=ref,evidence=port.evidence,**port.dates)

    def pin(self,ctx,selection,availability,required):
        if not required:
            # Non-numeric tools still bind the same source selection.
            required=(Requirement(concept="Assets",period=selection.periods[0]),)
        return pin_manifest(self.store,ctx,required,availability,entity=selection.entity,scope=selection.scope,
            cutoff=selection.cutoff,selection=selection.policy,
            knowledge_basis="ingestion" if (self.store.as_reported is not None or getattr(self.store,"joint_reported",None)) and availability
                and all(release.published is None for release in availability) else "publication",
            profile=self.store.profile,definitions_sha256=DEFINITIONS_SHA256)

    def call(self,ctx,step,selection,manifest,availability,purpose):
        step=PlanStep.model_validate(step)
        tool=step.tool
        spec=TOOLS[tool]
        if not spec.enabled or purpose not in spec.purpose:
            return ToolResult(tool,spec.unavailable)
        if tool in ("explain_ratio","compute_ratios","compute_trend","compare_periods") and any(
                (t,"default") not in REGISTRY and not (t=="Revenue" and tool=="compute_trend")
                and not (tool=="compare_periods" and t in PERIOD_COMPARISONS)
                for t in step.targets):
            return ToolResult(tool,"UNSUPPORTED_TARGET")
        if tool in ("get_statement","search_evidence") and any(t not in FACT_CONCEPTS for t in step.targets):
            return ToolResult(tool,"UNSUPPORTED_TARGET")
        if tool=="explain_ratio":
            return ToolResult(tool,"OK",tuple(dict(numerator=REGISTRY[(t,"default")].numerator,
                denominator=REGISTRY[(t,"default")].denominator,ratio=t,authority="synthetic",definition=DEFINITIONS_SHA256)
                for t in step.targets))
        refs=tuple(a.snapshot for a in manifest.selected)
        for ref in refs:
            self.store.authorize(ctx,ref.source,spec.permission)
        if tool=="list_periods":
            available=eligible_availability(availability,selection.cutoff,selection.policy,"publication")
            dependencies={(req.concept,fingerprint(req.period.model_dump(mode="json"))) for req in step.essential}
            rows=[]
            for release in available:
                body=self.store.read(ctx,release.snapshot)
                if not body["facts"]:
                    rows.append(dict(snapshot=release.snapshot.sha256,status=self.store.source_status(ctx,release.snapshot)))
                contexts=[dict(entity=row["entity"],scope=row["context"]["scope"],period=row["context"]["period"],
                               concept=row["concept"]) for row in body["facts"]]
                if dependencies:
                    contexts.extend(body.get("blocked_contexts",()))
                for row in contexts:
                    if (row["entity"]==selection.entity and row["scope"]==selection.scope
                            and (not dependencies or (row["concept"],fingerprint(row["period"])) in dependencies)):
                        record=dict(snapshot=release.snapshot.sha256,period=row["period"])
                        if record not in rows:
                            rows.append(record)
            return ToolResult(tool,"OK",tuple(rows))
        if tool in ("list_documents","get_document_status"):
            return ToolResult(tool,"OK",tuple(dict(document=r.source.document_id.root,snapshot=r.sha256,
                status=self.store.source_status(ctx,r)) for r in refs))
        if tool=="get_validation_report":
            return ToolResult(tool,"OK",tuple(dict(rule=r["rule"],outcome=r["outcome"])
                 for ref in refs for r in self.store.inspect(ctx,ref)["rules"]))
        if tool=="assess_health":
            return ToolResult(tool,"OK",(assessment(),))
        if tool=="compute_piotroski":
            p=tuple(v for v in selection.periods if v.kind=="flow")
            if len(p)!=2:
                return ToolResult(tool,"CLARIFY_PERIOD")
            basis="same_quarter_yoy" if p[-1].period_type=="quarter" else "annual"
            return ToolResult(tool,"OK",(piotroski(manifest,self.store.profile,*p,basis=basis,
                public_development=self.store.public_development),))
        rows=[]
        for target in step.targets:
            periods=period_for(target,selection.periods)
            if tool=="compare_periods" and target in PERIOD_COMPARISONS:
                rows.append(compare_b02(manifest,self.store.profile,target,periods,
                                        joint_reported=getattr(self.store,"joint_reported",None)))
            elif tool in ("compute_trend","compare_periods"):
                rows.append(trend(manifest,self.store.profile,target,periods,public_development=self.store.public_development))
            elif len(periods)!=1:
                return ToolResult(tool,"CLARIFY_PERIOD")
            elif tool=="compute_ratios":
                rows.append(calculate(manifest,self.store.profile,target,periods[0],public_development=self.store.public_development,
                                      as_reported=self.store.as_reported))
            elif tool=="search_evidence":
                evidence=self.index.search(ctx,refs,filters={"entity":selection.entity,"scope":selection.scope,
                    "concept":target,"period":periods[0].model_dump(mode="json")}) if refs else []
                rows.append(dict(hits=evidence))
            elif tool=="get_statement":
                from .financial_kernel import fact_for
                fact,status=fact_for(manifest,Requirement(concept=target,period=periods[0]))
                rows.append(dict(status=status or "AVAILABLE",fact=fact))
            else:
                raise ContractError("UNSUPPORTED_TOOL")
        return ToolResult(tool,"OK",tuple(rows))
