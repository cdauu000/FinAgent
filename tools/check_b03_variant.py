"""Evaluate a source-observed B03 closing formula for Public DEV inspection."""
from collections import Counter
from typing import NamedTuple

from finagent.contracts.base import ContractError
from finagent.contracts.context import FlowPeriod
from finagent.contracts.geometry import RegionRef
from finagent.contracts.native import LocaleProfile
from finagent.contracts.numeric import DecimalValue, checked_add, parse_decimal
from finagent.flow_policy import FLOW_NUMERIC_PROFILE
from finagent.native_numbers import normalize


CLOSING_VARIANTS = ((50, 60, 61), (50, 60, 61, 62))


class ObservedOperand(NamedTuple):
    code: int
    period: FlowPeriod
    column: str
    currency: str
    unit_multiplier: str
    region: RegionRef
    literal: str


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
