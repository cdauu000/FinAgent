"""Finite local tool inventory and exact-context calls to M3/M4."""
import re
import unicodedata
from typing import NamedTuple

from .contracts.agent import PlanStep, ToolName
from .contracts.analytics import Availability, PublicDevAvailability, Requirement
from .contracts.base import ContractError
from .financial_analysis import assessment,piotroski,trend
from .financial_kernel import FLOW,REGISTRY,SELECTORS,calculate,operands,DEFINITIONS_SHA256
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
FACT_CONCEPTS=set(SELECTORS)|{"Sales","Returns"}
FACTS={k.casefold():k for k in SELECTORS}
FACTS.update({"tổng tài sản":"Assets","doanh thu thuần":"Revenue","tiền":"Cash"})
FLOW_FACT_ALIASES={"sales":"Sales","returns":"Returns","doanh thu bán hàng":"Sales","các khoản giảm trừ doanh thu":"Returns",
                   "giảm trừ doanh thu":"Returns","giá vốn":"Cost","giá vốn hàng bán":"Cost","lợi nhuận gộp":"Gross"}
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
        if (ratio,"default") in REGISTRY:
            if not prefix or PREFIX[prefix] in ("compute_ratios","compute_trend","compare_periods","explain_ratio","verify"):
                yield PREFIX.get(prefix,"compute_ratios"),ratio
                continue
        if fact and prefix and PREFIX[prefix] in ("get_statement","search_evidence","verify","negative"):
            yield PREFIX[prefix],fact
        else:
            yield "unsupported","unsupported"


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
    return tuple(goal.clause for goal in intent_subgoals(question)
                 if not goal.actions or not set(goal.actions)<=selected)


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
        kind="flow" if target in FLOW else "stock"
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


class ToolRegistry:
    def __init__(self,store,index):
        self.store=store
        self.index=index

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
            knowledge_basis="ingestion" if self.store.as_reported is not None and availability
                and all(release.published is None for release in availability) else "publication",
            profile=self.store.profile,definitions_sha256=DEFINITIONS_SHA256)

    def call(self,ctx,step,selection,manifest,availability,purpose):
        step=PlanStep.model_validate(step)
        tool=step.tool
        spec=TOOLS[tool]
        if not spec.enabled or purpose not in spec.purpose:
            return ToolResult(tool,spec.unavailable)
        if tool in ("explain_ratio","compute_ratios","compute_trend","compare_periods") and any(
                (t,"default") not in REGISTRY and not (t=="Revenue" and tool in ("compute_trend","compare_periods"))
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
            if tool in ("compute_trend","compare_periods"):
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
