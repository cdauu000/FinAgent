"""Public DEV evaluation of proposed VAS flow rules before F.6 policy activation."""
from typing import Literal, NamedTuple

from .b01_evidence import FLOW_ROWS, matches_flow_label
from .contracts.base import ContractError
from .contracts.context import BindingEvidence, ContextBinding, EvidenceRef, FlowPeriod, StockPeriod
from .contracts.geometry import RegionRef
from .contracts.native import LocaleProfile
from .contracts.numeric import DecimalValue, NumericProfile, checked_add, checked_divide, checked_multiply, parse_decimal
from .contracts.ocr import EvidenceSupportSet, lineage_relation
from .native_numbers import normalize
from .statements import EQUATIONS, fingerprint
from .table_structure import assertion, folded


VERSION="vas-flow-public-dev-0.2.1"
FLOW_NUMERIC_PROFILE=NumericProfile(profile_id="vas-flow-public-dev-numeric-v1",version="0.1.0",
    purpose="development",max_integer_digits=24,precision=28,max_scale=8,max_abs="999999999999999999999999",
    max_token_chars=128,division_scale=6,calculation_rounding="HALF_EVEN",display_scale=2,display_rounding="HALF_UP")
RULES=tuple(rule for rule in EQUATIONS if rule[0].startswith(("B004.","B008.")))
DEDUCTIONS=frozenset({"Returns","Cost"})
ENDPOINTS={"OpeningCash":"start","ClosingCash":"end"}
VARIANTS=frozenset({"as-reported","restated","reclassified"})
ROLES={"Sales":"detail","Returns":"detail","Cost":"detail","Revenue":"total","Gross":"total",
       "NetProfit":"total","Operating":"movement","Investing":"movement","Financing":"movement",
       "NetCash":"total","Exchange":"movement","OpeningCash":"opening","ClosingCash":"closing"}


class SignConvention(NamedTuple):
    ordinary_print: Literal["positive","negative"]
    evidence: BindingEvidence
    reversal: BindingEvidence | None = None


class FlowCell(NamedTuple):
    entity: str
    reporting_variant: str
    statement_period: FlowPeriod
    proof: EvidenceSupportSet
    printed_code: str
    printed_label: str
    code_ref: EvidenceRef
    label_ref: EvidenceRef
    printed: DecimalValue
    economic: DecimalValue
    scaled: DecimalValue
    sign_convention: SignConvention | None

    @property
    def binding(self):
        return self.proof.candidate.binding


def _source_evidence(evidence,source):
    return evidence.region.page.source==source and evidence.kind in ("native_observation","ocr_observation","human_review")


def _printed_number(number,profile):
    token=normalize(number.raw_text,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
    if (token.status!="NUMERIC" or number.mark!="NUMERIC" or number.value is None
            or token.number.presence!=number.presence or token.number.value!=number.value):
        raise ContractError("VAS_FLOW_PRINTED_NUMBER")
    return parse_decimal(number.value.value,profile)


def _economic_amount(concept,printed,convention,source,profile):
    if concept not in DEDUCTIONS:
        if convention is not None:
            raise ContractError("VAS_FLOW_SIGN_SCOPE")
        return printed
    def supports(assertion,expected):
        return (assertion.field=="row_role" and assertion.disposition=="supports" and
                assertion.asserted_value==expected and _source_evidence(assertion.evidence,source))

    if (convention is None or convention.ordinary_print not in ("positive","negative") or
            not supports(convention.evidence,f"{concept}:ordinary-print:{convention.ordinary_print}")):
        raise ContractError("VAS_FLOW_SIGN_EVIDENCE_REQUIRED")
    normal_sign=1 if convention.ordinary_print=="positive" else -1
    value=printed.as_decimal()
    is_reversal=not value.is_zero() and value.is_signed()!=(normal_sign<0)
    if (is_reversal!=(convention.reversal is not None) or convention.reversal is not None and
            (not supports(convention.reversal,f"{concept}:reversal") or
             convention.reversal.evidence.region==convention.evidence.evidence.region)):
        raise ContractError("VAS_FLOW_REVERSAL_EVIDENCE_REQUIRED")
    return checked_multiply(printed,DecimalValue(value=str(normal_sign),scale=0),profile)


def bind_flow_roles(binding,statement,row,column,cell_region):
    """Fill only roles established by mapped label, printed code and linked value column."""
    mapped=FLOW_ROWS.get(statement,{}).get(row["printed_code"])
    column_region=RegionRef.model_validate(column["region"])
    label,code=row["label_region"],row["code_region"]
    if (not mapped or mapped[0]!=row["concept"] or not matches_flow_label(row["source_label"],mapped[1])
            or binding.column_id!=column["column_id"] or column["column_role"] not in ("current","prior","comparative")
            or any(ref.page!=cell_region.page for ref in (row["row"],label,code,column_region))
            or binding.source!=cell_region.page.source or binding.state=="CONFLICTING"
            or not (row["row"].bbox.contains(label.bbox) and row["row"].bbox.contains(code.bbox))
            or len(row["columns"])!=2 or row["columns"][0 if column["column_role"]=="current" else 1][1]!=cell_region
            or binding.statement_id in ("B01","B02","B03") and binding.statement_id!=statement):
        raise ContractError("VAS_FLOW_ROLE_EVIDENCE")
    fields=dict(concept=mapped[0],row_role=ROLES[mapped[0]],column_role="value",measure="amount")
    if any(getattr(binding,key) not in (None,"unknown",value) for key,value in fields.items()):
        raise ContractError("VAS_FLOW_ROLE_CONFLICT")
    evidence=(assertion("concept","row",label,row["source_label"]),
              assertion("row_role","row",code,fields["row_role"]),
              assertion("column_role","column",column_region,"value"),
              assertion("measure","column",column_region,"amount"))
    ambiguities=tuple(field for field in binding.ambiguities if field not in fields)
    state="UNKNOWN" if binding.state=="AMBIGUOUS" and not ambiguities else binding.state
    return ContextBinding.model_validate(binding.model_dump()|fields|dict(statement_id=statement,ambiguities=ambiguities,
        state=state,evidence=tuple(dict.fromkeys((*binding.evidence,*evidence)))))


def prepare_cell(proof,profile,artifacts,*,entity,reporting_variant,statement_period,
                 printed_code,printed_label,code_ref,label_ref,convention=None):
    """Validate evidence and preserve printed and economic representations side by side."""
    proof=EvidenceSupportSet.model_validate(proof.model_dump())
    candidate=proof.candidate
    binding=candidate.binding
    concept=binding.concept
    mapped=FLOW_ROWS.get(binding.statement_id,{}).get(printed_code)
    if (not mapped or mapped[0]!=concept or not matches_flow_label(printed_label,mapped[1]) or code_ref==label_ref
            or any(not _source_evidence(ref,binding.source) or ref.region.page!=candidate.region.page for ref in (code_ref,label_ref))):
        raise ContractError("VAS_FLOW_ROW_MAPPING")
    if (profile!=FLOW_NUMERIC_PROFILE or profile.profile_id!=candidate.numeric_profile or not entity
            or reporting_variant not in VARIANTS or not isinstance(statement_period,FlowPeriod)
            or binding.basis!="VAS" or binding.scope not in ("separate","consolidated") or binding.measure!="amount"
            or binding.currency!="VND" or binding.unit_multiplier is None or binding.column_role!="value"
            or binding.row_role!=ROLES[concept] or not binding.column_id or binding.precision is None
            or (binding.state!="RESOLVED" and (binding.state,binding.ambiguities,binding.precision.kind)
                !=("AMBIGUOUS",("precision",),"unknown"))):
        raise ContractError("VAS_FLOW_CONTEXT")
    fields={item.field for item in binding.evidence if item.disposition=="supports"}
    if (not {"period","scope","currency","unit_multiplier","concept","basis","measure","row_role","column_role"}<=fields
            or not any(item.field=="concept" and item.evidence==label_ref and folded(item.asserted_value)==folded(printed_label)
                       and item.disposition=="supports" for item in binding.evidence)
            or not any(item.field=="row_role" and item.evidence==code_ref and item.asserted_value==binding.row_role
                       and item.disposition=="supports" for item in binding.evidence)):
        raise ContractError("VAS_FLOW_CONTEXT_EVIDENCE")
    required_period=(StockPeriod(as_of=getattr(statement_period,ENDPOINTS[concept]),fiscal_year=statement_period.fiscal_year)
                     if concept in ENDPOINTS else statement_period)
    if binding.period!=required_period:
        raise ContractError("VAS_FLOW_PERIOD_KIND_OR_ENDPOINT")
    if proof.path=="ocr":
        if (len(proof.supports)!=2 or any(item.ancestry.cache_parent_reading_id for item in proof.supports)
                or lineage_relation(*(item.ancestry for item in proof.supports),artifacts)!="DISTINCT_LINEAGE_METADATA"):
            raise ContractError("VAS_FLOW_INDEPENDENT_SUPPORT")
        for support in proof.supports:
            _printed_number(support.number,profile)
    elif proof.path!="native" or not proof.native_evidence:
        raise ContractError("VAS_FLOW_OBSERVATION_REQUIRED")
    printed=_printed_number(candidate.number,profile)
    economic=_economic_amount(concept,printed,convention,binding.source,profile)
    return FlowCell(entity,reporting_variant,statement_period,proof,printed_code,printed_label,code_ref,label_ref,
                    printed,economic,checked_multiply(economic,binding.unit_multiplier,profile),convention)


def _shared_key(cell):
    b=cell.binding
    return cell.entity,b.source,b.scope,b.basis,b.currency,b.measure,cell.reporting_variant


def evaluate_column(cells,statement,profile):
    if statement not in FLOW_ROWS:
        raise ContractError("VAS_FLOW_STATEMENT")
    by_concept={cell.binding.concept:cell for cell in cells}
    if (not cells or len(by_concept)!=len(cells) or any(c.binding.statement_id!=statement for c in cells)
            or len({(_shared_key(c),c.statement_period,c.binding.column_id) for c in cells})!=1):
        raise ContractError("VAS_FLOW_COLUMN_CONTEXT")
    results=[]
    for name,form,target,terms in RULES:
        if form!=statement:
            continue
        dependencies=(target,*(key for _,key in terms))
        absent=tuple(key for key in dependencies if key not in by_concept)
        if absent:
            results.append(dict(rule=name,status="MISSING",operands=absent))
            continue
        total=DecimalValue(value="0",scale=0)
        for sign,concept in terms:
            term=checked_multiply(by_concept[concept].scaled,DecimalValue(value=str(sign),scale=0),profile)
            total=checked_add(total,term,profile)
        same=total.as_decimal()==by_concept[target].scaled.as_decimal()
        results.append(dict(rule=name,status="PASS" if same else "CONFLICTING",operands=dependencies))
    return tuple(results)


def recovery_operands(result):
    """Select evidence to reacquire using the rule graph, without arithmetic substitutions."""
    dependencies={name:(target,*(key for _,key in terms)) for name,_,target,terms in RULES}
    ordered={}
    for row in result:
        required=dependencies.get(row["rule"])
        operands=tuple(row["operands"])
        if (not required or not operands or not set(operands)<=set(required)
                or row["status"] not in ("PASS","MISSING","CONFLICTING")
                or row["status"] in ("PASS","CONFLICTING") and operands!=required):
            raise ContractError("VAS_FLOW_RECOVERY_SCOPE")
        if row["status"]!="PASS":
            ordered.update(dict.fromkeys(operands))
    return tuple(ordered)


def flow_indicator(metric,current,other,profile):
    if (_shared_key(current)!=_shared_key(other) or current.binding.unit_multiplier is None
            or other.binding.unit_multiplier is None or current.binding.period.kind!="flow"
            or other.binding.period.kind!="flow" or other.scaled.as_decimal()<=0):
        raise ContractError("VAS_FLOW_INCOMPARABLE")
    if metric=="ocf_to_net_profit":
        if ((current.binding.concept,other.binding.concept)!=("Operating","NetProfit")
                or current.statement_period!=other.statement_period):
            raise ContractError("VAS_FLOW_INCOMPARABLE")
        return checked_divide(current.scaled,other.scaled,profile)
    if metric=="revenue_growth":
        a,b=current.statement_period,other.statement_period
        if ((current.binding.concept,other.binding.concept)!=("Revenue","Revenue")
                or a.fiscal_year<=b.fiscal_year or a.period_type!=b.period_type or a.months is None
                or (a.months,a.quarter)!=(b.months,b.quarter)
                or (a.start.month,a.start.day,a.end.month,a.end.day)!=(b.start.month,b.start.day,b.end.month,b.end.day)
                or b.end>=a.start):
            raise ContractError("VAS_FLOW_INCOMPARABLE")
        change=checked_add(current.scaled,checked_multiply(other.scaled,DecimalValue(value="-1",scale=0),profile),profile)
        return checked_divide(change,other.scaled,profile)
    raise ContractError("VAS_FLOW_UNKNOWN_METRIC")


def policy_manifest(profile):
    if profile!=FLOW_NUMERIC_PROFILE:
        raise ContractError("VAS_FLOW_NUMERIC_PROFILE")
    body=dict(version=VERSION,activation="OWNER_DECISION_REQUIRED",mapping=FLOW_ROWS,rules=RULES,
              deductions=sorted(DEDUCTIONS),endpoints=ENDPOINTS,roles=ROLES,variants=sorted(VARIANTS),
              numbers=profile.model_dump(mode="json"),source_domain="single-exact-public-DEV-VAS-source-revision",
              reversal="requires separate same-source proof",admission="F.6 only",precision="preserve unknown",
              revenue_growth="(current-comparable)/comparable; positive denominator and aligned periods",
              ocf_to_net_profit="Operating/NetProfit; same interval and positive denominator; descriptive only")
    return body|{"policy_sha256":fingerprint(body)}
