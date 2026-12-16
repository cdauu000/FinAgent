"""Deterministic §23.3 registry. Executable definitions have synthetic authority only."""
from fractions import Fraction
from typing import NamedTuple

from .contracts.analytics import AsReportedSnapshotManifest, Requirement
from .contracts.base import ContractError
from .contracts.context import StockPeriod
from .contracts.numeric import checked_add, checked_divide, checked_multiply, format_display, parse_decimal
from .manifest import manifest_hash
from .statements import TEMPLATE, fingerprint


class Definition(NamedTuple):
    numerator: tuple[str,...]
    denominator: tuple[str,...]
    divide_average: bool = False
    scope: str | None = None
    warning: str | None = None


# A minus sign is a subtract operator. @open is the exact opening stock date.
REGISTRY = {
    ("current_ratio","default"):Definition(("CurrentAssets",),("CurrentLiabilities",)),
    ("quick_ratio","default"):Definition(("CurrentAssets","-Inventory"),("CurrentLiabilities",)),
    ("quick_ratio","asset_sum"):Definition(("Cash","ShortInvestments","TotalReceivables"),("CurrentLiabilities",)),
    ("cash_ratio","default"):Definition(("Cash",),("CurrentLiabilities",)),
    ("cash_ratio","expanded"):Definition(("Cash","ShortInvestments"),("CurrentLiabilities",),warning="TERM_DEPOSITS_NOT_IMMEDIATE_CASH"),
    ("debt_ratio","default"):Definition(("Debt",),("Assets",)),
    ("debt_ratio","interest_bearing"):Definition(("InterestBearingDebt",),("Assets",)),
    ("debt_to_equity","default"):Definition(("Debt",),("Equity",)),
    ("debt_to_equity","interest_bearing"):Definition(("InterestBearingDebt",),("Equity",)),
    ("interest_coverage","default"):Definition(("Pretax","InterestMemo"),("InterestMemo",)),
    ("inventory_turnover","default"):Definition(("Cost",),("Inventory@open","Inventory"),True),
    ("receivables_turnover","default"):Definition(("Revenue",),("Receivables@open","Receivables"),True),
    ("receivables_turnover","total_receivables"):Definition(("Revenue",),("TotalReceivables@open","TotalReceivables"),True,
        warning="Chỉ số vòng quay đang được tính dựa trên Tổng các khoản phải thu (130) thay vì Phải thu khách hàng (131)"),
    ("asset_turnover","default"):Definition(("Revenue",),("Assets@open","Assets"),True),
    ("gross_margin","default"):Definition(("Gross",),("Revenue",)),
    ("net_margin","default"):Definition(("NetProfit",),("Revenue",)),
    ("roa","default"):Definition(("NetProfit",),("Assets",)),
    ("roa","average"):Definition(("NetProfit",),("Assets@open","Assets"),True),
    ("roe","default"):Definition(("NetProfit",),("Equity",),scope="separate"),
    ("roe","average"):Definition(("NetProfit",),("Equity@open","Equity"),True,scope="separate"),
    ("roe","parent_closing"):Definition(("ParentProfit",),("ParentEquity",),scope="consolidated"),
    ("roe","parent_average"):Definition(("ParentProfit",),("ParentEquity@open","ParentEquity"),True,scope="consolidated"),
    ("ocf_current_liabilities","default"):Definition(("Operating",),("CurrentLiabilities",)),
    ("ocf_total_assets","default"):Definition(("Operating",),("Assets",)),
}
FLOW = dict.fromkeys(("Pretax","InterestMemo","Sales","Returns","Cost","Revenue","Gross","NetProfit","ParentProfit",
                      "OperatingProfit","FinancialCost"),"B02") | {"Operating":"B03"}
SELECTORS = {"CurrentAssets":"100","CurrentLiabilities":"310","Inventory":"140","Cash":"110",
             "ShortInvestments":"120","Receivables":"131","TotalReceivables":"130","Assets":"280","Debt":"300",
             "Equity":"400","Pretax":"50","InterestMemo":"24","Cost":"11","Revenue":"10","Gross":"20",
             "NetProfit":"60","Operating":"20","InterestBearingDebt":"synthetic-interest-bearing",
             "ParentEquity":"synthetic-parent-equity","ParentProfit":"synthetic-parent-profit"}
AUTHORITY="CONTROLLED_SYNTHETIC_ONLY"
VERSION="1.0.0"
DEFINITIONS_SHA256=fingerprint([AUTHORITY,VERSION,TEMPLATE,SELECTORS,sorted((list(key),spec) for key,spec in REGISTRY.items())])


def operands(ratio,variant,period):
    spec=REGISTRY[(ratio,variant)]
    result=[]
    need_flow=any(term in FLOW for term in spec.numerator+spec.denominator)
    if need_flow and period.kind!="flow" or not need_flow and period.kind!="stock":
        raise ContractError("INCOMPATIBLE_PERIOD_KIND")
    for term in spec.numerator+spec.denominator:
        concept=term.lstrip("-").split("@")[0]
        exact_period=period
        if concept not in FLOW and period.kind=="flow":
            day=period.start if term.endswith("@open") else period.end
            exact_period=StockPeriod(as_of=day,fiscal_year=day.year)
        result.append(Requirement(concept=concept,period=exact_period))
    return result


def fact_for(manifest,required):
    if required not in manifest.requirements:
        return None,"MISSING"
    matches=[f for f in manifest.facts if f.concept==required.concept and f.period==required.period]
    statuses=[status for req,status in manifest.unresolved if req==required]
    if statuses:
        return None,statuses[0]
    if len(matches)!=1:
        return None,"CONFLICT" if matches else "MISSING"
    fact=matches[0]
    if (fact.entity!=manifest.entity or fact.scope!=manifest.scope or fact.snapshot.source.tenant_id.root!=manifest.tenant
            or fact.region.page.source!=fact.snapshot.source or fact.snapshot not in {r.snapshot for r in manifest.selected}
            or fact.statement!=FLOW.get(fact.concept,"B01")
            or Fraction(fact.multiplier.value)<=0
            or (fact.role!="memo" if fact.concept=="InterestMemo" else
                fact.role not in ("detail","opening","closing","movement","total"))):
        return None,"BLOCKED"
    return fact,None


def kernel_policy(manifest,profile,*,public_development=None,as_reported=None):
    profile_sha=fingerprint(profile.model_dump(mode="json"))
    if (manifest_hash(manifest)!=manifest.sha256 or manifest.definitions_sha256!=DEFINITIONS_SHA256
            or manifest.profile_sha256!=profile_sha):
        return False
    if isinstance(manifest,AsReportedSnapshotManifest):
        approval=as_reported
        return (approval is not None and approval.accepts_numeric_profile(profile) and len(manifest.selected)==1
                and manifest.selected[0].snapshot.source==approval.source and manifest.entity==approval.entity
                and manifest.tenant==approval.source.tenant_id.root and manifest.scope=="consolidated"
                and (manifest.template_sha256,manifest.rules_sha256,profile_sha,DEFINITIONS_SHA256)
                ==(approval.financial.template,approval.financial.rules,approval.financial.numeric_profile,approval.financial.definitions)
                and manifest.reporting==approval.cells[0].reporting
                and all(f.reporting==manifest.reporting and f.precision==manifest.reporting.pre_presentation_precision
                        and f.period==approval.period for f in manifest.facts))
    if profile.purpose!="synthetic" or as_reported is not None:
        return False
    if public_development is None:
        return manifest.tenant=="synthetic"
    approved=public_development.financial
    return (approved is not None and manifest.tenant==public_development.source.tenant_id.root
            and (manifest.template_sha256,manifest.rules_sha256,profile_sha,DEFINITIONS_SHA256)
            ==(approved.template,approved.rules,approved.numeric_profile,approved.definitions)
            and bool(manifest.selected)
            and all(r.snapshot.source==public_development.source for r in manifest.selected))


def reported_revenue_point(manifest,profile,period,*,public_development=None,concept="Revenue"):
    """Bind an exact admitted amount for controlled comparisons."""
    result=dict(manifest=manifest.sha256,concept=concept,definition=f"reported-{concept.lower()}-point-1",
                period=period.model_dump(mode="json"))
    if (concept not in ("Revenue","Gross","Cost","NetProfit","Pretax","OperatingProfit","Operating","FinancialCost",
                        "Inventory","TotalReceivables")
            or public_development is not None or not kernel_policy(manifest,profile)):
        result.update(status="POLICY_UNAPPROVED")
    else:
        fact,status=fact_for(manifest,Requirement(concept=concept,period=period))
        if status:
            result.update(status=status)
        elif fact.precision.kind!="exact" or any(
                release.snapshot==fact.snapshot and release.replaces is not None for release in manifest.selected):
            result.update(status="INCOMPATIBLE_REPORTING_CONTEXT")
        else:
            reference=dict(pin=fact.snapshot.sha256,revision=fact.snapshot.revision,statement=fact.statement,
                fact=fact.fact_id,support=fact.support,currency=fact.currency,unit_multiplier=fact.multiplier.value,
                basis=fact.basis,region=fact.region.model_dump(mode="json"))
            result.update(status="AVAILABLE",numerator=fact.value.value,denominator="1",inputs=[reference])
    return result | {"sha256":fingerprint(result)}


def calculate(manifest,profile,ratio,period,*,variant="default", applicability=None,public_development=None,as_reported=None):
    """The application supplies a manifest built by the authorized reader."""
    base=dict(ratio=ratio,variant=variant,definition_version=VERSION,authority=AUTHORITY,definition_catalog=DEFINITIONS_SHA256,
              manifest=manifest.sha256,profile=manifest.profile_sha256,period=period.model_dump(mode="json"))
    if as_reported is not None:
        if isinstance(manifest,AsReportedSnapshotManifest):
            base.update(authority=manifest.reporting.version,source=as_reported.source.model_dump(mode="json"),
                        reporting=manifest.reporting.model_dump(mode="json"))

    def result(status,reason,**details):
        payload=dict(base,status=status,reason=reason,value=None,display=None,label=None)|details
        return dict(payload,sha256=fingerprint(payload))

    if (not kernel_policy(manifest,profile,public_development=public_development,as_reported=as_reported)
            or as_reported is not None and (ratio,variant,period)!=(as_reported.ratio,"default",as_reported.period)):
        return result("POLICY_UNAPPROVED","MANIFEST_OR_DEFINITION_POLICY")
    spec=REGISTRY.get((ratio,variant))
    if spec is None:
        return result("POLICY_UNAPPROVED","UNREGISTERED_DEFINITION")
    if spec.scope and manifest.scope!=spec.scope:
        return result("INCOMPATIBLE_CONTEXT","BENEFICIAL_INTEREST_BASIS")
    # Applicability assertions are supplied only by the configured synthetic test policy.
    if applicability:
        flag, evidence=applicability
        outcomes={("inventory_turnover","inventory_immaterial"):"N_A",
                  ("asset_turnover","holding"):"NOT_MEANINGFUL",("net_margin","holding"):"NOT_MEANINGFUL",
                  ("receivables_turnover","intragroup_services"):"NOT_MEANINGFUL"}
        if evidence and (ratio,flag) in outcomes:
            return result(outcomes[ratio,flag],flag,applicability_evidence=evidence)
    try:
        required=operands(ratio,variant,period)
    except ContractError as error:
        return result("INCOMPATIBLE_CONTEXT",error.code)
    inputs=[fact_for(manifest,r) for r in required]
    unavailable=[dict(concept=r.concept,period=r.period.model_dump(mode="json"),status=status)
                 for r,(_,status) in zip(required,inputs) if status]
    if unavailable:
        status="MISSING" if all(x["status"]=="MISSING" for x in unavailable) else "BLOCKED"
        return result(status,"REQUIRED_INPUTS_UNAVAILABLE",unavailable=unavailable)
    facts=[f for f,_ in inputs]
    refs=[dict(pin=f.snapshot.sha256,revision=f.snapshot.revision,statement=f.statement,fact=f.fact_id,support=f.support,
               currency=f.currency,unit_multiplier=f.multiplier.value,basis=f.basis,
               region=f.region.model_dump(mode="json"),precision=f.precision.model_dump(mode="json")) for f in facts]
    if len({(f.currency,Fraction(f.multiplier.value),f.basis) for f in facts})!=1:
        return result("INCOMPATIBLE_CONTEXT","UNIT_OR_BASIS",inputs=refs)
    if len({f.snapshot.source for f in facts})!=len({f.snapshot for f in facts}):
        return result("INCOMPATIBLE_CONTEXT","MIXED_SOURCE_REVISIONS",inputs=refs)
    if len({f.snapshot for f in facts if f.period==period or f.period.kind=="stock" and period.kind=="flow" and f.period.as_of==period.end})!=1:
        return result("INCOMPATIBLE_CONTEXT","CLOSING_REVISION_MISMATCH",inputs=refs)
    if as_reported is None and any(f.precision.kind!="exact" for f in facts):
        return result("POLICY_UNAPPROVED","ROUNDED_SOURCE_POLICY_PENDING",inputs=refs)
    try:
        terms=spec.numerator+spec.denominator
        values=[]
        for fact,term in zip(facts,terms):
            signed=fact.value.as_decimal()
            if term.startswith("-") and signed:
                signed=signed.copy_negate()
            values.append(parse_decimal(format(signed,"f"),profile))
        totals=[]
        for series in (values[:len(spec.numerator)],values[len(spec.numerator):]):
            total=parse_decimal("0",profile)
            for value in series:
                total=checked_add(total,value,profile)
            totals.append(total)
        numerator,denominator=totals
        if spec.divide_average:
            denominator=checked_multiply(denominator,parse_decimal("0.5",profile),profile)
        if denominator.as_decimal()<=0:
            reason="NO_INTEREST_EXPENSE" if ratio=="interest_coverage" and denominator.as_decimal()==0 else "NONPOSITIVE_DENOMINATOR"
            return result("N_A",reason,inputs=refs)
        quotient=checked_divide(numerator,denominator,profile)
        percent=ratio in {"gross_margin","net_margin","roa","roe","ocf_total_assets"}
        shown=checked_multiply(quotient.value,parse_decimal("100",profile),profile) if percent else quotient.value
        return result("AVAILABLE","EXACT_REPORTED_INPUTS" if as_reported else "EXACT_INPUTS",value=quotient.value.value,display=format_display(shown,profile),
                      inexact=quotient.inexact,rounded=quotient.rounded,inputs=refs,numerator=numerator.value,
                      denominator=denominator.value,warning=spec.warning,
                      display_unit="percent" if percent else "multiple",
                      interpretation="PER_PERIOD" if period.kind=="flow" else "POINT_IN_TIME",
                      grade="B" if any(f.grade=="B" for f in facts) else "A")
    except ContractError as error:
        return result("NUMERIC_ERROR",error.code,inputs=refs)
