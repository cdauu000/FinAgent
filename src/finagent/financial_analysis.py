"""Per-period comparison and F-Score components, with explicit policy gates."""
from fractions import Fraction

from .contracts.analytics import Requirement
from .contracts.base import ContractError
from .contracts.context import StockPeriod
from .contracts.numeric import checked_divide,parse_decimal
from .financial_kernel import calculate,fact_for,kernel_policy,reported_revenue_point
from .statements import fingerprint


def comparable(periods):
    if not periods or len({p.kind for p in periods})!=1:
        return False
    if periods[0].kind=="stock":
        dates=[p.as_of for p in periods]
        return (len({(d.month,d.day) for d in dates})==1 and
                all(a.year+1==b.year for a,b in zip(dates,dates[1:])) and
                all(a.fiscal_year+1==b.fiscal_year for a,b in zip(periods,periods[1:])))
    first=periods[0]
    if first.period_type not in ("annual","quarter","other"):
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
