"""Pinned multilingual E5 ranking in the existing public DEV AppContainer."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import time
from zipfile import ZipFile

if sys.argv[1:2]==["--worker"]:
    sys.path.insert(0,str(Path(sys.executable).parent/"embedding_deps"))

from finagent.contracts.base import ContractError
from finagent.local_store import atomic_write, digest, read_bounded, safe_path, strict_json


def embed_worker(work,models):
    started=time.perf_counter()

    def checkpoint(stage):
        atomic_write(work/("stage-"+stage+".json"),json.dumps(
            dict(stage=stage,elapsed_ms=(time.perf_counter()-started)*1000)).encode())

    checkpoint("worker_ready")
    os.environ["HF_HUB_OFFLINE"]="1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"]="1"
    import numpy as np
    import openvino as ov
    from tokenizers import Tokenizer

    checkpoint("imports_complete")
    request=strict_json(read_bounded(work/"request.json",1_000_000,expected_root=work),1_000_000)
    docs,queries=request["documents"],request["queries"]
    if (not 1<=len(docs)<=48 or not 1<=len(queries)<=8 or
            any(type(s) is not str or not 0<len(s)<=8000 for s in (*docs,*queries))):
        raise ContractError("EMBEDDING_INPUT_LIMIT")
    core=ov.Core()
    checkpoint("compile_start")
    session=core.compile_model(str(models/"model_qint8_avx512_vnni.onnx"),"CPU",{"INFERENCE_NUM_THREADS":1,"NUM_STREAMS":1,
                                           "PERFORMANCE_HINT":"LATENCY"})
    checkpoint("compile_complete")
    tok=Tokenizer.from_file(str(models/"tokenizer.json"))
    pad=tok.token_to_id("<pad>")
    if type(pad) is not int or session.get_property("EXECUTION_DEVICES")!=["CPU"]:
        raise ContractError("EMBEDDING_RUNTIME_CONFIG")
    tok.enable_truncation(max_length=192)
    tok.enable_padding(pad_id=pad,pad_token="<pad>")
    init_ms=(time.perf_counter()-started)*1000
    inputs={node.get_any_name() for node in session.inputs}
    if not {"input_ids","attention_mask"}<=inputs or inputs-{"input_ids","attention_mask","token_type_ids"}:
        raise ContractError("EMBEDDING_MODEL_INPUTS")
    checkpoint("model_compiled")

    def vectors(texts,prefix):
        batches,truncation=[],0
        for i in range(0,len(texts),4):
            enc=tok.encode_batch([prefix+s for s in texts[i:i+4]])
            truncation+=sum(bool(item.overflowing) for item in enc)
            ids=np.asarray([item.ids for item in enc],dtype=np.int64)
            mask=np.asarray([item.attention_mask for item in enc],dtype=np.int64)
            feed=dict(input_ids=ids,attention_mask=mask)
            if "token_type_ids" in inputs:
                feed["token_type_ids"]=np.zeros_like(ids)
            out=session(feed)[session.output("last_hidden_state")]
            if out.shape!=(*ids.shape,384) or not np.isfinite(out).all() or np.any(mask.sum(axis=1)==0):
                raise ContractError("EMBEDDING_MODEL_OUTPUT")
            pooled=(out*mask[...,None]).sum(axis=1)/mask.sum(axis=1,keepdims=True)
            norm=np.linalg.norm(pooled,axis=1,keepdims=True)
            if np.any(norm==0):
                raise ContractError("EMBEDDING_ZERO_NORM")
            batches.append(pooled/norm)
        return np.concatenate(batches),truncation

    index_start=time.perf_counter()
    documents,truncated=vectors(docs,"passage: ")
    indexing_ms=(time.perf_counter()-index_start)*1000
    checkpoint("indexed")
    ranks=[]
    for query in queries:
        query_start=time.perf_counter()
        encoded,shortened=vectors((query,),"query: ")
        scores=documents@encoded[0]
        order=np.argsort(-scores,kind="stable").tolist()
        ranks.append(dict(order=order,latency_ms=(time.perf_counter()-query_start)*1000,truncated=shortened))
    atomic_write(work/"dense.json",json.dumps(dict(init_ms=init_ms,index_ms=indexing_ms,
        truncated_passages=truncated,ranking=ranks,provider="OpenVINO CPU")).encode())


def stage_bundle(root,assets,manifest,repo):
    for record in manifest["files"]:
        source=safe_path(repo,record["path"],must_exist=True)
        if source.suffix!=".whl":
            with source.open("rb") as stream,(assets/source.name).open("xb") as target:
                shutil.copyfileobj(stream,target,1024*1024)
            with (assets/source.name).open("rb") as handle:
                if (assets/source.name).stat().st_size!=record["size"] or hashlib.file_digest(handle,"sha256").hexdigest()!=record["sha256"]:
                    raise ContractError("EMBEDDING_ARTIFACT_PIN")
            continue
        raw=read_bounded(source,min(record["size"],42_000_000),expected_root=repo)
        if len(raw)!=record["size"] or digest(raw)!=record["sha256"]:
            raise ContractError("EMBEDDING_ARTIFACT_PIN")
        with ZipFile(BytesIO(raw)) as archive:
            members=archive.infolist()
            if len(members)>15000 or sum(member.file_size for member in members)>188_000_000:
                raise ContractError("EMBEDDING_WHEEL_LIMIT")
            for member in members:
                parts=PurePosixPath(member.filename).parts
                if not parts or "/"==parts[0] or any(p in (".","..") or "\\" in p or ":" in p for p in parts):
                    raise ContractError("EMBEDDING_WHEEL_LAYOUT")
                if (member.is_dir() or "tests" in parts[1:-1] or parts[0].endswith(".data")
                        and len(parts)>1 and parts[1] in ("scripts","headers")):
                    continue
                if (member.external_attr>>16)&0o170000==0o120000 or parts[-1].endswith(".pth"):
                    raise ContractError("EMBEDDING_WHEEL_LAYOUT")
                rel=PurePosixPath(*parts)
                destination=safe_path(root,rel.as_posix())
                destination.parent.mkdir(parents=True,exist_ok=True)
                if destination.exists():
                    with archive.open(member) as data,destination.open("rb") as current:
                        if hashlib.file_digest(data,"sha256").digest()!=hashlib.file_digest(current,"sha256").digest():
                            raise ContractError("EMBEDDING_WHEEL_COLLISION")
                    continue
                with archive.open(member) as data,destination.open("xb") as target:
                    shutil.copyfileobj(data,target,1024*1024)


CASES=(
    ("Khoảng mở và khóa sổ mỗi năm tài chính của tập đoàn là ngày nào?",18,"2.2"),
    ("Bộ báo cáo biểu thị các khoản bằng đồng tiền nào?",19,"2.3"),
    ("Các giao dịch phát sinh bằng đồng tiền khác được quy đổi ra sao?",19,"2.4"),
    ("Doanh nghiệp gom số liệu từ những đơn vị mình kiểm soát theo nguyên tắc nào?",20,"2.5"),
    ("Tập đoàn đổi ngày khóa sổ do nguyên nhân nào?",None,None),
    ("Doanh thu tăng bao nhiêu giữa hai kỳ?",None,None),
)


def main():
    import p0_appcontainer as ac
    from evidence_runs import new_run,save
    from finagent.contracts.identity import SourceRef
    from finagent.evidence_retrieval import bm25,fuse_ranks
    from finagent.local_store import source_for
    from profile_fpt_narrative import PIN,PROFILE
    from profile_narrative_topics import passages
    from profile_public_ocr import ROOT,load_source,worker_profile

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("sha256")
    args=parser.parse_args()
    raw=read_bounded(safe_path(ROOT,args.manifest,must_exist=True),128000,expected_root=ROOT)
    manifest=strict_json(raw,128000)
    if (digest(raw)!=args.sha256 or manifest["scope"]!="internal-offline-public-dev-e5"
            or manifest["backend"]!="openvino-cpu" or manifest["worker_sha256"]!=digest(Path(__file__).read_bytes())):
        raise ContractError("EMBEDDING_MANIFEST_PIN")
    report_path=ROOT/"artifacts/m7/runs"/PROFILE/"PUBLIC_OCR_PROFILE.json"
    report_raw=report_path.read_bytes()
    if digest(report_raw)!=PIN:
        raise ContractError("EMBEDDING_SOURCE_PIN")
    profile=json.loads(report_raw)
    source=SourceRef.model_validate(profile["source"])
    if source_for(load_source(profile["source_path"],source.sha256,8_000_000),source.tenant_id)!=source:
        raise ContractError("EMBEDDING_SOURCE_PIN")
    docs=passages(profile,source)
    lexical=[]
    for query,page,section in CASES:
        began=time.perf_counter()
        base=bm25(docs,query)
        folded=bm25(docs,query,fold_accents=True)
        lexical.append((base,folded,(time.perf_counter()-began)*1000))
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    report=dict(manifest_sha256=args.sha256,source_sha256=source.sha256,corpus_pin=PIN,
                docs=len(docs),oracle_used_by_worker=False,cases=[])
    rank_at_5=lambda ranking,page,section:next(
        (i for i,d in enumerate(ranking[:5],1) if (d["page"],d["section"])==(page,section)),None)
    for (_,page,section),(base,folded,lex_ms) in zip(CASES,lexical,strict=True):
        report["cases"].append(dict(section=section,answerable=section is not None,lexical_latency_ms=lex_ms,
            top5_ranks={"bm25":rank_at_5(base,page,section),"folded_bm25":rank_at_5(folded,page,section)},
            answer_level="NOT_RUN"))
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    try:
        runtime,work,cat,models=(root/name for name in ("r","w","c","m"))
        for folder in (work,cat,models):
            folder.mkdir()
        started=time.perf_counter()
        ac.stage(runtime,native_only=True)
        deps=runtime/"embedding_deps"
        deps.mkdir()
        stage_bundle(deps,models,manifest,ROOT)
        worker=runtime/Path(__file__).name
        atomic_write(worker,Path(__file__).read_bytes())
        report["stage_ms"]=(time.perf_counter()-started)*1000
        atomic_write(work/"request.json",json.dumps(dict(documents=[d["lexical"] for d in docs],
            queries=[case[0] for case in CASES]),ensure_ascii=False).encode())
        with worker_profile(root,runtime,cat,work,run,"e5",report,models=models) as active:
            report["worker"]=ac.execute(work,runtime,["-I","-B",str(worker),"--worker",str(work),str(models)],
                                        active,25000,measure_rss=True)
        stage_names=("worker_ready","imports_complete","compile_start","compile_complete","model_compiled","indexed")
        report["stages"]=[strict_json(read_bounded(work/name,512,expected_root=work),512)
                          for stage in stage_names if (work/(name:="stage-"+stage+".json")).is_file()]
        if (work/"failure.json").is_file():
            report["worker_failure"]=strict_json(read_bounded(work/"failure.json",4096,expected_root=work),4096)
        if report["worker"]["exit_code"]!=0 or report["worker"]["active_processes"]!=0:
            raise ContractError(report["worker"].get("trigger") or "EMBEDDING_WORKER_FAILED")
        dense=strict_json(read_bounded(work/"dense.json",16000,expected_root=work),16000)
        if len(dense["ranking"])!=len(CASES):
            raise ContractError("EMBEDDING_RESULT_SCOPE")
        report["dense_profile"]={k:v for k,v in dense.items() if k!="ranking"}
        for (_,page,section),(base,folded,_),result,row in zip(CASES,lexical,dense["ranking"],report["cases"],strict=True):
            order=result["order"]
            if sorted(order)!=list(range(len(docs))):
                raise ContractError("EMBEDDING_RESULT_SCOPE")
            semantic=[docs[i] for i in order]
            row["top5_ranks"].update(dense=rank_at_5(semantic,page,section),
                hybrid=rank_at_5(fuse_ranks(base,folded,semantic),page,section))
            row.update(dense_latency_ms=result["latency_ms"],query_truncated=result["truncated"])
    except (ContractError,OSError) as error:
        report["blocker"]=str(error)
        raise
    finally:
        positives=[row for row in report["cases"] if row["answerable"]]
        report["metrics"]={method:dict(recall_at_5=sum(row["top5_ranks"][method] is not None for row in positives)/len(positives),
            mrr_at_5=sum(1/row["top5_ranks"][method] for row in positives if row["top5_ranks"][method])/len(positives))
            for method in set.intersection(*(set(row["top5_ranks"]) for row in positives))}
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        save(run,"E5_RETRIEVAL_EXECUTION.json",report)
    return 0


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        work=Path(sys.argv[2])
        try:
            embed_worker(work,Path(sys.argv[3]))
        except (RuntimeError,ImportError,ContractError) as error:
            atomic_write(work/"failure.json",json.dumps({"type":type(error).__name__,
                "detail":str(error)[:1500]}).encode())
            raise SystemExit(1)
    else:
        raise SystemExit(main())
