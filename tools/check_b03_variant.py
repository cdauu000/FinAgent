"""Evaluate a source-observed B03 closing formula for Public DEV inspection."""
from collections import Counter
import json
from typing import NamedTuple

from finagent.b01_evidence import FLOW_ROWS, matches_flow_label
from finagent.contracts.base import ContractError
from finagent.contracts.context import ContextBinding, FlowPeriod, StockPeriod
from finagent.contracts.geometry import RegionRef
from finagent.contracts.identity import SourceRef
from finagent.contracts.native import LocaleProfile
from finagent.contracts.numeric import DecimalValue, checked_add, parse_decimal
from finagent.flow_policy import FLOW_NUMERIC_PROFILE
from finagent.native_numbers import normalize
from finagent.statements import fingerprint
from finagent.table_structure import folded


CLOSING_VARIANTS = ((50, 60, 61), (50, 60, 61, 62))
FY2025_POLICY_SHA256 = "389dc9462b8b6c2286f6342eae64c3010a6bf0f8545dad34ebc31c404a3d0960"


class ObservedOperand(NamedTuple):
    code: int
    period: FlowPeriod
    column: str
    currency: str
    unit_multiplier: str
    region: RegionRef
    literal: str


class BoundOperand(NamedTuple):
    observed: ObservedOperand
    binding: ContextBinding
    printed_label: str


def evaluate_fy2025_development(policy, formula_region, closing_terms, operands, *, variant_evidence):
    """Evaluate the approved development mapping. No publication authority is issued."""
    if fingerprint(policy) != FY2025_POLICY_SHA256:
        raise ContractError("VAS_B03_DEVELOPMENT_POLICY_PIN")
    scope = policy["applies_to"]
    source = SourceRef.model_validate(scope["source"])
    period = FlowPeriod.model_validate_json(json.dumps(scope["period"]))
    if formula_region.page.source != source:
        raise ContractError("VAS_B03_CANDIDATE_CONTEXT_MISMATCH")
    rules = policy["rules"]
    closing = tuple(map(int, rules["B008.close"]["signed_terms"]))
    if closing_terms != closing:
        raise ContractError("VAS_B03_DEVELOPMENT_FORMULA_MISMATCH")
    mapping = {int(code): concept for code, concept in policy["mapping"].items()}
    rows = [row.observed for row in operands]
    counts = Counter(row.code for row in rows)
    if counts.keys() - mapping.keys() or any(count > 1 for count in counts.values()):
        raise ContractError("VAS_B03_DEVELOPMENT_COMPOSITION_CONFLICT")
    column_ids = set()
    context = dict(period=period, column=scope["column"], currency=scope["currency"],
                   unit_multiplier=scope["unit_multiplier"])
    for row, binding, label in operands:
        endpoint = policy["endpoints"].get(str(row.code))
        expected_period = StockPeriod.model_validate_json(json.dumps(endpoint)) if endpoint else period
        if (row.region.page.source != source or binding.source != source
                or (row.period, row.column, row.currency, row.unit_multiplier)
                    != (period, scope["column"], scope["currency"], scope["unit_multiplier"])
                or binding.period != expected_period or binding.statement_id != scope["statement"]
                or binding.concept != mapping[row.code] or binding.scope != scope["scope"]
                or binding.currency != scope["currency"] or binding.unit_multiplier is None
                or binding.unit_multiplier.value != scope["unit_multiplier"]
                or binding.basis != scope["basis"] or binding.measure != "amount"
                or binding.column_role != "value" or not binding.column_id or binding.precision is None
                or (binding.state, binding.ambiguities) not in (("RESOLVED", ()), ("AMBIGUOUS", ("precision",)))):
            raise ContractError("VAS_B03_CANDIDATE_CONTEXT_MISMATCH")
        fields = {entry.field for entry in binding.evidence
                  if entry.disposition == "supports" and entry.evidence.region.page.source == source}
        if not {"period", "scope", "currency", "unit_multiplier", "concept", "basis", "column_role"} <= fields:
            raise ContractError("VAS_B03_DEVELOPMENT_CONTEXT_EVIDENCE")
        if row.code == 62 and folded(label) != policy["code_62_exact_folded_label"]:
            raise ContractError("VAS_B03_DEVELOPMENT_CODE_62_LABEL")
        if endpoint:
            role = "opening" if expected_period.as_of==period.start else "closing"
            if (binding.row_role!=role or not matches_flow_label(label,FLOW_ROWS["B03"][str(row.code)][1])
                    or not any(entry.field=="period" and entry.disposition=="supports"
                               and entry.asserted_value==expected_period.as_of.isoformat()
                               and entry.evidence.region.page.source==source for entry in binding.evidence)):
                raise ContractError("VAS_B03_DEVELOPMENT_STOCK_ENDPOINT_EVIDENCE")
        column_ids.add(binding.column_id)
    if len(column_ids) > 1:
        raise ContractError("VAS_B03_CANDIDATE_CONTEXT_MISMATCH")
    variant = scope["reporting_variant"]
    variant_supported = (variant_evidence is not None and variant_evidence.field == "header_path"
                         and variant_evidence.disposition == "supports"
                         and variant_evidence.asserted_value == variant
                         and variant_evidence.evidence.region.page.source == source
                         and variant_evidence.level in ("table", "column")
                         and any(variant_evidence in operand.binding.evidence for operand in operands))
    results = {}
    for name, rule in rules.items():
        target = int(rule["target"])
        terms = tuple(map(int, rule["signed_terms"]))
        required = {target, *terms}
        results[name] = evaluate_observed_sum(target, terms, formula_region,
            tuple(row for row in rows if row.code in required), **context)
    return dict(rules=results, variant_status="SUPPORTED" if variant_supported else "UNRESOLVED",
                financial_admission=False)


def evaluate_closing(terms, formula_region, operands, *, period, column, currency, unit_multiplier):
    """Reconcile only values read from the reported column under its printed formula."""
    if terms not in CLOSING_VARIANTS:
        return dict(status="FORMULA_UNSUPPORTED", terms=terms, financial_admission=False)
    return evaluate_observed_sum(70,terms,formula_region,operands,period=period,column=column,
                                 currency=currency,unit_multiplier=unit_multiplier)


def evaluate_net(formula_region, operands, *, period, column, currency, unit_multiplier):
    """Use the monitored standard B008.net dependency set in technical inspection."""
    return evaluate_observed_sum(50,(20,30,40),formula_region,operands,period=period,column=column,
                                 currency=currency,unit_multiplier=unit_multiplier)


def evaluate_observed_sum(target, terms, formula_region, operands, *, period, column, currency, unit_multiplier):
    required = (target, *terms)
    counts = Counter(op.code for op in operands)
    result = dict(terms=terms, required=required, financial_admission=False)
    if any(op.region.page.source != formula_region.page.source or
           (op.period, op.column, op.currency, op.unit_multiplier) != (period, column, currency, unit_multiplier)
           for op in operands):
        raise ContractError("VAS_B03_CANDIDATE_CONTEXT_MISMATCH")
    if counts.keys() - set(required) or any(count > 1 for count in counts.values()):
        return result | dict(status="COMPOSITION_CONFLICT")
    absent = tuple(code for code in required if code not in counts)
    if absent:
        return result | dict(status="MISSING", missing=absent)
    profile = FLOW_NUMERIC_PROFILE
    tokens = {op.code: normalize(op.literal, role="amount", locale=LocaleProfile(locale="vi-VN"), profile=profile)
              for op in operands}
    ambiguous = tuple(code for code, token in tokens.items() if token.status != "NUMERIC")
    if ambiguous:
        return result | dict(status="UNRESOLVED", unreadable=ambiguous)
    values = {code: parse_decimal(token.number.value.value, profile) for code, token in tokens.items()}
    total = DecimalValue(value="0", scale=0)
    for code in terms:
        total = checked_add(total, values[code], profile)
    return result | dict(status="PASS" if total.as_decimal() == values[target].as_decimal() else "UNBALANCED")
