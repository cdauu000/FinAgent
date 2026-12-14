"""Measure static embeddings and BM25 on the same pinned public DEV corpus."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time

from finagent.contracts.base import ContractError
from finagent.local_store import atomic_write, digest, read_bounded, safe_path, strict_json


REVISION = "f777a93cd958b280b6c7fad5aaac3cd59d676822"
ORIGIN = "https://huggingface.co/amgix/static-retrieval-multilingual-69m-v1"
MODEL_PINS = {
    "model.safetensors": (276381784, "793155d4a5933cfa4d05c26fd38cd844cfbeff93c65fb78cbbb31eac920229bb"),
    "tokenizer.json": (10614483, "33b9cb8d53183b4c33076e91d1f6578f4d9990ef6657bb68ccb3386a4aa7349f"),
}
RUNTIME = "cache/e5-public-dev/acquisition-b7f41f45f68b46669ea1a61dae45dca3"
WHEEL_PINS = {
    "numpy-2.2.6-cp312-cp312-win_amd64.whl": (12614190, "c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2"),
    "tokenizers-0.22.1-cp39-abi3-win_amd64.whl": (2674684, "65fd6e3fb11ca1e78a6a93602490f134d1fdeb13bcef99389d5102ea318ed138"),
    "TOKENIZERS-LICENSE": (11357, "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"),
}
VNM = ("20261210T173833Z-f3275955904c45a2958339b8bcac64d2", "869df99b8332966f17340eef8bfd51f555c629bfd32a63f85d2e0f8f07c8fba3")
SHAPE = (179936, 384)
MAX_TOKENS = 192
MAX_PASSAGES = 48


def embed_worker(work, assets):
    began = time.perf_counter()
    os.environ.update(TOKENIZERS_PARALLELISM="false", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                      HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    sys.path.insert(0, str(Path(__file__).with_name("embedding_deps")))
    import numpy as np
    from tokenizers import Tokenizer

    request_raw = read_bounded(work / "request.json", 1_000_000, expected_root=work)
    request = strict_json(request_raw, 1_000_000)
    docs, queries = request["documents"], request["queries"]
    if (not 1 <= len(docs) <= MAX_PASSAGES or not 1 <= len(queries) <= 8
            or any(type(s) is not str or not 0 < len(s) <= 8000 for s in (*docs, *queries))):
        raise ContractError("EMBEDDING_INPUT_LIMIT")
    for name, (size, pin) in MODEL_PINS.items():
        path = safe_path(assets, name, must_exist=True)
        with path.open("rb") as handle:
            if path.stat().st_size != size or hashlib.file_digest(handle, "sha256").hexdigest() != pin:
                raise ContractError("EMBEDDING_ARTIFACT_PIN")
    model = assets / "model.safetensors"
    with model.open("rb") as handle:
        header_size = int.from_bytes(handle.read(8), "little")
        if not 0 < header_size <= 4096:
            raise ContractError("STATIC_EMBEDDING_TENSOR_HEADER")
        header = strict_json(handle.read(header_size), 4096)
    if header != {"embeddings": {"dtype": "F32", "shape": list(SHAPE), "data_offsets": [0, math.prod(SHAPE)*4]}}:
        raise ContractError("STATIC_EMBEDDING_TENSOR_HEADER")
    weights = np.memmap(model, dtype="<f4", offset=8+header_size, mode="r", shape=SHAPE)
    tokenizer = Tokenizer.from_file(str(assets / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=MAX_TOKENS)
    init_ms = (time.perf_counter()-began)*1000

    def vector(text):
        encoded = tokenizer.encode(text, add_special_tokens=False)
        ids = encoded.ids
        if not ids or len(ids)>MAX_TOKENS or min(ids)<0 or max(ids)>=len(weights):
            raise ContractError("STATIC_EMBEDDING_TOKEN_IDS")
        pooled = weights[ids].mean(axis=0, dtype=np.float64)
        norm = np.linalg.norm(pooled)
        if not np.isfinite(norm) or norm<=0:
            raise ContractError("EMBEDDING_ZERO_NORM")
        return pooled/norm, bool(encoded.overflowing)

    indexed = time.perf_counter()
    embeddings = [vector(text) for text in docs]
    matrix = np.stack([value for value, _ in embeddings])
    index_ms = (time.perf_counter()-indexed)*1000
    ranks = []
    for query in queries:
        started = time.perf_counter()
        value, truncated = vector(query)
        encoded_at = time.perf_counter()
        order = np.argsort(-(matrix @ value), kind="stable").tolist()
        ranked_at = time.perf_counter()
        ranks.append(dict(order=order, latency_ms=(ranked_at-started)*1000,
            query_embedding_ms=(encoded_at-started)*1000,vector_search_ms=(ranked_at-encoded_at)*1000,truncated=truncated))
    atomic_write(work / "dense.json", json.dumps(dict(request_sha256=digest(request_raw), init_ms=init_ms,
        index_ms=index_ms, truncated_passages=sum(truncated for _, truncated in embeddings), ranking=ranks)).encode())


def main():
    import p0_appcontainer as ac
    from evidence_runs import new_run, save
    from finagent.contracts.identity import SourceRef
    from finagent.evidence_retrieval import bm25, fuse_ranks
    from finagent.local_store import source_for
    from profile_fpt_narrative import PIN, PROFILE
    from profile_narrative_topics import HPG_CASES, HPG_PIN, HPG_PROFILE, passages
    from profile_public_ocr import ROOT, load_source, worker_profile
    from profile_semantic_retrieval import CASES, stage_bundle
    from finagent.table_structure import folded

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset_directory")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--hpg-dev", action="store_true")
    mode.add_argument("--dev-additions", action="store_true")
    args = parser.parse_args()
    asset_directory = safe_path(ROOT, args.asset_directory, must_exist=True).relative_to(ROOT)
    if len(asset_directory.parts)!=2 or asset_directory.parts[0]!="cache":
        raise ContractError("EMBEDDING_ASSET_SCOPE")
    hpg=(("HPG", HPG_PROFILE, HPG_PIN, (9,)),)
    existing=(("FPT", PROFILE, PIN, (18,19,20)), ("VNM", *VNM, (13,14)))
    inputs=hpg if args.hpg_dev else (*hpg,*existing) if args.dev_additions else existing
    corpus = []
    for entity, run_id, pin, pages in inputs:
        path = ROOT / "artifacts/m7/runs" / run_id / "PUBLIC_OCR_PROFILE.json"
        raw = read_bounded(path, 500_000, expected_root=path.parent)
        if digest(raw)!=pin:
            raise ContractError("EMBEDDING_SOURCE_PIN")
        profile = strict_json(raw, 500_000)
        source = SourceRef.model_validate(profile["source"])
        if source_for(load_source(profile["source_path"],source.sha256,8_000_000),source.tenant_id)!=source:
            raise ContractError("EMBEDDING_SOURCE_PIN")
        corpus.extend(doc | dict(id=f"{entity}-{doc['id']}", entity=entity, snapshot=pin)
                      for doc in passages(profile,source,profile_pin=pin,notes_only=entity=="HPG") if doc["page"] in pages)
    if args.hpg_dev:
        cases = [(query,(("HPG",9,None,anchor),) if anchor else ()) for query,anchor,_ in HPG_CASES]
    elif args.dev_additions:
        cases=[("Hòa Phát có thuyết minh hoạt động cho thuê thiết bị ở đâu?",(("HPG",9,None,"CHO THUE MAY MOC"),)),
               ("Tìm thuyết minh của FPT về cách quy đổi giao dịch ngoại tệ.",(("FPT",19,"2.4"),)),
               ("Tìm công thức in cho tiền và tương đương tiền cuối năm của Vinamilk.",(("VNM",14,None,"CUOI NAM"),)),
               ("Tìm kỳ kế toán FPT và công thức dòng tiền cuối năm Vinamilk.",(("FPT",18,"2.2"),("VNM",14,None,"CUOI NAM")))]
    else:
        cases = [(query, (("FPT", page, section),) if page is not None else ()) for query,page,section in CASES]
        cases.extend((
            ("Dòng tiền vào cuối kỳ được giải thích bởi những cấu phần nào?", (("VNM",14,None),)),
            ("Đối chiếu đồng tiền trình bày của FPT với nơi tìm dòng tiền đầu tư thuần của Vinamilk.",
             (("FPT",19,"2.3"),("VNM",13,None))),
        ))
    corpus_size=len(corpus)
    if args.dev_additions and len(corpus)>MAX_PASSAGES:
        ranked=[bm25(corpus,query,fold_accents=True) for query,_ in cases]
        corpus=fuse_ranks(*ranked)[:MAX_PASSAGES]
    run = new_run(ROOT, "m7")
    print(run.relative_to(ROOT), flush=True)
    report = dict(scope="offline-static-embedding-public-dev", origin=ORIGIN, revision=REVISION,
                  runtime="NumPy memory-mapped F32 lookup + pinned local fast tokenizer",
                  weights_license="Apache-2.0", base_model="ibm-granite/granite-embedding-97m-multilingual-r2",
                  model_pins=MODEL_PINS, wheel_pins=WHEEL_PINS, corpus_pins=inputs, documents=len(corpus),corpus_size=corpus_size,
                  shortlist="ACCENT_FOLDED_BM25_FUSION" if len(corpus)!=corpus_size else None,
                  answer_validation="NOT_RUN", cases=[])
    records = [dict(path=(directory / name).as_posix(), size=size, sha256=pin)
               for directory, pins in ((asset_directory,MODEL_PINS),(Path(RUNTIME),WHEEL_PINS))
               for name,(size,pin) in pins.items()]
    temp = (Path(os.environ["LOCALAPPDATA"]) / "Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root = temp / ("attempt-"+run.name[-12:])
    root.mkdir()
    try:
        runtime, work, catalog, models = (root / name for name in ("r","w","c","m"))
        for directory in work, catalog, models:
            directory.mkdir()
        started = time.perf_counter()
        ac.stage(runtime,native_only=True)
        deps = runtime / "embedding_deps"
        deps.mkdir()
        stage_bundle(deps,models,dict(files=records),ROOT)
        worker = runtime / Path(__file__).name
        atomic_write(worker,Path(__file__).read_bytes())
        report["stage_ms"] = (time.perf_counter()-started)*1000
        payload = json.dumps(dict(documents=[doc["lexical"] for doc in corpus],queries=[q for q,_ in cases]),
                             ensure_ascii=False).encode()
        atomic_write(work / "request.json",payload)
        with worker_profile(root,runtime,catalog,work,run,"static-embedding",report,models=models) as active:
            result = ac.execute(work,runtime,["-I","-B",str(worker),"--worker",str(work),str(models)],active,25000,
                                measure_rss=True)
        report["worker"] = result
        if result["exit_code"]!=0 or result["active_processes"]!=0 or result["trigger"] is not None:
            if (work / "failure.json").is_file():
                report["worker_failure"] = json.loads(read_bounded(work / "failure.json",2048,expected_root=work))
            raise ContractError(result["trigger"] or "EMBEDDING_WORKER_FAILED")
        response = strict_json(read_bounded(work / "dense.json",16000,expected_root=work),16000)
        if response["request_sha256"]!=digest(payload) or len(response["ranking"])!=len(cases):
            raise ContractError("EMBEDDING_RESULT_SCOPE")
        report["dense_profile"] = {key:value for key,value in response.items() if key!="ranking"}
        for (query,expected), dense in zip(cases,response["ranking"],strict=True):
            if sorted(dense["order"])!=list(range(len(corpus))):
                raise ContractError("EMBEDDING_RESULT_SCOPE")
            timer = time.perf_counter()
            base = bm25(corpus,query)
            lexical_ms = (time.perf_counter()-timer)*1000
            semantic = [corpus[i] for i in dense["order"]]
            timer = time.perf_counter()
            hybrid = fuse_ranks(base,semantic)
            fusion_ms = (time.perf_counter()-timer)*1000
            methods = dict(bm25=base,dense=semantic,hybrid=hybrid)
            ranks = {key:[next((i for i,doc in enumerate(rank[:5],1)
                if (doc["entity"],doc["page"])==target[:2] and (target[2] is None or doc["section"]==target[2])
                and (len(target)==3 or target[3] in folded(doc["original"]))),None)
                for target in expected] for key,rank in methods.items()}
            report["cases"].append(dict(query=query,expected=expected,ranks_at_5=ranks,
                candidates={method:[{key:row[key] for key in ("id","snapshot","region","text_sha256")} for row in rank[:3]]
                            for method,rank in methods.items()},
                bm25_ms=lexical_ms,dense_ms=dense["latency_ms"],fusion_ms=fusion_ms,truncated=dense["truncated"]))
        report["status"] = "RANKED"
    except (ContractError,OSError) as error:
        report.update(status="BLOCKED",error=str(error))
        raise
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"] = not root.exists()
        save(run,"STATIC_RETRIEVAL_EXECUTION.json",report)
    return 0


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        work = Path(sys.argv[2])
        try:
            embed_worker(work,Path(sys.argv[3]))
        except (ContractError,ImportError,OSError,RuntimeError,ValueError) as error:
            atomic_write(work / "failure.json",json.dumps(dict(kind=type(error).__name__,detail=str(error)[:1000])).encode())
            raise SystemExit(1)
    else:
        raise SystemExit(main())
