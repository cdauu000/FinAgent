"""Per-period comparison and F-Score components, with explicit policy gates."""
from decimal import Decimal, localcontext
from fractions import Fraction

from .contracts.analytics import Requirement
from .contracts.base import ContractError
from .contracts.context import StockPeriod
from .contracts.numeric import checked_divide,parse_decimal
from .financial_kernel import calculate,fact_for,kernel_policy,reported_revenue_point
from .statements import EQUATIONS,INDIRECT_CASH_MOVEMENTS,INDIRECT_NONCASH,INDIRECT_ROWS,INDIRECT_START,INDIRECT_SUBTOTAL,fingerprint


B02_COMPARISON = {
    "Revenue": ("relative_growth", "ratio"),
    "Gross": ("absolute_change", "VND"),
    "Cost": ("absolute_change", "VND"),
    "gross_margin": ("percentage_point_change", "ratio"),
}
MARGIN_CONTRIBUTIONS = ("gross_margin_numerator_effect","gross_margin_denominator_effect")
STOCK_COMPARISONS = frozenset({"Inventory","TotalReceivables"})
DEVELOPMENT_COMPARISONS = dict.fromkeys((*sorted(STOCK_COMPARISONS),"NetProfit","Pretax","OperatingProfit","Operating",
                                       "FinancialCost"),("absolute_change","VND")) | {
    name:("percentage_point_change","ratio") for name in MARGIN_CONTRIBUTIONS}
PERIOD_COMPARISONS = B02_COMPARISON | DEVELOPMENT_COMPARISONS


def comparison_concepts(target):
    return ("Gross","Revenue") if target in ("gross_margin",*MARGIN_CONTRIBUTIONS) else (target,)


def cash_flow_reconciliation(facts,periods,entity,scope):
    """Reconcile reported B03 movements to the corresponding B01 closing cash."""
    rules={target:terms for code,_,target,terms in EQUATIONS if code in ("B008.net","B008.close")}
    concepts=("Operating","Investing","Financing","NetCash","OpeningCash","Exchange","ClosingCash","Cash")
    records=[]
    for period in periods:
        stock=dict(kind="stock",as_of=period["end"],fiscal_year=period["fiscal_year"])
        cells={}
        missing=[]
        for concept in concepts:
            matches=[f for f in facts if f["concept"]==concept and f["entity"]==entity and f["context"]["scope"]==scope
                     and f["statement"]==("B01" if concept=="Cash" else "B03")
                     and f["context"]["period"]==(stock if concept=="Cash" else period)]
            if len(matches)==1:
                cells[concept]=matches[0]
            else:
                missing.append(concept)
        if missing:
            records.append(dict(period=period,status="INSUFFICIENT_EVIDENCE",missing=missing))
            continue
        dimensions={(f["context"]["currency"],f["context"]["unit_multiplier"]["value"],f["context"]["basis"],
                     f["context"]["precision"]["kind"]) for f in cells.values()}
        if len(dimensions)!=1 or next(iter(dimensions))[-1]!="exact":
            records.append(dict(period=period,status="INCOMPATIBLE_CONTEXT"))
            continue
        amounts={concept:Fraction(f["value"]) for concept,f in cells.items()}
        passes=all(amounts[total]==sum(sign*amounts[term] for sign,term in terms) for total,terms in rules.items())
        passes=passes and amounts["ClosingCash"]==amounts["Cash"]
        records.append(dict(period=period,status="RECONCILED" if passes else "CONTRADICTORY_EVIDENCE",
            fact_ids={concept:f["candidate_id"] for concept,f in cells.items()}))
    return records


def income_statement_bridge(facts,periods,entity,scope):
    """Attribute the change in net profit to observed, signed income-statement operands."""
    rule_ids=("B004.gross","B005.operating","B006.other","B006.pretax","B006.net")
    rules=[(target,terms) for name,statement,target,terms in EQUATIONS if name in rule_ids and statement=="B02"]
    concepts={target for target,_ in rules}|{term for _,terms in rules for _,term in terms}
    operands=[]
    missing=[]
    for selected in periods:
        rows=[f for f in facts if f["statement"]=="B02" and f["entity"]==entity
              and f["context"]["scope"]==scope and f["context"]["period"]==selected and f["concept"] in concepts]
        by_concept={f["concept"]:f for f in rows}
        if len(by_concept)!=len(rows):
            return dict(status="PARTIAL_EVIDENCE",reason="BRIDGE_CONFLICTING_OPERANDS")
        missing.extend(dict(concept=c,period=selected) for c in sorted(concepts-by_concept.keys()))
        operands.append(by_concept)
    if missing:
        return dict(status="PARTIAL_EVIDENCE",reason="BRIDGE_MISSING_OPERANDS",missing=missing)
    dimensions={(row["context"]["currency"],row["context"]["unit_multiplier"]["value"],row["context"]["basis"],
                 row["context"]["precision"]["kind"]) for rows in operands for row in rows.values()}
    if len(dimensions)!=1 or next(iter(dimensions))[-1]!="exact":
        return dict(status="PARTIAL_EVIDENCE",reason="BRIDGE_CONTEXT_MISMATCH")
    before,after=({c:Fraction(row["value"]) for c,row in rows.items()} for rows in operands)
    if any(amounts[target]!=sum(sign*amounts[term] for sign,term in terms)
           for amounts in (before,after) for target,terms in rules):
        return dict(status="PARTIAL_EVIDENCE",reason="BRIDGE_IDENTITY_MISMATCH")
    weights={"NetProfit":1}
    for target,terms in reversed(rules):
        weight=weights.pop(target)
        for sign,term in terms:
            weights[term]=weights.get(term,0)+weight*sign
    return dict(status="RECONCILED",kind="MATHEMATICAL_CONTRIBUTION",rules=rule_ids,
        net_profit_change=str(after["NetProfit"]-before["NetProfit"]),periods=periods,
        contributions=[dict(concept=concept,sign=weight,delta=str(after[concept]-before[concept]),
                            contribution=str(weight*(after[concept]-before[concept])))
                       for concept,weight in sorted(weights.items())],
        fact_ids=[{c:row["candidate_id"] for c,row in sorted(rows.items())} for rows in operands])


def profit_cash_bridge(facts,periods,entity,scope):
    """Check both printed indirect-cash-flow totals before attributing a change."""
    needed=set(INDIRECT_ROWS)|{"Operating"}
    if len(periods)!=2 or any(period["kind"]!="flow" for period in periods):
        return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_CONTEXT_MISMATCH")
    operands=[]
    missing=[]
    for period in periods:
        matching=[f for f in facts if f["statement"]=="B03" and f["entity"]==entity
                  and f["context"]["scope"]==scope and f["context"]["period"]==period and f["concept"] in needed]
        by_concept={f["concept"]:f for f in matching}
        if len(matching)!=len(by_concept):
            return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_CONFLICTING_OPERANDS")
        missing.extend(dict(concept=name,period=period) for name in sorted(needed-by_concept.keys()))
        operands.append(by_concept)
    if missing:
        return dict(status="PARTIAL_EVIDENCE",reason="MISSING_PROFIT_CFO_BRIDGE",missing=missing)
    contexts={(row["context"]["currency"],row["context"]["unit_multiplier"]["value"],row["context"]["basis"],
               row["context"]["precision"]["kind"]) for rows in operands for row in rows.values()}
    if len(contexts)!=1 or next(iter(contexts))[-1]!="exact":
        return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_CONTEXT_MISMATCH")
    prior,current=({name:Fraction(row["value"]) for name,row in rows.items()} for rows in operands)
    checks=[]
    for amounts in (prior,current):
        before_working_capital=amounts[INDIRECT_START]+sum(amounts[name] for name in INDIRECT_NONCASH)
        operating=amounts[INDIRECT_SUBTOTAL]+sum(amounts[name] for name in INDIRECT_CASH_MOVEMENTS)
        checks.append(dict(subtotal="PASS" if amounts[INDIRECT_SUBTOTAL]==before_working_capital else "FAIL",
                           operating_cash="PASS" if amounts["Operating"]==operating else "FAIL"))
    if any("FAIL" in check.values() for check in checks):
        return dict(status="PARTIAL_EVIDENCE",reason="PROFIT_CFO_IDENTITY_MISMATCH",periods=periods,checks=checks)
    leaves=(INDIRECT_START,*INDIRECT_NONCASH,*INDIRECT_CASH_MOVEMENTS)
    currency,unit,basis,_=next(iter(contexts))
    return dict(status="RECONCILED",kind="MATHEMATICAL_CONTRIBUTION",start_concept=INDIRECT_START,
        operating_cash_change=str(current["Operating"]-prior["Operating"]),periods=periods,checks=checks,
        currency=currency,unit_multiplier=unit,basis=basis,
        contributions=[dict(concept=name,contribution=str(current[name]-prior[name])) for name in leaves],
        fact_ids=[{name:row["candidate_id"] for name,row in sorted(rows.items())} for rows in operands])


def compare_b02(manifest, profile, target, periods,*,joint_reported=None):
    """Compare admitted inputs with exact Decimal cross-products before presentation."""
    development=target in DEVELOPMENT_COMPARISONS
    result = dict(manifest=manifest.sha256,target=target,
                  definition="synthetic-comparison-1" if development else "b02-comparison-1")

    def finish(status, reason, **details):
        body = dict(result,status=status,reason=reason,**details)
        return body | {"sha256":fingerprint(body)}

    eligible=(joint_reported.accepts(manifest,profile,periods) if joint_reported else
              kernel_policy(manifest,profile) and manifest.tenant=="synthetic")
    if target not in PERIOD_COMPARISONS or not eligible or development and joint_reported is not None:
        return finish("BLOCKED","POLICY_UNAPPROVED")
    kind="stock" if target in STOCK_COMPARISONS else "flow"
    if len(periods)!=2 or any(p.kind!=kind for p in periods) or not comparable(periods,ytd=target in ("Operating","Revenue") and not joint_reported):
        return finish("BLOCKED","STOCK_YEAR_ENDS_NOT_ALIGNED" if kind=="stock" else "FLOW_WINDOWS_NOT_ALIGNED")
    concepts = comparison_concepts(target)
    # Read the exact operands directly. Per-period ratio outputs round for presentation.
    if joint_reported:
        points=[]
        for period in periods:
            for concept in concepts:
                fact,status=fact_for(manifest,Requirement(concept=concept,period=period))
                points.append(dict(status=status or "AVAILABLE",numerator=fact.value.value,inputs=[dict(
                    pin=fact.snapshot.sha256,revision=fact.snapshot.revision,statement=fact.statement,fact=fact.fact_id,
                    support=fact.support,currency=fact.currency,unit_multiplier=fact.multiplier.value,basis=fact.basis,
                    region=fact.region.model_dump(mode="json"))]) if fact else dict(status=status))
    else:
        points=[reported_revenue_point(manifest,profile,p,concept=c) for p in periods for c in concepts]
    issue = next((point["status"] for point in points if point["status"]!="AVAILABLE"),None)
    if issue:
        return finish("BLOCKED",issue)
    inputs = [ref for point in points for ref in point["inputs"]]
    context = {(ref["basis"],ref["currency"],Decimal(ref["unit_multiplier"])) for ref in inputs}
    if (len(context)!=1 or any(len({ref["pin"] for ref in inputs[i:i+len(concepts)]})!=1
                               for i in range(0,len(inputs),len(concepts)))):
        return finish("BLOCKED","INCOMPATIBLE_REPORTING_CONTEXT")
    if kind=="flow" and periods[0].period_type=="ytd" and (len({ref["pin"] for ref in inputs})!=1
            or any(ref["statement"]!=("B03" if target=="Operating" else "B02") for ref in inputs)):
        return finish("BLOCKED","YTD_SOURCE_REVISION_MISMATCH")
    amounts = [Decimal(point["numerator"]) for point in points]
    variant,unit = PERIOD_COMPARISONS[target]
    if unit=="VND" and inputs[0]["currency"]!="VND":
        return finish("BLOCKED","INCOMPATIBLE_REPORTING_CONTEXT")
    # Bound arithmetic precision to the pinned numeric profile, including products,
    # cancellation of small deltas, and the final half-unit decision.
    with localcontext() as ctx:
        ctx.prec = 4 * (profile.max_integer_digits + profile.max_scale + profile.display_scale + 2)
        if len(concepts)==2:
            previous,previous_base,current,current_base = amounts
            if previous_base<=0 or current_base<=0:
                return finish("BLOCKED","NONPOSITIVE_DENOMINATOR")
            numerator = current * previous_base - previous * current_base
            denominator = previous_base * current_base
            if target==MARGIN_CONTRIBUTIONS[0]:
                numerator,denominator=current-previous,previous_base
            elif target==MARGIN_CONTRIBUTIONS[1]:
                numerator=current*(previous_base-current_base)
            scale=Decimal(1).scaleb(-profile.display_scale)
            rounding="ROUND_"+profile.display_rounding
            measures=("prior-percent-"+format((previous*100/previous_base).quantize(scale,rounding=rounding),"f"),
                      "current-percent-"+format((current*100/current_base).quantize(scale,rounding=rounding),"f"))
        else:
            previous,current = amounts
            numerator = current - previous
            denominator = previous if variant=="relative_growth" else Decimal(1)
            if denominator<=0:
                return finish("BLOCKED","NONPOSITIVE_DENOMINATOR")
            measures=(f"prior-VND-{previous:f}",f"current-VND-{current:f}",f"absolute-change-VND-{numerator:f}")
            if previous>0:
                change=(numerator*100/previous).quantize(Decimal(1).scaleb(-profile.display_scale),
                                                         rounding="ROUND_"+profile.display_rounding)
                measures+= (f"growth-percent-{change:f}",)
        if unit=="ratio":
            # A ratio delta is encoded in ratio units and displayed as percentage points.
            step = Decimal(1).scaleb(-(profile.display_scale + 2))
            value = (numerator/denominator).quantize(step,rounding="ROUND_"+profile.display_rounding)
        else:
            value = numerator
        direction = "INCREASED" if numerator>0 else "DECREASED" if numerator<0 else "UNCHANGED"
        literal = format(value if value else value.copy_abs(),"f")
        try:
            parse_decimal(literal,profile)
        except ContractError as error:
            return finish("BLOCKED",error.code)
        return finish("AVAILABLE","COMPARABLE_PERIODS",inputs=inputs,value=literal,
                      numerator=format(numerator,"f"),denominator=format(denominator,"f"),
                      variant=variant,unit=unit,direction=direction,inexact=value*denominator!=numerator,
                      **(dict(measures=measures,as_reported=True) if joint_reported else {}))


def comparable(periods,*,ytd=False):
    if not periods or len({p.kind for p in periods})!=1:
        return False
    if periods[0].kind=="stock":
        dates=[p.as_of for p in periods]
        return (len({(d.month,d.day) for d in dates})==1 and
                all(a.year+1==b.year for a,b in zip(dates,dates[1:])) and
                all(a.fiscal_year+1==b.fiscal_year for a,b in zip(periods,periods[1:])))
    first=periods[0]
    if first.period_type=="ytd":
        if not ytd or len(periods)!=2 or any(p.period_type!="ytd" or p.months!=9 or p.quarter is not None
                or p.start.day!=1 or p.fiscal_year!=p.end.year
                or (p.end.year-p.start.year)*12+p.end.month-p.start.month!=8
                or p.end.max.toordinal()==p.end.toordinal() or p.end.fromordinal(p.end.toordinal()+1).day!=1
                for p in periods):
            return False
    elif first.period_type not in ("annual","quarter","other"):
        return False
    return all(a.end<b.start and a.end.year+1==b.end.year and a.fiscal_year+1==b.fiscal_year and
               (a.period_type,a.quarter,a.months,a.start.month,a.start.day,a.end.month,a.end.day)==
               (b.period_type,b.quarter,b.months,b.start.month,b.start.day,b.end.month,b.end.day)
               for a,b in zip(periods,periods[1:]))


def exact(calculation):
    return Fraction(calculation["numerator"])/Fraction(calculation["denominator"])


def decimal_fraction(value,profile):
    a=parse_decimal(str(value.numerator),profile)
    b=parse_decimal(str(value.denominator),profile)
    return checked_divide(a,b,profile).model_dump(mode="json")


def trend(manifest,profile,ratio,periods,*,variant="default",public_development=None):
    reported=ratio=="Revenue"
    if reported and (variant!="default" or len(periods)!=2 or any(p.kind!="flow" for p in periods)):
        return dict(status="INCOMPATIBLE_CONTEXT",reason="FLOW_WINDOWS_NOT_ALIGNED",manifest=manifest.sha256,changes=[],direction=None)
    if not 2<=len(periods)<=16 or not comparable(periods):
        reason="PERIOD_COUNT_OR_TYPE"
        if 2<=len(periods)<=16 and all(p.kind=="stock" for p in periods):
            reason=("STOCK_SAME_FISCAL_YEAR" if any(a.fiscal_year==b.fiscal_year for a,b in zip(periods,periods[1:]))
                    else "STOCK_YEAR_ENDS_NOT_ALIGNED")
        elif 2<=len(periods)<=16 and all(p.kind=="flow" for p in periods):
            reason="FLOW_WINDOWS_NOT_ALIGNED"
        return dict(status="INCOMPATIBLE_CONTEXT",reason=reason,manifest=manifest.sha256,changes=[],direction=None)
    if reported:
        calculations=[reported_revenue_point(manifest,profile,p,public_development=public_development) for p in periods]
    else:
        calculations=[calculate(manifest,profile,ratio,p,variant=variant,public_development=public_development) for p in periods]
    changes=[]
    for a,b in zip(calculations,calculations[1:]):
        record=dict(previous=a["sha256"],current=b["sha256"],absolute=None,relative=None)
        if any(c["status"]!="AVAILABLE" for c in (a,b)):
            record["status"]="MISSING_OR_BLOCKED_POINT"
        else:
            basis=lambda c: {(i["currency"],i["unit_multiplier"],i["basis"]) for i in c["inputs"]}
            if basis(a)!=basis(b):
                record["status"]="INCOMPATIBLE_CONTEXT"
            else:
                previous,current=exact(a),exact(b)
                try:
                    record["absolute"]=decimal_fraction(current-previous,profile)
                    record["relative"]=decimal_fraction((current-previous)/previous,profile) if previous>0 else None
                    record["direction"]="INCREASE" if current>previous else "DECREASE" if current<previous else "FLAT"
                    record["status"]="AVAILABLE"
                    record["relative_reason"]=None if previous>0 else "NONPOSITIVE_BASE"
                except ContractError as error:
                    record.update(status="NUMERIC_ERROR",reason=error.code,absolute=None,relative=None)
        changes.append(record)
    payload=dict(status="AVAILABLE" if all(c["status"]=="AVAILABLE" for c in changes) else "PARTIAL",
                 manifest=manifest.sha256,calculations=calculations,changes=changes,direction=None,
                 duration_status="POLICY_UNAPPROVED" if len(periods)>=3 else "INSUFFICIENT_POINTS")
    if reported and payload["status"]!="AVAILABLE":
        statuses={c["status"] for c in calculations}
        payload["reason"]=next((reason for reason in (
            "POLICY_UNAPPROVED","INCOMPATIBLE_REPORTING_CONTEXT","CONFLICT","BLOCKED","MISSING")
            if reason in statuses),"INCOMPATIBLE_REPORTING_CONTEXT")
    return dict(payload,sha256=fingerprint(payload))


def piotroski(manifest,profile,prior,current,*,basis="annual",public_development=None):
    locked={"F1":"ROA_BASIS","F3":"ROA_BASIS","F5":"LEVERAGE_BASIS","F7":"CAPITAL_ROLL_FORWARD_POLICY"}
    paired=kernel_policy(manifest,profile,public_development=public_development) and comparable((prior,current)) and current.kind=="flow" and (
        basis=="annual" and current.period_type=="annual" or basis=="same_quarter_yoy" and current.period_type=="quarter")
    entries={}
    for key,reason in locked.items():
        entries[key]=dict(status="POLICY_UNAPPROVED",point=None,reason=reason,evidence=[])
    for key,concepts in (("F2",("Operating",)),("F4",("Operating","NetProfit"))):
        inputs=[fact_for(manifest,Requirement(concept=c,period=current)) for c in concepts] if paired else []
        vals=[f for f,_ in inputs if f is not None]
        valid=(len(vals)==len(concepts) and len({(f.snapshot,f.currency,f.multiplier,f.basis) for f in vals})==1
               and all(f.precision.kind=="exact" for f in vals))
        try:
            checked=[parse_decimal(f.value.value,profile).as_decimal() for f in vals] if valid else []
        except ContractError:
            checked=[]
        point=int(checked[0]>(checked[1] if len(checked)==2 else 0)) if checked else None
        entries[key]=dict(status="AVAILABLE" if checked else "UNAVAILABLE",point=point,
            reason="POSITIVE_OCF" if key=="F2" else "OCF_EXCEEDS_NET_PROFIT",
            evidence=[f.model_dump(mode="json") for f in vals])
    for key,ratio in (("F6","current_ratio"),("F8","gross_margin"),("F9","asset_turnover")):
        periods=(prior,current)
        if paired and key=="F6":
            periods=tuple(StockPeriod(as_of=p.end,fiscal_year=p.end.year) for p in periods)
        calc=[calculate(manifest,profile,ratio,p,public_development=public_development) for p in periods] if paired else []
        valid=len(calc)==2 and all(c["status"]=="AVAILABLE" for c in calc)
        if valid:
            valid={(i["currency"],i["unit_multiplier"],i["basis"]) for i in calc[0]["inputs"]}=={
                (i["currency"],i["unit_multiplier"],i["basis"]) for i in calc[1]["inputs"]}
        entries[key]=dict(status="AVAILABLE" if valid else "UNAVAILABLE",
                          reason="MATCHED_PERIOD_IMPROVEMENT" if valid else "COMPARABILITY_OR_INPUT_MISSING",
                          point=int(exact(calc[1])>exact(calc[0])) if valid else None,evidence=[c["sha256"] for c in calc])
    components=[dict(item=k,**v,basis=basis,prior=prior.model_dump(mode="json"),current=current.model_dump(mode="json"))
                for k,v in sorted(entries.items())]
    points=[c["point"] for c in components if c["point"] is not None]
    return dict(status="PARTIAL" if points else "UNAVAILABLE",manifest=manifest.sha256,basis=basis,components=components,
                earned=sum(points),available=len(points),interval=[sum(points),sum(points)+9-len(points)],
                full_score=sum(points) if len(points)==9 else None,label=None)


def assessment():
    return dict(status="POLICY_UNAPPROVED",score=None,grade=None,caps=None,aggregation=None)
