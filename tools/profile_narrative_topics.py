"""Compare source-bound narrative retrieval and optional local topic routing."""
import argparse
import json
import os
from pathlib import Path
import re
import time

from check_b01_checkpoint import replay
from evidence_runs import new_run, save
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import bm25, fuse_ranks
from finagent.local_store import atomic_write, digest, read_bounded
from finagent.table_structure import folded, line_region
import p0_appcontainer as ac
from profile_fpt_narrative import PIN, PROFILE
from profile_local_intent import MODELS, stage_model
from profile_public_ocr import ROOT, worker_profile


TOPICS=("Năm tài chính và kỳ kế toán","Tiền tệ lập báo cáo","Tỷ giá ngoại tệ","Hợp nhất báo cáo tài chính")
CASES=(
    ("Niên độ kế toán được trình bày theo khoảng thời gian nào?",18,"2.2",1),
    ("Doanh nghiệp lấy đồng tiền nào làm cơ sở lập báo cáo?",19,"2.3",2),
    ("Tài liệu giải thích dùng tỷ giá nào cho giao dịch bằng ngoại tệ?",19,"2.4",3),
    ("Chỗ nào mô tả nguyên tắc gộp báo cáo của các đơn vị trong tập đoàn?",20,"2.5",4),
    ("Có thể quy nguyên nhân dòng tiền giảm cho ban quản lý không?",None,None,0),
)
MENU_PROBES=(
    ("Ngày nào bắt đầu và kết thúc năm tài chính?",1),
    ("Đồng tiền trình bày báo cáo là gì?",2),
    ("Giao dịch bằng ngoại tệ được quy đổi thế nào?",3),
    ("Mức cổ tức được quyết định theo chính sách nào?",0),
)
LEXICAL_DEV_CASES=(
    ("Thời điểm bắt đầu và kết thúc năm tài chính của tập đoàn?",18,"2.2",1),
    ("Các chỉ tiêu được ghi theo đồng Việt Nam hay ngoại tệ?",19,"2.3",2),
    ("Nguyên tắc hợp nhất các công ty con được trình bày ở đâu?",20,"2.5",4),
    ("Chính sách cổ tức có giải thích biến động nguồn vốn không?",None,None,0),
)
SECTION=re.compile(r"^(\d+\.\d+)\.?\s+[A-Z]")


def passages(profile,source):
    docs=[]
    for page in (profile,*profile["related_pages"]):
        item,(lines,_,_)=replay(page,Path(profile["local_checkpoint_packet"]),source)
        section=None
        heading=""
        heading_region=None
        block=[]

        def emit():
            if not block:
                return
            original="\n".join(" ".join(w[0] for w in row) for row in block)
            region=line_region(item.region,[w[1] for row in block for w in row],f"passage-{len(docs)}")
            docs.append(dict(id=region.region_id.root,snapshot=PIN,page=page["page"],lexical=heading+" "+original,
                             section=section,heading_region=heading_region,region=region.model_dump(mode="json"),
                             text_sha256=digest(original.encode())))

        previous=None
        for line in lines:
            line_text=" ".join(w[0] for w in line)
            marker=SECTION.match(folded(line_text))
            if len(line)==1 and (len(line_text.strip())==1 or line_text.strip().isdecimal()):
                continue
            region=line_region(item.region,[w[1] for w in line],"line-band")
            transform=item.input_raster.transform
            band=sorted(transform.apply(x,y)[1] for x in (region.bbox.x0,region.bbox.x1)
                        for y in (region.bbox.y0,region.bbox.y1))
            gap=previous is not None and band[0]-previous[3]>max(band[3]-band[0],previous[3]-previous[0])
            if marker or gap or len(block)>=6:
                emit()
                block=[]
            if marker:
                section=marker[1]
                heading=line_text
                heading_region=region.model_dump(mode="json")
            block.append(line)
            previous=band
        emit()
    return docs


def topic_questions(run,*,menu_probe=False):
    temp=Path(os.environ["LOCALAPPDATA"])/"Temp"
    temp=temp.resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    evidence={"calls":[]}
    try:
        runtime,work,catalog=(root/name for name in ("r","w","c"))
        for path in (work,catalog):
            path.mkdir()
        ac.stage(runtime,native_only=True)
        model=stage_model(runtime,"0.5b",evidence)
        with worker_profile(root,runtime,catalog,work,run,"semantic",evidence) as active:
            cases=[(query,expected,mode) for query,expected in MENU_PROBES
                   for mode in ("baseline","label-descriptions")] if menu_probe else [
                       (query,expected,"baseline") for query,_,_,expected in CASES]
            for n,(query,expected,mode) in enumerate(cases):
                child=work/str(n)
                child.mkdir()
                options="\n".join(f"{i}. {topic}" for i,topic in enumerate(TOPICS,1))
                text=("Chọn số chủ đề của câu hỏi. Chọn 0 nếu không có chủ đề phù hợp.\n"+options)
                if mode=="label-descriptions":
                    text=("Chọn một mã theo nội dung câu hỏi. Ưu tiên mã cụ thể khi chủ đề bao hàm câu hỏi.\n"
                          +options+"\n0. Chủ đề nằm ngoài tất cả các mục trên.\nChỉ trả một chữ số.")
                prompt=f"<|im_start|>system\n{text}<|im_end|>\n<|im_start|>user\n{query}<|im_end|>\n<|im_start|>assistant\n"
                atomic_write(child/"prompt.txt",prompt.encode())
                atomic_write(child/"topic.gbnf",b'root ::= "0" | "1" | "2" | "3" | "4"\n')
                command=[str(model/"llama-cli.exe"),"-m",str(model/MODELS["0.5b"][0]),"-f",str(child/"prompt.txt"),
                         "--grammar-file",str(child/"topic.gbnf"),"-c","1024","-b","64","-ub","32","-t","1","-ngl","0",
                         "-n","4","--temp","0","--no-conversation","--no-display-prompt","--simple-io","--no-warmup","--no-repack"]
                worker=("import pathlib,subprocess,sys; out=pathlib.Path('topic.txt'); "
                        "proc=subprocess.run(sys.argv[1:],capture_output=True,timeout=9,creationflags=subprocess.CREATE_NO_WINDOW); "
                        "out.write_bytes(proc.stdout[:128]); sys.exit(proc.returncode)")
                started=time.perf_counter()
                proof=ac.execute(child,runtime,["-I","-B","-c",worker,*command],active,10_000,measure_rss=True)
                output=read_bounded(child/"topic.txt",128,expected_root=child).strip().removesuffix(b" [end of text]").strip() if (
                    proof["exit_code"]==0 and proof["active_processes"]==0 and (child/"topic.txt").is_file()) else b""
                evidence["calls"].append(dict(proof,topic=int(output) if output in (b"0",b"1",b"2",b"3",b"4") else None,
                                               query=query,expected_topic=expected,menu=mode,
                                               wall_ms=(time.perf_counter()-started)*1000))
    finally:
        ac.purge_owned(root,temp)
        evidence["attempt_removed"]=not root.exists()
        save(run,"NARRATIVE_MODEL_EXECUTION.json",evidence)
    return evidence["calls"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--lexical-only",action="store_true")
    mode.add_argument("--menu-probe",action="store_true")
    args=parser.parse_args()
    if args.menu_probe:
        run=new_run(ROOT,"m7")
        print(run.relative_to(ROOT),flush=True)
        return 0 if all(call["topic"] is not None for call in topic_questions(run,menu_probe=True)) else 1
    path=ROOT/"artifacts/m7/runs"/PROFILE/"PUBLIC_OCR_PROFILE.json"
    raw=read_bounded(path,500_000,expected_root=path.parent)
    if digest(raw)!=PIN:
        raise ValueError("Unexpected DEV source profile")
    profile=json.loads(raw)
    source=SourceRef.model_validate_json(json.dumps(profile["source"]))
    docs=passages(profile,source)
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    cases=(*CASES,*LEXICAL_DEV_CASES) if args.lexical_only else CASES
    calls=[{"topic":None} for _ in cases] if args.lexical_only else topic_questions(run)
    results=[]
    for (query,page,section,expected),call in zip(cases,calls,strict=True):
        before=time.perf_counter()
        base=bm25(docs,query)
        lexical=bm25(docs,query,fold_accents=True)
        topic=call["topic"]
        route=[doc for doc in docs if topic and doc["section"]==f"2.{topic+1}"]
        rankings={}
        modes=[("bm25",base),("folded_bm25",lexical),("lexical_fusion",fuse_ranks(base,lexical))]
        if not args.lexical_only:
            modes.extend((("topic",route),("lexical_plus_topic",fuse_ranks(base,lexical,route))))
        for name,ranked in modes:
            top=ranked[:3]
            ranks=[i for i,doc in enumerate(top,1) if doc["page"]==page and doc["section"]==section]
            rankings[name]=dict(rank=min(ranks) if ranks else None,
                hits=[{k:doc[k] for k in ("id","page","section","heading_region","region","text_sha256")} for doc in top])
        results.append(dict(query=query,page=page,section=section,expected_topic=expected,actual_topic=topic,rankings=rankings,
                            lexical_evaluation_ms=1000*(time.perf_counter()-before)))
    metrics={}
    for label,group in (("prior_dev",results[:len(CASES)]),("new_dev",results[len(CASES):])):
        positives=[row for row in group if row["section"] is not None]
        if not positives:
            continue
        metrics[label]={}
        for mode in positives[0]["rankings"]:
            ranks=[row["rankings"][mode]["rank"] for row in positives]
            metrics[label][mode]=dict(cases=len(ranks),top_1=sum(rank==1 for rank in ranks)/len(ranks),
                recall_at_3=sum(rank is not None for rank in ranks)/len(ranks),
                reciprocal_rank_at_3=sum(1/rank for rank in ranks if rank is not None)/len(ranks))
    save(run,"NARRATIVE_RETRIEVAL_ABLATION.json",dict(source=profile["source"],source_profile_sha256=PIN,documents=len(docs),
         model_input="NOT_RUN" if args.lexical_only else "question-and-topic-menu-only",
         embedding_status="NOT_RUN",answer_correctness="NOT_RUN",financial_admission=False,metrics=metrics,cases=results))
    return 0 if args.lexical_only or all(call["topic"] is not None for call in calls) else 1


if __name__=="__main__":
    raise SystemExit(main())
