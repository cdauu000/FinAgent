"""Retrieve and verify document metadata from exact, local DEV OCR checkpoints."""
import argparse
from datetime import date
import re
import time
import uuid
from pathlib import Path

from check_b01_checkpoint import replay
from evidence_runs import new_run, save
from profile_b01_cells import load_run
from profile_public_ocr import ROOT, load_source
from finagent.agent_core import LocalAgent
from finagent.b01_evidence import annual_flow_columns, link_period_columns
from finagent.context_recovery import ContextSpan, ScopedContextRecovery, bind_annual_period
from finagent.contracts.base import ContractError
from finagent.contracts.execution import Deadline, ExecutionContext
from finagent.contracts.geometry import RegionRef
from finagent.contracts.identity import SourceRef
from finagent.local_store import ControlledAuthorizer, source_for
from finagent.table_structure import GROUPED_AMOUNT, folded, line_region


SECTION = re.compile(r"^(?:\d{1,2}[.)]|\d{1,2}\.\d{1,2}\.?)\s+[A-Z]")


def cause_excerpts(lines, region):
    """Rebuild one explicit rationale from neighboring OCR lines in the same column."""
    def bounds(words):
        return line_region(region,[word[1] for word in words],"note-line-proof").bbox

    restored=[]
    for line in lines:
        if len(line)==1 and restored:
            word,=line
            box=word[1].bbox
            previous=bounds(restored[-1])
            if (previous.contains(box) and all(box.x1<=w[1].bbox.x0 or box.x0>=w[1].bbox.x1 for w in restored[-1])):
                restored[-1]=tuple(sorted((*restored[-1],word),key=lambda w:w[1].bbox.x0))
                continue
        restored.append(line)
    for index,(left,center,right) in enumerate(zip(restored,restored[1:],restored[2:])):
        _,marker,reason=folded(" ".join(w[0] for w in center)).partition(". LY DO ")
        if not marker or "." in reason:
            # A complete standalone note already has its own citation.
            continue
        boxes=tuple(map(bounds,(left,center,right)))
        if any(abs(a.x0-b.x0)>max(a.height,b.height) or b.y1>a.y1 or a.y0-b.y1>max(a.height,b.height)
               for a,b in zip(boxes,boxes[1:])):
            continue
        start=max((n+1 for n,w in enumerate(left) if w[0].endswith(".")),default=0)
        end=next((n+1 for n,w in enumerate(right) if w[0].endswith(".")),None)
        if end is None or start>=len(left):
            continue
        words=(*left[start:],*center,*right[:end])
        excerpt=line_region(region,[w[1] for w in words],f"note-cause-{index}")
        yield ContextSpan(" ".join(w[0] for w in words),excerpt,"document")


def note_spans(pins, source, issuer, scope, *, causal=False):
    expected_scope={"consolidated":"THUYET MINH BAO CAO TAI CHINH HOP NHAT",
                    "separate":"THUYET MINH BAO CAO TAI CHINH RIENG"}[scope]
    emitted=set()
    for identifier,sha in pins:
        report=load_run(identifier,sha)
        if (SourceRef.model_validate(report["source"])!=source or report["engine"]!="tesseract-vie-eng"
                or not report["source_grants_revoked"] or not report["attempt_removed"]):
            raise ContractError("CONTEXT_CHECKPOINT_SCOPE")
        if source_for(load_source(report["source_path"],source.sha256,8_000_000),source.tenant_id)!=source:
            raise ContractError("CONTEXT_CHECKPOINT_SOURCE")
        for page in (report,*report["related_pages"]):
            item,(lines,_,_)=replay(page,Path(report["local_checkpoint_packet"]),source)
            if page["page"] in emitted:
                raise ContractError("CONTEXT_CHECKPOINT_SCOPE")
            emitted.add(page["page"])
            texts=[" ".join(word[0] for word in line) for line in lines]
            top=folded(" ".join(texts[:9]))
            if issuer not in top or expected_scope not in top:
                continue
            if causal:
                yield from cause_excerpts(lines[9:],item.region)
            previous=None
            section,heading=None,""
            for index,(line,text) in enumerate(zip(lines,texts,strict=True)):
                normalized=folded(text)
                if index<9 or len(text)<3:
                    continue
                if SECTION.match(normalized):
                    section=line_region(item.region,[w[1] for w in line],f"note-heading-{index}")
                    heading=text
                if previous and previous[0]==index-1 and (
                        normalized.startswith(("VA KET THUC","DEN NGAY","MUC DICH LAP"))
                        or normalized.startswith("THUC NGAY ") and folded(previous[1]).endswith(" VA KET")):
                    first,joined=previous
                    region=line_region(item.region,[w[1] for row in lines[first:index+1] for w in row],f"note-context-{first}-{index}")
                    yield ContextSpan(joined+" "+text,region,"document",section,heading)
                region=line_region(item.region,[w[1] for w in line],f"note-context-{index}")
                yield ContextSpan(text,region,"document",section,heading)
                previous=index,text


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initial",nargs=2,action="append",required=True,metavar=("RUN_ID","SHA256"))
    parser.add_argument("--related",nargs=2,action="append",default=[],metavar=("RUN_ID","SHA256"))
    parser.add_argument("--flow-table",nargs=2,action="append",default=[],metavar=("RUN_ID","SHA256"))
    parser.add_argument("--issuer",required=True)
    parser.add_argument("--scope",required=True,choices=("separate","consolidated"))
    parser.add_argument("--question",action="append",required=True)
    args=parser.parse_args()
    if not 1<=len(args.initial)+len(args.related)<=4 or not 1<=len(args.question)<=4 or len(args.flow_table)>2:
        parser.error("bounded local context scope exceeded")
    issuer=folded(args.issuer)
    if not 8<=len(issuer)<=100:
        parser.error("exact printed issuer required")
    report=load_run(*args.initial[0])
    source=SourceRef.model_validate(report["source"])
    if source.tenant_id.root!="public-dev-vn":
        raise ContractError("CONTEXT_CHECKPOINT_SCOPE")
    ctx=ExecutionContext(tenant_id=source.tenant_id,principal_id="owner-dev-operator",
        request_id="note-"+uuid.uuid4().hex,semantic_policy="public-native-development",
        authorizer_ref="owner-core-development-2026-12-05",source_tier="public",
        deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+45000))
    auth=ControlledAuthorizer()
    for operation in ("read","review"):
        auth.grant(ctx,source.source_id.root,operation)

    def initial(_,field):
        return note_spans(args.initial,source,issuer,args.scope,causal=field=="cause")

    def expanded(_,field):
        return note_spans((*args.initial,*args.related),source,issuer,args.scope,causal=field=="cause")

    recovery=ScopedContextRecovery(source,issuer,args.scope,auth,initial,
        expand=expanded if args.related else None,verify_lookup=expanded)
    evidence={"source":report["source"],"initial":args.initial,"related":args.related,
              "questions":[],"financial_admission":False,"oracle_used":False}
    for question in args.question:
        start=time.perf_counter()
        result,trace=LocalAgent.answer_document_metadata(ctx,recovery,question,entity=issuer,scope=args.scope)
        evidence["questions"].append(dict(question=question,result=result,trace=trace,wall_ms=(time.perf_counter()-start)*1000))
    for identifier,sha in args.flow_table:
        recovery.authorize(ctx,"read")
        recovery.authorize(ctx,"review")
        table=load_run(identifier,sha)
        if (SourceRef.model_validate(table["source"])!=source or not table["attempt_removed"]
                or not table["source_grants_revoked"]):
            raise ContractError("CONTEXT_CHECKPOINT_SCOPE")
        item,(lines,_,cells)=replay(table,Path(table["local_checkpoint_packet"]),source)
        first=next((i for i,line in enumerate(lines) if sum(bool(GROUPED_AMOUNT.fullmatch(w[0])) for w in line)>=2),len(lines))
        header=annual_flow_columns(lines,item.region,first)
        columns=link_period_columns(header,cells,item.input_raster)
        if header is None or header["scope"]!=args.scope or len(columns)!=2:
            raise ContractError("CONTEXT_TABLE_HEADER_UNRESOLVED")
        contexts={col["column_id"]:next(binding for _,_,binding in cells if binding.column_id==col["column_id"])
                  for col in columns}
        fields=tuple(dict.fromkeys("period" for binding in contexts.values() if binding.period is None))
        if fields:
            result,trace=LocalAgent.recover_context(ctx,recovery,fields,entity=issuer,scope=args.scope)
            proof=result["period"]
            statement=dict(statement=header["statement"],page=table["page"],profile_sha256=sha,trace=trace,result=proof["status"])
            if proof["status"]=="VERIFIED_DOCUMENT_METADATA":
                caption=RegionRef.model_validate(header["evidence"]["endpoint"])
                current=date.fromisoformat(header["current_endpoint"])
                statement["bindings"]=[bind_annual_period(contexts[col["column_id"]],proof,col,caption,current).model_dump(mode="json")
                                       for col in columns]
            evidence.setdefault("flow_tables",[]).append(statement)
    auth.revoke(ctx,source.source_id.root,"read")
    try:
        LocalAgent.recover_context(ctx,recovery,("period",),entity=issuer,scope=args.scope)
    except ContractError as error:
        if error.code!="AUTHORIZATION_DENIED":
            raise
        evidence["after_revoke"]="DENIED"
    else:
        raise ContractError("CONTEXT_REVOCATION_NOT_ENFORCED")
    run=new_run(ROOT,"m7")
    save(run,"VERIFIED_DOCUMENT_CONTEXT.json",evidence)
    print(run.relative_to(ROOT))
    return 0 if any(row["result"]["status"] in {"VERIFIED_DOCUMENT_METADATA","VERIFIED_SOURCE_STATED_CAUSE"}
                    for row in evidence["questions"]) else 1


if __name__=="__main__":
    raise SystemExit(main())
