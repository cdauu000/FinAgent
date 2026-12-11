"""Reopen paired cell checkpoints and compute VAS candidate diagnostics before admission."""
import argparse
from datetime import date
import json
from pathlib import Path
import re

from check_b01_checkpoint import replay, replay_cells
from evidence_runs import new_run, save
from profile_b01_cells import load_run
from profile_public_ocr import ROOT, load_source
from finagent.b01_evidence import (annual_flow_columns, link_period_columns, mapped_flow_rows,
                                  printed_flow_formula, unscaled_vnd_flow_units)
from finagent.context_recovery import bind_annual_period
from finagent.contracts.base import ContractError
from finagent.contracts.context import SourcePrecision
from finagent.contracts.geometry import RegionRef
from finagent.contracts.identity import SourceRef
from finagent.contracts.native import LocaleProfile
from finagent.contracts.numeric import DecimalValue, checked_add, checked_multiply, parse_decimal
from finagent.contracts.ocr import CandidateSupport, EvidenceSupportSet, OcrCandidate, binding_digest, lineage_relation
from finagent.flow_policy import (DEDUCTIONS, FLOW_NUMERIC_PROFILE, RULES, SignConvention, bind_flow_roles,
                                  evaluate_column, policy_manifest, prepare_cell, recovery_operands)
from finagent.local_store import digest, read_bounded, safe_path, source_for, strict_json
from finagent.native_numbers import normalize
from finagent.table_structure import GROUPED_AMOUNT, assertion, folded, line_region


def pinned(path,pin):
    raw=read_bounded(safe_path(ROOT,path,must_exist=True),2_000_000,expected_root=ROOT)
    if digest(raw)!=pin:
        raise ContractError("VAS_FLOW_CHECKPOINT_PIN")
    return strict_json(raw,2_000_000)


def review_scope(report,source):
    if (report["source"]!=source.model_dump(mode="json") or report["engine"]!="tesseract-vie-eng"
            or not report["source_grants_revoked"] or not report["attempt_removed"]):
        raise ContractError("VAS_FLOW_REVIEW_SCOPE")


def audited_vas_basis(report,source,entity,year):
    """Use the signed report's consolidated opinion and exact standards statement."""
    review_scope(report,source)
    for page in (report,*report.get("related_pages",())):
        if page["ocr"]["status"]!="OK":
            continue
        item,(lines,_,_)=replay(page,Path(report["local_checkpoint_packet"]),source)
        headings=[i for i,line in enumerate(lines[:12]) if folded(" ".join(w[0] for w in line))==
                  "Y KIEN CUA KIEM TOAN VIEN"]
        if len(headings)!=1:
            continue
        start,=headings
        words=tuple(word for line in lines[start+1:start+10] for word in line)
        body=folded(" ".join(w[0] for w in words))
        if (body.startswith("THEO Y KIEN CUA CHUNG TOI, BAO CAO TAI CHINH HOP NHAT")
                and entity in body and f"NAM {year}," in body
                and "PHU HOP VOI CAC CHUAN MUC KE TOAN VIET NAM, CHE DO KE TOAN DOANH NGHIEP VIET NAM" in body
                and "VA CAC QUY DINH PHAP LY CO LIEN QUAN DEN VIEC LAP VA TRINH BAY BAO CAO TAI CHINH." in body):
            return line_region(item.region,[w[1] for w in words],"vas-flow-audit-opinion")
    return None


def flow_page(report,source):
    item,(lines,_,cells)=replay(report,Path(report["local_checkpoint_packet"]),source)
    first=next((i for i,line in enumerate(lines) if sum(bool(GROUPED_AMOUNT.fullmatch(w[0])) for w in line)>=2),len(lines))
    header=annual_flow_columns(lines,item.region,first)
    columns=link_period_columns(header,cells,item.input_raster)
    if header is None or header["statement"]!="B02" or len(columns)!=2:
        raise ContractError("VAS_FLOW_HEADER")
    rows=mapped_flow_rows(lines,item.region,cells,columns,header["statement"],item.input_raster.transform,
                          inspect_lexical_defects=True)
    return item,lines,cells,first,header,columns,rows


def note_proof(args,source,entity,required,name):
    report=load_run(*args)
    review_scope(report,source)
    matches=[]
    for page in (report,*report.get("related_pages",())):
        entry=page["ocr"]
        if entry["status"]!="OK" or "layout" not in entry["inspection_checkpoint"]:
            continue
        item,(lines,_,_)=replay(page,Path(report["local_checkpoint_packet"]),source)
        label=lambda line:folded(" ".join(w[0] for w in line))
        heading=" ".join(map(label,lines[:7]))
        if entity not in heading or "THUYET MINH BAO CAO TAI CHINH HOP NHAT" not in heading:
            continue
        for i,line in enumerate(lines):
            if re.sub(r"^\d{1,2}\.\s+","",label(line))!=required[0]:
                continue
            words=[w for part in lines[i:i+9] for w in part]
            text=label(words)
            if all(term in text for term in required[1:]):
                matches.append(dict(region=line_region(item.region,[w[1] for w in words],name).model_dump(mode="json"),
                    text_sha256=digest(text.encode())))
    if len(matches)!=1:
        raise ContractError("VAS_FLOW_VARIANT_NOTE_EVIDENCE")
    return matches[0]


def corresponding_figures(args,source,entity,prior_year,observed):
    """Support the five unchanged comparatives using both releases and two disclosure passages."""
    notes=(note_proof(args.corresponding_note,source,entity,
        ("THONG TIN SO SANH","THONG TIN SO SANH TRONG BAO CAO TAI CHINH HOP NHAT",
         "DUOI DANG DU LIEU TUONG UNG","CUA NAM TRUOC DUOC TRINH BAY NHU MOT PHAN KHONG THE TACH ROI"),
        "corresponding-figures"),
        note_proof(args.policy_exception,source,entity,
        ("(B) QUY DAU TU PHAT TRIEN","QUY DAU TU PHAT TRIEN TREN BAO CAO TAI CHINH RIENG DA KIEM TOAN",
         "LOI NHUAN SAU THUE CHUA PHAN PHOI","THAY DOI NAY DUOC AP DUNG PHI HOI TO TU NGAY PHE DUYET"),
        "prospective-fund-policy"))
    report=load_run(*args.prior_release)
    prior=SourceRef.model_validate(report["source"])
    review_scope(report,prior)
    if (prior==source or prior.tenant_id!=source.tenant_id or
            source_for(load_source(report["source_path"],prior.sha256,8_000_000),prior.tenant_id)!=prior):
        raise ContractError("VAS_FLOW_PRIOR_RELEASE_SCOPE")
    _,lines,_,first,header,_,rows=flow_page(report,prior)
    issuer=folded(" ".join(word[0] for line in lines[:first] for word in line))
    if header["current_year"]!=prior_year or not unscaled_vnd_flow_units(lines[:first],header) or entity not in issuer:
        raise ContractError("VAS_FLOW_PRIOR_RELEASE_SCOPE")
    by_concept={row["concept"]:row for row in rows}
    checks=[]
    for item in observed:
        if item["year"]!=prior_year:
            continue
        row=by_concept.get(item["concept"])
        if row is None:
            raise ContractError("VAS_FLOW_PRIOR_RELEASE_MAPPING")
        literal,ref=row["columns"][0]
        pin=digest(literal.strip().encode())
        checks.append(dict(concept=item["concept"],original_literal_sha256=pin,
            original_region=ref.model_dump(mode="json"),matches_comparative=pin==item["printed_literal_sha256"]))
    mandatory={concept for _,statement,target,terms in RULES if statement=="B02" for concept in (target,*(k for _,k in terms))}
    if {row["concept"] for row in checks}!=mandatory or not all(row["matches_comparative"] for row in checks):
        raise ContractError("VAS_FLOW_CORRESPONDING_FIGURE_MISMATCH")
    return dict(status="CORRESPONDING_FIGURES_MATCH_ORIGINAL",proposal="as-reported",original=prior.model_dump(mode="json"),
                checks=checks,note_proofs=notes)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ("layout","primary","secondary","context","census","crop-plan"):
        parser.add_argument("--"+flag,nargs=2,required=True)
    parser.add_argument("--basis-review",nargs=2,metavar=("RUN","SHA256"))
    for name in ("prior-release","corresponding-note","policy-exception"):
        parser.add_argument("--"+name,nargs=2,metavar=("RUN","SHA256"))
    args=parser.parse_args()
    if any((args.prior_release,args.corresponding_note,args.policy_exception)) and not all(
            (args.prior_release,args.corresponding_note,args.policy_exception)):
        parser.error("prior release and both note pins must be supplied together")
    layout,primary,secondary=(load_run(*getattr(args,name)) for name in ("layout","primary","secondary"))
    source=SourceRef.model_validate(layout["source"])
    crop,context,before=(pinned(*getattr(args,k)) for k in ("crop_plan","context","census"))
    if (any(doc["source"]!=layout["source"] for doc in (primary,secondary,crop,context,before))
            or any(not doc["source_grants_revoked"] or not doc["attempt_removed"]
                   for doc in (layout,primary,secondary))
            or (primary["engine"],secondary["engine"])!=("paddle-mobile","tesseract-vie-eng")
            or crop["layout_sha256"]!=args.layout[1]
            or source_for(load_source(layout["source_path"],source.sha256,8_000_000),source.tenant_id)!=source):
        raise ContractError("VAS_FLOW_CHECKPOINT_SCOPE")
    item,lines,cells,first,header,columns,rows=flow_page(layout,source)
    left,bundle=replay_cells(primary,Path(primary["local_checkpoint_packet"]),source)
    right,other=replay_cells(secondary,Path(secondary["local_checkpoint_packet"]),source)
    by_reading={o.item_id.root:o for o in right}
    ocr_profiles=tuple(bundle.numeric_profiles)
    if (len(ocr_profiles)!=1 or ocr_profiles!=tuple(other.numeric_profiles)
            or {o.item_id.root for o in left}!=set(by_reading)
            or set(by_reading)!=set(crop["items"])):
        raise ContractError("VAS_FLOW_PAIR_SET")
    ocr_profile,=ocr_profiles
    profile=FLOW_NUMERIC_PROFILE
    locale=LocaleProfile(locale="vi-VN")
    metadata={row["result"]["claim"]["field"]:row["result"] for row in context["questions"]
              if row["result"]["status"]=="VERIFIED_DOCUMENT_METADATA"}
    units=unscaled_vnd_flow_units(lines[:first],header)
    basis=audited_vas_basis(load_run(*args.basis_review),source,metadata["period"]["claim"]["entity"],
                            header["current_year"]) if args.basis_review else None
    by_concept={row["concept"]:row for row in rows}
    signs={}
    for concept,target,formula in (("Returns","Revenue","(10=01-02)"),("Cost","Gross","(20=10-11)")):
        if target in by_concept and (ref:=printed_flow_formula(lines,item.region,by_concept[target],formula)) is not None:
            signs[concept]=dict(formula=formula,region=ref.model_dump(mode="json"),status="OBSERVED_PRINTED_SUBTRACTION")
    observed,tokens,proof_inputs=[],{},[]
    for reading in left:
        key=reading.item_id.root
        peer,plan=by_reading[key],crop["items"][key]
        column=next(c for c in columns if c==plan["column"])
        i=columns.index(column)
        matching=tuple(r for r in rows if r["printed_code"]==plan["printed_code"]
                       and r["code_region"]==RegionRef.model_validate(plan["code_region"]))
        if len(matching)!=1:
            raise ContractError("VAS_FLOW_ROW_MAPPING:"+key+":"+",".join(r["printed_code"] for r in rows))
        row,=matching
        original=row["columns"][i][1]
        checks=dict(geometry=reading.region==peer.region,input=reading.input_sha256==peer.input_sha256,
            status=reading.status==peer.status=="READ",
            literal=(reading.raw_text or "").strip()==(peer.raw_text or "").strip(),
            lineage=lineage_relation(reading.ancestry,peer.ancestry,(*bundle.artifacts,*other.artifacts))
                =="DISTINCT_LINEAGE_METADATA")
        if not all(checks.values()):
            raise ContractError("VAS_FLOW_PAIR_MISMATCH:"+key+":"+",".join(k for k,v in checks.items() if not v))
        area=reading.region.bbox
        proposed=original.bbox
        if (max(proposed.x0,area.x0)>=min(proposed.x1,area.x1)
                or max(proposed.y0,area.y0)>=min(proposed.y1,area.y1)
                or reading.region.page!=original.page or reading.region.space!=original.space):
            raise ContractError("VAS_FLOW_CROP_ANCHOR")
        literal=reading.raw_text.strip()
        token=normalize(literal,role="amount",locale=locale,profile=profile)
        if token.status!="NUMERIC":
            raise ContractError("VAS_FLOW_PAIR_NON_NUMERIC")
        if token!=normalize(literal,role="amount",locale=locale,profile=ocr_profile):
            raise ContractError("VAS_FLOW_NUMERIC_INTERPRETATION_CHANGED")
        binding=next(b for _,_,b in cells if b.column_id==column["column_id"])
        binding=binding.model_copy(update={"row_id":row["row"].region_id.root})
        binding=bind_annual_period(binding,metadata["period"],column,
                    RegionRef.model_validate(header["evidence"]["endpoint"]),date.fromisoformat(header["current_endpoint"]))
        binding=bind_flow_roles(binding,header["statement"],row,column,original)
        currency=metadata["currency"]["claim"]
        if currency["scope"]!=binding.scope or currency["source"]!=layout["source"] or binding.currency not in (None,currency["value"]):
            raise ContractError("VAS_FLOW_CURRENCY_SCOPE")
        updates={"currency":currency["value"],
                 "precision":SourcePrecision(kind="unknown",display_increment=None,evidence_refs=())}
        evidence=[assertion("currency","document",RegionRef.model_validate(currency["region"]),currency["value"])]
        if units:
            if binding.unit_multiplier is not None and binding.unit_multiplier.as_decimal()!=1:
                raise ContractError("VAS_FLOW_SCALE_CONFLICT")
            updates["unit_multiplier"]=DecimalValue(value="1",scale=0)
            evidence.append(assertion("unit_multiplier","column",units[i],"1"))
        if basis:
            if binding.basis not in (None,"VAS"):
                raise ContractError("VAS_FLOW_BASIS_CONFLICT")
            updates["basis"]="VAS"
            evidence.append(assertion("basis","document",basis,"VAS"))
        binding=binding.model_copy(update=updates|{
            "ambiguities":tuple(f for f in binding.ambiguities if f not in updates or f=="precision"),
            "evidence":(*binding.evidence,*evidence)})
        binding=type(binding).model_validate(binding.model_dump(warnings="error"))
        concept=row["concept"]
        year=binding.period.fiscal_year
        tokens.setdefault(year,{})[concept]=parse_decimal(token.number.value.value,profile)
        previous=next(c["operands"][concept] for c in before["observed"] if c["period_year"]==year)
        literal_pin=digest(literal.encode())
        observed.append(dict(item_id=key,concept=concept,year=year,printed_literal_sha256=literal_pin,
            prior_literal_sha256=previous["literal_sha256"],literal_changed=literal_pin!=previous["literal_sha256"],
            readings=[dict(id=o.reading_id.root,raw_sha256=digest(o.raw_text.encode())) for o in (reading,peer)],
            crop=reading.region.model_dump(mode="json"),
            input_sha256=reading.input_sha256,binding=binding.model_dump(mode="json")))
        proof_inputs.append((row,binding,reading,peer,token.number))
    outcomes={}
    for year,values in sorted(tokens.items()):
        results=[]
        for name,statement,target,terms in RULES:
            if statement!=header["statement"]:
                continue
            operands=(target,*(key for _,key in terms))
            absent=tuple(key for key in operands if key not in values)
            if absent:
                results.append(dict(rule=name,status="MISSING",operands=absent))
                continue
            if any(values[key].as_decimal()<0 for key in set(operands)&DEDUCTIONS):
                raise ContractError("VAS_FLOW_SIGN_HYPOTHESIS_UNSUPPORTED")
            total=DecimalValue(value="0",scale=0)
            for sign,key in terms:
                total=checked_add(total,checked_multiply(values[key],DecimalValue(value=str(sign),scale=0),profile),profile)
            results.append(dict(rule=name,status="PASS" if total.as_decimal()==values[target].as_decimal()
                                else "CONFLICTING",operands=operands))
        outcomes[year]=dict(results=results,recovery_dependencies=recovery_operands(results))
    run=new_run(ROOT,"m7")
    blockers=["OWNER_ACTIVATION","F6_ADMISSION_AUTHORITY"]
    if set(signs)!=set(DEDUCTIONS):
        blockers.insert(0,"SIGN_CONVENTION_EVIDENCE")
    if not units:
        blockers.insert(0,"SOURCE_SCALE_EVIDENCE")
    if basis is None:
        blockers.insert(0,"ACCOUNTING_BASIS_EVIDENCE")
    entity=metadata["period"]["claim"]["entity"]
    variant=corresponding_figures(args,source,entity,header["prior_year"],observed) if args.prior_release else None
    if variant is None:
        blockers.insert(0,"REPORTING_VARIANT_EVIDENCE")
    prepared=[]
    if variant is not None and len(blockers)==2:
        artifacts=(*bundle.artifacts,*other.artifacts)
        for row,binding,reading,peer,number in proof_inputs:
            if binding.period.fiscal_year!=header["prior_year"]:
                continue
            candidate=OcrCandidate(candidate_id=reading.item_id.root,region=reading.region,binding=binding,
                numeric_profile=profile.profile_id,number=number,reading_ids=(reading.reading_id,peer.reading_id))
            supports=tuple(CandidateSupport(reading_id=o.reading_id,region=o.region,binding_sha256=binding_digest(binding),
                number=normalize(o.raw_text.strip(),role="amount",locale=locale,profile=profile).number,
                ancestry=o.ancestry) for o in (reading,peer))
            proof=EvidenceSupportSet(candidate=candidate,path="ocr",supports=supports,native_evidence=(),human_evidence=None)
            concept=row["concept"]
            convention=(SignConvention("positive",assertion("row_role","row",RegionRef.model_validate(signs[concept]["region"]),
                f"{concept}:ordinary-print:positive")) if concept in DEDUCTIONS else None)
            prepared.append(prepare_cell(proof,profile,artifacts,entity=entity,reporting_variant=variant["proposal"],
                statement_period=binding.period,printed_code=row["printed_code"],printed_label=row["source_label"],
                code_ref=assertion("row_role","row",row["code_region"],binding.row_role).evidence,
                label_ref=assertion("concept","row",row["label_region"],row["source_label"]).evidence,convention=convention))
        if evaluate_column(prepared,"B02",profile)!=tuple(outcomes[header["prior_year"]]["results"]):
            raise ContractError("VAS_FLOW_POLICY_REPLAY_DIVERGED")
    report=dict(source=layout["source"],inputs=vars(args),bindings=observed,diagnostics=outcomes,
        ocr_numeric_profile=ocr_profile.model_dump(mode="json"),policy_numeric_profile=profile.model_dump(mode="json"),
        printed_sign_conventions=signs,variant_evidence=variant,
        executable_preflight=dict(operands=len(prepared),admitted=any(cell.proof.admitted for cell in prepared)),
        sign_interpretation="printed subtraction applies to the positive literals in the paired observations; no reversal inferred",
        blockers=blockers,
        independent_readings=len(observed),financial_admission=False,oracle_used=False)
    save(run,"VAS_FLOW_CANDIDATE_CHECKPOINT.json",report)
    sources=("flow_policy","b01_evidence","table_structure","context_recovery","native_numbers","statements",
             "financial_validation","contracts/numeric","contracts/ocr")
    executable=dict(policy=policy_manifest(profile),source=layout["source"],requested_statement="B02",requested_year=2024,
        source_code_pins={path:digest((ROOT/path).read_bytes()) for path in
                          (*(f"src/finagent/{name}.py" for name in sources),"tools/check_vas_flow.py")},
        candidate_checkpoint_sha256=digest((run/"VAS_FLOW_CANDIDATE_CHECKPOINT.json").read_bytes()),
        broader_B03_activation=False,operands=sorted(c["item_id"] for c in observed if c["year"]==2024),
        requested_action="review candidate policy for exact source/period after blockers close; no grants minted",
        admission="F.6 unchanged and not executed",missing_evidence=report["blockers"])
    save(run,"VAS_FLOW_EXECUTABLE_POLICY.json",executable)
    print(run.relative_to(ROOT),digest((run/"VAS_FLOW_EXECUTABLE_POLICY.json").read_bytes()),json.dumps(outcomes))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
