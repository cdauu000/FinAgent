"""F.6 evaluation for the closed synthetic statement template."""
import json

from .b01_evidence import B01_TEMPLATE, B003_DEPENDENCIES, B003_ROWS
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.native import LocaleProfile
from .contracts.numeric import parse_integer
from .contracts.ocr import EvidenceSupportSet, lineage_relation
from .native_numbers import normalize
from .p0_grade_b import approved_candidate
from .public_development import AsReportedApproval, ReportedFlowApproval
from .statements import COLUMNS, EQUATIONS, POLICY, ROWS, SUPPLEMENTAL_ROWS, TEMPLATE, fingerprint, validate_rules
from .symbol_evidence import checkpoint_reading, rebuild_symbol_proof


def verify_reported_symbol_evidence(proof, originals, pins, *, cell, crop_sha256, item_id,
                                    registry, profile, independent, independent_pins, independent_registry,
                                    execution, authorizer, committed=False):
    """Validate one Tesseract reading against its pixels and a distinct Paddle reading."""
    from .public_development import AS_REPORTED

    source=cell.page.source
    if (execution.tenant_id!=source.tenant_id or execution.source_tier!="public"
            or execution.semantic_policy.root!=(AS_REPORTED if committed else "public-native-development")):
        raise ContractError("SYMBOL_VERIFICATION_SCOPE")
    requirements=[(source.source_id.root,operation) for operation in ("read","review")]
    if committed:
        requirements.extend(("ocr-dispatch-"+packet["dispatch"],"ocr-consume") for packet in (pins,independent_pins))
    for resource,operation in requirements:
        require_current_authorization(execution,resource,operation,authorizer)
    scope=dict(cell=cell,crop_sha256=crop_sha256,item_id=item_id,registry=registry,committed=committed)
    verified=rebuild_symbol_proof(originals,pins,profile=profile,**scope)
    if verified!=proof:
        raise ContractError("SYMBOL_PROOF_MISMATCH")
    peer_item,peer=checkpoint_reading(independent,independent_pins,engine="paddle-mobile",
                                      **(scope | {"registry":independent_registry}))
    artifact_ids={verified.recognizer.artifact_id,peer.ancestry.artifact_id}
    artifacts=tuple(a for a in registry.artifacts if a.artifact_id in artifact_ids)
    if tuple(a.model_dump(exclude={"rights_status"}) for a in artifacts)!=tuple(
            a.model_dump(exclude={"rights_status"}) for a in independent_registry.artifacts if a.artifact_id in artifact_ids):
        raise ContractError("SYMBOL_REGISTRY_LINEAGE_MISMATCH")
    if (peer_item.input_raster!=verified.raster or peer.reading_id.root==verified.reading_id
            or lineage_relation(verified.recognizer,peer.ancestry,artifacts)!="DISTINCT_LINEAGE_METADATA"):
        raise ContractError("SYMBOL_INDEPENDENT_SUPPORT")
    candidate=normalize(peer.raw_text,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
    if (peer.raw_text.strip()!=verified.reconstructed_literal or candidate.status!="NUMERIC"
            or candidate.number.value!=verified.normalized.number.value):
        raise ContractError("SYMBOL_LITERAL_CONFLICT")
    for resource,operation in requirements:
        require_current_authorization(execution,resource,operation,authorizer)
    return verified


def ocr_eligibility_issue(proof, registry, authority_issue="OCR_GRADE_AUTHORITY_MISSING"):
    """Return the earliest unmet F.6 gate for the P0 OCR evidence consumer."""
    binding=proof.candidate.binding
    if proof.path!="ocr" or binding.state!="RESOLVED":
        return "OCR_CONTEXT_UNRESOLVED"
    if (binding.statement_id!="B02" or binding.concept!="Gross" or binding.column_id not in COLUMNS
            or binding.scope!="separate" or binding.currency!="VND" or binding.unit_multiplier.value!="1"
            or binding.measure!="amount" or binding.precision.kind!="exact" or binding.period.kind!="flow"):
        return "OCR_CONTEXT_OUT_OF_SCOPE"
    if {e.asserted_value for e in binding.evidence if e.field=="period"}!={f"{binding.period.start}/{binding.period.end}"}:
        return "OCR_CONTEXT_EVIDENCE_MISMATCH"
    if proof.candidate.number.value is None or proof.candidate.number.mark!="NUMERIC":
        return "OCR_MARK_UNSUPPORTED"
    if len(proof.supports)!=2:
        return "OCR_SUPPORT_INCOMPLETE"
    left,right=(reading.ancestry for reading in proof.supports)
    if (left.cache_parent_reading_id or right.cache_parent_reading_id
            or lineage_relation(left,right,registry.artifacts)!="DISTINCT_LINEAGE_METADATA"):
        return "OCR_SUPPORT_ANCESTRY_UNPROVEN"
    if authority_issue is not None:
        return authority_issue
    return None if approved_candidate(proof) else "OCR_GRADE_CANDIDATE_SCOPE"


def supported(row, observed, profile, human_ref=None, *, ocr_proofs=(), as_reported=False):
    """Reconcile the proposed number, its source literal and its exact evidence."""
    if not row["clean"] or not observed or not row["support"]:
        return False
    try:
        proof = EvidenceSupportSet.model_validate_json(json.dumps(row["support"]))
        candidate = proof.candidate
        binding = candidate.binding
        number = normalize(observed["raw_text"], role="amount", locale=LocaleProfile(locale="vi-VN"), profile=profile)
        has_evidence=(proof.path=="native" and any(e.evidence_id==row["id"] for e in proof.native_evidence)
                      or proof.path=="human" and human_ref is not None and proof.human_evidence.review_ref==human_ref
                      or proof.path=="ocr" and fingerprint(row["support"]) in ocr_proofs)
        return (has_evidence and number.status == "NUMERIC"
                and number.model_dump(mode="json") == row["token"] and candidate.number == number.number
                and candidate.numeric_profile == profile.profile_id and (
                    binding.state == "RESOLVED" or as_reported and proof.path=="ocr"
                    and binding.state=="AMBIGUOUS" and binding.ambiguities==("precision",))
                and binding.model_dump(mode="json") == row["context"]
                and row["concept"] == binding.concept and row["statement"] == binding.statement_id
                and row["column"] == binding.column_id and candidate.candidate_id == observed["span_id"] == row["id"]
                and candidate.region.model_dump(mode="json") == observed["region"]
                and parse_integer(str(int(number.number.value.value) * int(binding.unit_multiplier.value)), profile).value == row["scaled"])
    except (ValueError, TypeError, KeyError):
        return False


def dimensions(row, *, stock_flow_pair=False):
    ctx = row["context"]
    period = ctx["period"]
    time = (period.get("as_of") or period.get("end")) if stock_flow_pair else period
    return fingerprint([ctx["source"], row["entity"], ctx["scope"], time, ctx["currency"],
                        ctx["unit_multiplier"], ctx["basis"], ctx["measure"], ctx["precision"]["kind"]])


def exact_sum(target, terms, profile):
    try:
        total=0
        for sign,value in terms:
            total=int(parse_integer(str(total+sign*int(value)),profile).value)
        return ("PASS","EXACT_SUM") if total==int(target) else ("FAIL","UNBALANCED")
    except ContractError:
        return "FAIL","INTERMEDIATE_OVERFLOW"


def evaluate_reported(observations, candidates, profile, *, ocr_proofs, approval=None, registry=None):
    """F.6 compares only the observed operands in the authorized statement column."""
    if not isinstance(approval,AsReportedApproval):
        raise ContractError("AS_REPORTED_APPROVAL_REQUIRED")
    rows={row["concept"]:row for row in candidates}
    observed={o["span_id"]:o for o in observations}
    flow=isinstance(approval,ReportedFlowApproval)
    expected={c.context.concept for c in approval.cells} if flow else set(B003_ROWS)
    if (set(rows)!=expected or len(rows)!=len(candidates) or len(observed)!=len(rows)
            or len({dimensions(row) for row in candidates})!=1
            or any(not supported(r,observed.get(r["id"]),profile,ocr_proofs=ocr_proofs,as_reported=True) for r in candidates)):
        raise ContractError("AS_REPORTED_DEPENDENCY_INCOMPLETE")
    if flow:
        rules=evaluate_reported_flow(rows,profile,approval,registry)
    else:
        rules=[]
        for rule,(target,*terms) in B003_DEPENDENCIES.items():
            outcome,reason=exact_sum(rows[target]["scaled"],((1,rows[term]["scaled"]) for term in terms),profile)
            rules.append(dict(rule=rule,version=B01_TEMPLATE,column=rows[target]["column"],affected_scope="B01",
                inputs=[rows[c]["id"] for c in (target,*terms)],outcome=outcome,reason=reason,dependencies=[target,*terms]))
    if any(rule["outcome"]!="PASS" for rule in rules):
        raise ContractError("AS_REPORTED_B004_UNBALANCED" if flow else "AS_REPORTED_B003_UNBALANCED")
    facts=[dict(candidate_id=row["id"],concept=row["concept"],column=row["column"],policy=approval.output_policy,
        statement=row["statement"],value=row["scaled"],entity=row["entity"],context=row["context"],
        reporting=row["reporting"],support_sha256=fingerprint(row["support"]),grade="B") for row in candidates]
    return dict(facts=facts,issues=[],rules=rules,repairs=[],blocked=[],status="VERIFIED")


def evaluate_reported_flow(rows,profile,approval,registry):
    from .flow_policy import SignConvention, evaluate_column, prepare_cell

    if registry is None:
        raise ContractError("VAS_B02_REGISTRY_REQUIRED")
    mandatory={"B004.revenue":("Revenue","Sales","Returns"),
               "B004.gross":("Gross","Revenue","Cost")}
    if (set(rows)!={key for keys in mandatory.values() for key in keys}
            or any(cell.context.source!=approval.source or cell.region.page.source!=approval.source
                   for cell in approval.cells)):
        raise ContractError("VAS_B02_ADMITTED_SCOPE")
    prepared=[]
    for cell in approval.cells:
        row=rows[cell.context.concept]
        proof=EvidenceSupportSet.model_validate_json(json.dumps(row["support"]))
        if (proof.path!="ocr" or proof.candidate.binding!=cell.context or proof.candidate.region!=cell.region
                or row["code"]!=cell.printed_code or row["entity"]!=approval.entity
                or row["reporting"]!=cell.reporting.model_dump(mode="json")):
            raise ContractError("VAS_B02_ADMITTED_SCOPE")
        code=tuple(e.evidence for e in cell.context.evidence if e.field=="row_role" and e.level=="row")
        label=tuple(e.evidence for e in cell.context.evidence if e.field=="concept" and e.level=="row")
        if len(code)!=1 or len(label)!=1:
            raise ContractError("VAS_FLOW_ROW_MAPPING")
        convention=SignConvention("positive",cell.convention) if cell.convention is not None else None
        value=prepare_cell(proof,profile,registry.artifacts,entity=approval.entity,reporting_variant="as-reported",
            statement_period=approval.period,printed_code=cell.printed_code,printed_label=cell.printed_label,
            code_ref=code[0],label_ref=label[0],convention=convention)
        if value.scaled.value!=row["scaled"] or value.economic!=value.printed:
            raise ContractError("VAS_B02_ECONOMIC_SCOPE")
        prepared.append(value)
    evaluated=evaluate_column(prepared,"B02",profile)
    if (len(evaluated)!=len(mandatory)
            or {result["rule"]:tuple(result["operands"]) for result in evaluated}!=mandatory):
        raise ContractError("VAS_B02_RULE_SET_INCOMPLETE")
    rules=[]
    for result in evaluated:
        dependencies=list(result["operands"])
        outcome="PASS" if result["status"]=="PASS" else "FAIL"
        rules.append(dict(rule=result["rule"],version=approval.template,column=rows[dependencies[0]]["column"],
            affected_scope="B02",inputs=[rows[c]["id"] for c in dependencies],outcome=outcome,
            reason="EXACT_SUM" if outcome=="PASS" else result["status"],dependencies=dependencies))
    return rules


def evaluate(observations, candidates, mapping_issues, profile, *, human_ref=None, ocr_proofs=()):
    validate_rules(EQUATIONS)
    by_id = {o["span_id"]: o for o in observations}
    if len(by_id)!=len(observations):
        raise ContractError("DUPLICATE_OBSERVATION_ID")
    issues = list(mapping_issues)
    groups, facts, rules, repairs = {}, [], [], []
    for row in candidates:
        groups.setdefault((row["statement"], row["column"], row["concept"]), []).append(row)
    blocked = set()
    def record(name, col, scope, keys, outcome, reason, dependencies=()):
        refs = [r["id"] for key in keys for r in groups.get(key, ())]
        rules.append(dict(rule=name, version=TEMPLATE, column=col, affected_scope=scope, inputs=refs,
                          mandatory_for=scope, dependencies=list(dependencies), outcome=outcome,
                          preconditions=["unique_observed_inputs", "compatible_context"], reason=reason))
        if outcome=="FAIL" and refs:
            repairs.append(dict(action="REVIEW_OBSERVED_GROUP", rule=name, column=col, candidates=refs[:16],
                                reason=reason, auto_selected=False))

    for key, choices in groups.items():
        if len(choices) != 1 or not supported(choices[0], by_id.get(choices[0]["id"]), profile,human_ref,ocr_proofs=ocr_proofs):
            blocked.add(key)
            ids = [r["id"] for r in choices]
            issues.append(dict(reason="DUPLICATE_OR_UNSUPPORTED", key=key, observed=ids))
            repairs.append(dict(action="REVIEW_OBSERVED", key=key, candidates=ids[:16], auto_selected=False))

    for col in COLUMNS:
        for scope in ROWS:
            keys = [k for k in groups if k[:2] == (scope,col)]
            if (len({dimensions(groups[k][0],stock_flow_pair=scope=="B01") for k in keys}) > 1 or
                    any(i.get("scope") in (scope,"UNKNOWN") and i["reason"] != "MISSING_CELL" for i in mapping_issues)):
                blocked.update(keys)
                issues.append(dict(reason="CONTEXT_OR_LAYOUT_CONFLICT", scope=scope, column=col))
        failed_groups = []
        for name, scope, target, terms in EQUATIONS:
            keys = [(scope,col,concept) for concept in (target, *(term for _,term in terms))]
            if name.startswith(("B005","B006")) and not any(k in groups for k in keys if k[2]!="Gross"):
                record(name,col,"extended_profit_group",keys,"NOT_EVALUATED","EXTENDED_GROUP_INPUTS_ABSENT")
                continue
            if any(k not in groups or k in blocked for k in keys):
                outcome, reason = "NOT_EVALUATED", "MISSING_OR_UNSUPPORTED_INPUT"
            else:
                operands=((sign,groups[key][0]["scaled"]) for (sign,_),key in zip(terms,keys[1:],strict=True))
                outcome,reason=exact_sum(groups[keys[0]][0]["scaled"],operands,profile)
            record(name,col,scope,keys,outcome,reason,[k[2] for k in keys])
            if outcome != "PASS":
                failed_groups.append((scope,keys))
                blocked.update(keys)
        for scope, keys in failed_groups:
            if scope == "B01":
                blocked.update(k for k in groups if k[:2] == (scope,col))
            else:
                blocked.update(keys)
        # Dependencies of a blocked subtotal/child propagate through the connected accounting group.
        for _ in range(len(EQUATIONS)):
            previous = len(blocked)
            for _,scope,target,terms in EQUATIONS:
                output=(scope,col,target)
                if output in groups and any((scope,col,c) in blocked for _,c in terms):
                    blocked.add(output)
            if len(blocked) == previous:
                break
        pair = [("B01",col,"Cash"), ("B03",col,"ClosingCash")]
        comparable = all(k in groups and k not in blocked for k in pair)
        comparable = comparable and len({dimensions(groups[k][0],stock_flow_pair=True) for k in pair}) == 1
        cash = "NOT_EVALUATED" if not comparable else "PASS" if len({groups[k][0]["scaled"] for k in pair})==1 else "FAIL"
        record("C001",col,"cash_reconciliation",pair,cash,"EXACT_DATE_PAIR" if comparable else "NO_COMPATIBLE_PAIR",["B003","B008"])
        profit=[("B01",col,"PeriodProfit"),("B02",col,"NetProfit"),("TM14",col,"NoteProfit")]
        comparable=all(k in groups and k not in blocked and groups[k][0]["context"]["period"]["kind"]=="flow"
                       for k in profit)
        comparable=comparable and len({dimensions(groups[k][0]) for k in profit})==1
        outcome="NOT_EVALUATED" if not comparable else "PASS" if len({groups[k][0]["scaled"] for k in profit})==1 else "FAIL"
        record("C002",col,"profit_reconciliation",profit,outcome,
               "MATCHED_FLOW" if comparable else "TM14_AND_MATCHED_MOVEMENT_INTERVAL_REQUIRED",["B003","TM14","420b_flow_interval"])
        missing = [(scope,col,name) for scope,rows in ROWS.items() for name,(_,role) in rows.items()
                   if role != "memo" and (scope,name) not in SUPPLEMENTAL_ROWS and (scope,col,name) not in groups]
        incomplete=sorted(set(missing)|{k for k in blocked if k[1]==col})
        record("F004",col,"complete_synthetic_template",incomplete,"NOT_EVALUATED" if incomplete else "PASS",
               "REQUIRED_ROWS_MISSING_OR_BLOCKED" if incomplete else "DECLARED_ROWS_PRESENT",[".".join(k) for k in incomplete])

    for key, choices in groups.items():
        if key not in blocked:
            row = choices[0]
            facts.append(dict(candidate_id=row["id"], concept=row["concept"], column=row["column"],
                              namespace="controlled-synthetic-m3",policy=POLICY,
                              statement=row["statement"], value=row["scaled"], entity=row["entity"],
                              context=row["context"], support_sha256=fingerprint(row["support"]), grade="B"))
    complete=not issues and not blocked and all(r["outcome"] in ("PASS","NOT_APPLICABLE") for r in rules)
    return dict(facts=facts, issues=issues, rules=rules, repairs=repairs,
                blocked=sorted(blocked), status="VERIFIED" if complete and facts else "PARTIAL" if facts else "REJECTED")
