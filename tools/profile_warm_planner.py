"""Run real finite planning calls on the pinned llama.cpp b6500 CPU DLL."""
import ctypes as c
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns


PTR,INT,UINT,FLAG,FLOAT=c.c_void_p,c.c_int32,c.c_uint32,c.c_bool,c.c_float


class ModelParams(c.Structure):
    _fields_=[("devices",PTR),("buffers",PTR),("gpu_layers",INT),("split",INT),("gpu",INT),
              ("tensor_split",PTR),("progress",PTR),("progress_data",PTR),("overrides",PTR),
              ("vocab_only",FLAG),("mmap",FLAG),("mlock",FLAG),("check_tensors",FLAG),("repack",FLAG)]


class ContextParams(c.Structure):
    _fields_=[("ctx",UINT),("batch",UINT),("ubatch",UINT),("sequences",UINT),("threads",INT),("threads_batch",INT),
              ("rope_scaling",INT),("pooling",INT),("attention",INT),("flash_attn",INT),("rope_base",FLOAT),
              ("rope_scale",FLOAT),("yarn_ext",FLOAT),("yarn_attn",FLOAT),("yarn_beta_fast",FLOAT),
              ("yarn_beta_slow",FLOAT),("yarn_ctx",UINT),("defrag",FLOAT),("eval",PTR),("eval_data",PTR),
              ("key_type",INT),("value_type",INT),("abort",PTR),("abort_data",PTR),("embeddings",FLAG),
              ("offload_kqv",FLAG),("no_perf",FLAG),("op_offload",FLAG),("swa_full",FLAG),("kv_unified",FLAG)]


class Batch(c.Structure):
    _fields_=[("count",INT),("tokens",PTR),("embeddings",PTR),("positions",PTR),
              ("seq_counts",PTR),("seq_ids",PTR),("logits",PTR)]


ABI={
    "llama_backend_init":(None,),"llama_backend_free":(None,),
    "llama_model_default_params":(ModelParams,),"llama_context_default_params":(ContextParams,),
    "llama_model_load_from_file":(PTR,c.c_char_p,ModelParams),"llama_model_free":(None,PTR),
    "llama_init_from_model":(PTR,PTR,ContextParams),"llama_free":(None,PTR),
    "llama_model_get_vocab":(PTR,PTR),"llama_tokenize":(INT,PTR,c.c_char_p,INT,c.POINTER(INT),INT,FLAG,FLAG),
    "llama_batch_get_one":(Batch,c.POINTER(INT),INT),"llama_decode":(INT,PTR,Batch),
    "llama_get_logits_ith":(c.POINTER(FLOAT),PTR,INT),"llama_get_memory":(PTR,PTR),
    "llama_memory_clear":(None,PTR,FLAG),"llama_memory_seq_pos_max":(INT,PTR,INT),
}

MENUS=(
    ("movement","Biến động"),("explanation","Lý do"),
    ("both","Cả hai"),("abstain","Thiếu kỳ"),
)
CASES=(
    ("comparison","Doanh thu FY2025 so với FY2024 đổi ra sao?","movement"),
    ("paraphrase","Thuyết minh nêu lý do nào khiến giá vốn tăng?","explanation"),
    ("compound","So biên gộp FY2024 FY2025 rồi tìm lý do thay đổi.","both"),
    ("missing","Tính biến động dòng tiền. Chưa biết kỳ nào.","abstain"),
)


def milliseconds():
    return monotonic_ns()//1_000_000


def worker(model_path,deadline):
    from finagent.contracts.base import ContractError
    from finagent.contracts.execution import Deadline,ExecutionContext,require_current_authorization
    from finagent.local_store import ControlledAuthorizer

    start=milliseconds()
    spec=json.loads(Path("requests.json").read_bytes())
    if len(spec)!=2 or deadline-start>10000:
        raise ValueError("Invalid finite research session")
    model_path=Path(model_path)
    if not c.windll.kernel32.SetDefaultDllDirectories(0x00001000):
        raise ValueError("Could not restrict DLL search to default and registered directories")
    with os.add_dll_directory(str(model_path.parent)), Path("warm.jsonl").open("x",encoding="utf-8",buffering=1) as log:
        def emit(**record):
            log.write(json.dumps(dict(ms=milliseconds()-start,**record))+"\n")

        dll=c.CDLL(str(model_path.parent/"llama.dll"))
        messages=[]
        callback=c.CFUNCTYPE(None,INT,c.c_char_p,PTR)
        @callback
        def on_log(level,text,_):
            if level>=3 and text and len(messages)<8:
                messages.append(text[:180].decode(errors="replace").replace(str(model_path),"<pinned model>"))
        dll.llama_log_set.argtypes=[callback,PTR]
        dll.llama_log_set.restype=None
        dll.llama_log_set(on_log,None)
        ggml=c.CDLL(str(model_path.parent/"ggml.dll"))
        load_backend=ggml.ggml_backend_load
        load_backend.argtypes=[c.c_char_p]
        load_backend.restype=PTR
        backend=model_path.parent/"ggml-cpu-alderlake.dll"
        if not load_backend(os.fsencode(backend)):
            emit(kind="backend_failure",diagnostics=messages)
            raise ValueError("Pinned CPU backend did not register")
        for name,(result,*args) in ABI.items():
            fn=getattr(dll,name)
            fn.restype,fn.argtypes=result,args
        dll.llama_backend_init()
        model=context=None
        try:
            params=dll.llama_model_default_params()
            params.gpu_layers,params.repack=0,False
            model=dll.llama_model_load_from_file(os.fsencode(model_path),params)
            if not model:
                emit(kind="load_failure",diagnostics=messages)
                raise ValueError("Model load failed")
            emit(kind="model_loaded")
            params=dll.llama_context_default_params()
            params.ctx,params.batch,params.ubatch,params.sequences=512,64,32,1
            params.threads=params.threads_batch=1
            context=dll.llama_init_from_model(model,params)
            if not context:
                raise ValueError("Context initialization failed")
            vocab=dll.llama_model_get_vocab(model)
            memory=dll.llama_get_memory(context)
            if not vocab or not memory:
                raise ValueError("Missing context buffers")

            def tokenize(text,special):
                data=text.encode()
                buffer=(INT*64)()
                count=dll.llama_tokenize(vocab,data,len(data),buffer,len(buffer),False,special)
                if not 0<count<=64:
                    raise ValueError("Prompt token limit")
                return buffer,count

            auth=ControlledAuthorizer()
            def authorize(ctx):
                if ctx.deadline.remaining_ms(now_ms=milliseconds(),clock_id="host-monotonic")==0:
                    raise ContractError("PLANNER_DEADLINE")
                return require_current_authorization(ctx,ctx.request_id.root,"plan",auth)

            prior=None
            for case in spec:
                request_id=case["id"]
                ctx=ExecutionContext(tenant_id="synthetic",principal_id="model-research",request_id=request_id,
                    semantic_policy="offline-research",authorizer_ref="auth-"+request_id,source_tier="public",
                    deadline=Deadline(clock_id="host-monotonic",monotonic_ms=deadline))
                if prior is not None:
                    auth.revoke(prior,prior.request_id.root,"plan")
                    try:
                        authorize(prior)
                    except ContractError as error:
                        emit(kind="revocation",id=prior.request_id.root,outcome=error.code)
                    else:
                        raise ValueError("Revoked decision accepted")
                auth.grant(ctx,request_id,"plan")
                try:
                    authorize(ctx.model_copy(update={"deadline":Deadline(clock_id="host-monotonic",monotonic_ms=1)}))
                except ContractError as error:
                    emit(kind="expiry",id=request_id,outcome=error.code)
                else:
                    raise ValueError("Expired decision accepted")
                authorize(ctx)
                pre=dll.llama_memory_seq_pos_max(memory,0)
                dll.llama_memory_clear(memory,True)
                cleared=dll.llama_memory_seq_pos_max(memory,0)
                if cleared!=-1:
                    raise ValueError("KV memory did not reset")
                tokens,count=tokenize(case["prompt"],True)
                emit(kind="prefill_start",id=request_id,prompt_tokens=count,kv_before=pre,kv_after_clear=cleared)
                begin=milliseconds()
                if dll.llama_decode(context,dll.llama_batch_get_one(tokens,count))!=0:
                    raise ValueError("Prefill failed")
                logits=dll.llama_get_logits_ith(context,-1)
                if not logits:
                    raise ValueError("No final-token scores")
                ids={option:tokenize(option,False) for option in "ABCD"}
                if any(size!=1 for _,size in ids.values()):
                    raise ValueError("Expected single-token tool choices")
                option=max(ids,key=lambda key:logits[ids[key][0][0]])
                authorize(ctx)
                emit(kind="result",id=request_id,label=option,tool=case["labels"][option],prefill_and_choice_ms=milliseconds()-begin,
                     prompt_tokens=count,kv_before=pre,kv_after_clear=cleared,kv_after_decode=dll.llama_memory_seq_pos_max(memory,0))
                log.flush()
                os.fsync(log.fileno())
                authorize(ctx)
                emit(kind="committed",id=request_id,label=option)
                log.flush()
                os.fsync(log.fileno())
                prior=ctx
            auth.revoke(prior,prior.request_id.root,"plan")
            dll.llama_memory_clear(memory,True)
            emit(kind="closed",grants_revoked=not auth.grants,kv=dll.llama_memory_seq_pos_max(memory,0))
        finally:
            if context:
                dll.llama_free(context)
            if model:
                dll.llama_model_free(model)
            dll.llama_backend_free()


def main():
    from argparse import ArgumentParser
    import p0_appcontainer as ac
    from evidence_runs import new_run,save
    from finagent.local_store import atomic_write,digest,read_bounded,safe_path
    from profile_local_intent import MODELS,stage_model
    from profile_public_ocr import ROOT,worker_profile

    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--packet",nargs=2,metavar=("RUN_ID","SHA256"))
    args=parser.parse_args()
    batches=[]
    experiment={}
    if args.packet:
        runs=ROOT/"artifacts/m7/runs"
        path=safe_path(runs,args.packet[0]+"/PLANNER_OFFLINE_PACKET.json",must_exist=True)
        raw=read_bounded(path,200_000,expected_root=runs)
        if digest(raw)!=args.packet[1]:
            raise ValueError("Wrong locked planning packet")
        packet=json.loads(raw)
        experiment=dict(packet_sha256=args.packet[1],packet_run=args.packet[0])
        population=None
        for order in (0,1):
            rows=[row for row in packet["requests"] if row["variant"]==order]
            keys={row["id"] for row in rows}
            if (len(rows) not in range(2,13,2) or len(keys)!=len(rows)
                    or population is not None and keys!=population):
                raise ValueError("Wrong closed planning population")
            population=keys
            for offset in range(0,len(rows),2):
                batches.append((order,offset,[{k:row[k] for k in ("id","prompt","labels")} for row in rows[offset:offset+2]]))
    else:
        experiment=dict(oracle={key:target for key,_,target in CASES})
        for order,menu in enumerate((MENUS,MENUS[::-1])):
            options="; ".join(f"{label}: {description}" for label,(_,description) in zip("ABCD",menu,strict=True))
            labels={label:key for label,(key,_) in zip("ABCD",menu,strict=True)}
            for offset in (0,2):
                batches.append((order,offset,[dict(id=key,labels=labels,prompt=f"<|im_start|>user\n{question}\n{options}. Chọn mã.<|im_end|>\n<|im_start|>assistant\n")
                    for key,question,_ in CASES[offset:offset+2]]))
    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    report=dict(sessions=[],**experiment)
    try:
        runtime,work,catalog=(root/name for name in ("r","w","c"))
        work.mkdir()
        catalog.mkdir()
        ac.stage(runtime,native_only=True)
        binaries=stage_model(runtime,"0.5b",report)
        executable=runtime/"profile_warm_planner.py"
        atomic_write(executable,Path(__file__).read_bytes())
        with worker_profile(root,runtime,catalog,work,run,"warm-llm",report) as active:
            for order,offset,batch in batches:
                item=work/f"{order}-{offset}"
                item.mkdir()
                atomic_write(item/"requests.json",json.dumps(batch,ensure_ascii=False).encode())
                deadline=milliseconds()+9000
                proof=ac.execute(item,runtime,["-I","-B",str(executable),"--worker",str(binaries/MODELS["0.5b"][0]),
                   str(deadline)],active,9000,deadline_ms=deadline,measure_rss=True)
                path=item/"warm.jsonl"
                events=[json.loads(line) for line in read_bounded(path,8192,expected_root=item).splitlines()] if path.is_file() else []
                failure=item/"error.txt"
                error=read_bounded(failure,2048,expected_root=item).decode() if failure.is_file() else None
                report["sessions"].append(dict(order=order,offset=offset,expected=[x["id"] for x in batch],
                    events=events,proof=proof,error=error))
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        save(run,"WARM_PLANNER_EXECUTION.json",report)


if __name__=="__main__":
    if sys.argv[1:2]==["--worker"]:
        try:
            worker(sys.argv[2],int(sys.argv[3]))
        except Exception as error:
            Path("error.txt").write_text(f"{type(error).__name__}: {error}"[:512],encoding="utf-8")
            raise
    else:
        main()
