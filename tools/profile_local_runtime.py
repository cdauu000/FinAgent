"""Measure cold text generation and bounded warm decode on the pinned local CPU runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from zipfile import ZipFile


MILESTONES=(
    ("model_metadata",re.compile(rb"loaded meta data")),
    ("tensor_load_started",re.compile(rb"load_tensors: loading model tensors")),
    ("context_started",re.compile(rb"llama_context: constructing llama_context")),
    ("prompt_tokenized",re.compile(rb"number of tokens in prompt\s*=\s*(\d+)|prompt: '(?:[^']*)', n_tokens\s*=\s*(\d+)")),
    ("sampling_ready",re.compile(rb"sampling chain:|sampler seed:")),
    ("bench_prefill_started",re.compile(rb"benchmark .*: prompt run (\d+)/\d+")),
    ("bench_decode_started",re.compile(rb"benchmark .*: generation run (\d+)/\d+")),
)
PERF=re.compile(rb"(load time|prompt eval time|(?<!prompt )eval time)\s*=\s*([\d.]+)\s*ms(?:\s*/\s*(\d+)\s*(?:tokens|runs))?")


def child(command):
    start=time.monotonic_ns()
    cap=9000
    seen=set()
    rendered=bytearray()
    lock=threading.Lock()
    with Path("events.jsonl").open("x",encoding="utf-8",buffering=1) as event_file:
        def event(label,**fields):
            with lock:
                event_file.write(json.dumps(dict(event=label,ms=(time.monotonic_ns()-start)/1e6,**fields))+"\n")

        event("spawn")
        with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW,bufsize=0) as proc:
            def output():
                while piece:=proc.stdout.read(64):
                    if piece.strip() and "first_output" not in seen:
                        seen.add("first_output")
                        event("first_output")
                    if len(rendered)<8192:
                        rendered.extend(piece[:8192-len(rendered)])

            def log():
                while line:=proc.stderr.readline(4096):
                    for label,pattern in MILESTONES:
                        if match:=pattern.search(line):
                            value=next((int(value) for value in match.groups() if value),None)
                            key=(label,value)
                            if key not in seen:
                                seen.add(key)
                                event(label,count=value)
                    if perf:=PERF.search(line):
                        event("perf",stage=perf[1].decode(),duration_ms=float(perf[2]),count=int(perf[3]) if perf[3] else None)

            threads=[threading.Thread(target=reader,daemon=True) for reader in (output,log)]
            for thread in threads:
                thread.start()
            try:
                code=proc.wait(timeout=max(0,(cap-(time.monotonic_ns()-start)/1e6)/1000))
            except subprocess.TimeoutExpired:
                event("child_timeout")
                proc.kill()
                proc.wait()
                code=124
            for thread in threads:
                thread.join(timeout=0.05)
            event("child_exit",code=code)
        Path("output.bin").write_bytes(rendered)
    return code


def profile(*,routing=None):
    import p0_appcontainer as ac
    from evidence_runs import new_run,save
    from finagent.local_store import atomic_write,read_bounded
    from profile_local_intent import CACHE,MODELS,RUNTIME,stage_model
    from profile_public_ocr import ROOT,worker_profile

    run=new_run(ROOT,"m7")
    print(run.relative_to(ROOT),flush=True)
    temp=(Path(os.environ["LOCALAPPDATA"])/"Temp").resolve(strict=True)
    ac.verify_plain(temp)
    root=temp/("attempt-"+run.name[-12:])
    root.mkdir()
    report=dict(calls=[])
    try:
        runtime,work,catalog=(root/name for name in ("r","w","c"))
        work.mkdir()
        catalog.mkdir()
        ac.stage(runtime,native_only=True)
        binaries=stage_model(runtime,"0.5b",report)
        worker=runtime/"profile_local_runtime.py"
        atomic_write(worker,Path(__file__).read_bytes())
        with ZipFile(CACHE/RUNTIME) as archive, archive.open("llama-bench.exe") as binary:
            binary_bytes=binary.read(408065)
            if len(binary_bytes)!=408064:
                raise ValueError("Unexpected pinned benchmark executable size")
            bench=binaries/"llama-bench.exe"
            atomic_write(bench,binary_bytes)
            report["bench_sha256"]=hashlib.sha256(binary_bytes).hexdigest()
        model=str(binaries/MODELS["0.5b"][0])
        calls=(
            ("cold_micro","The first positive integer is",4,None),
            ("cold_typed","<|im_start|>user\nChọn công cụ. A: tính tỷ số. B: tìm thuyết minh. "
             "Câu hỏi: Biên lợi nhuận gộp là bao nhiêu? Chỉ trả một mã.<|im_end|>\n<|im_start|>assistant\n",2,
             'root ::= "A" | "B"\n'),
            ("cold_typed_long","<|im_start|>user\nChọn công cụ. A: tính tỷ số. B: tìm thuyết minh. "
             +"Văn bản kiểm tra mô tả quy trình lập báo cáo theo từng kỳ kế toán. "*14
             +"Câu hỏi: Biên lợi nhuận gộp là bao nhiêu? Chỉ trả một mã.<|im_end|>\n<|im_start|>assistant\n",2,
             'root ::= "A" | "B"\n'),
        )
        if routing=="reuse":
            calls=tuple((label,None,None,None) for label in ("isolated_decode_1","isolated_decode_2","warm_decode"))
        elif routing:
            menu="C: niên độ. B: thuyết minh. A: số liệu.\n" if routing=="reverse" else "A: số liệu. B: thuyết minh. C: niên độ.\n"
            questions=(
                ("variance_explanation","Điều gì khiến giá vốn tăng?","B"),
                ("fiscal_calendar","Năm tài chính bắt đầu khi nào?","C"),
                ("numeric_ratio","Biên lợi nhuận gộp là bao nhiêu?","A"),
                ("cashflow_explanation","Vì sao dòng tiền hoạt động giảm?","B"),
            )
            calls=tuple((key,f"<|im_start|>user\n{menu}{question}\nChỉ trả mã.<|im_end|>\n<|im_start|>assistant\n",2,
                         'root ::= "A" | "B" | "C"\n') for key,question,_ in questions)
            report["expected_routes"]={key:expected for key,_,expected in questions}
            report["route_menu_order"]=routing
        else:
            calls=(*calls,("warm_decode",None,None,None))
        with worker_profile(root,runtime,catalog,work,run,"llm-runtime",report) as active:
            for label,prompt,tokens,grammar in calls:
                item=work/label
                item.mkdir()
                common=["-m",model,"-b","64","-ub","32","-t","1","-ngl","0"]
                if prompt is None:
                    repetitions="2" if label=="warm_decode" else "1"
                    command=[str(bench),*common,"-p","0","-n","0","-pg","1,2","-r",repetitions,"-o","json",
                             "--progress","--no-warmup"]
                else:
                    atomic_write(item/"prompt.txt",prompt.encode())
                    command=[str(binaries/"llama-cli.exe"),*common,"--no-repack","-f",str(item/"prompt.txt"),"-c","1024","-n",str(tokens),
                        "--temp","0","--no-conversation","--no-display-prompt","--simple-io","--no-warmup","--verbose-prompt"]
                    if grammar:
                        atomic_write(item/"output.gbnf",grammar.encode())
                        command.extend(("--grammar-file",str(item/"output.gbnf")))
                proof=ac.execute(item,runtime,["-I","-B",str(worker),"--child",*command],active,10000,measure_rss=True)
                events=item/"events.jsonl"
                telemetry=[json.loads(line) for line in read_bounded(events,16384,expected_root=item).splitlines()] if events.exists() else []
                output=item/"output.bin"
                content=read_bounded(output,8192,expected_root=item).decode(errors="replace") if output.exists() else ""
                row=dict(label=label,proof=proof,telemetry=telemetry,output=content)
                if "expected_routes" in report:
                    value=content.strip().removesuffix(" [end of text]").strip()
                    row["route"]=value if proof["exit_code"]==0 and value in ("A","B","C") else None
                    row["raw_correct"]=row["route"]==report["expected_routes"][label]
                report["calls"].append(row)
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        save(run,"LOCAL_CPU_RUNTIME_MICROPROBE.json",report)
    return 0


if __name__=="__main__":
    if sys.argv[1:2]==["--child"]:
        raise SystemExit(child(sys.argv[2:]))
    routing={():None,("--routing",):"forward",("--routing-reversed",):"reverse",("--matched-reuse",):"reuse"}
    if tuple(sys.argv[1:]) not in routing:
        raise SystemExit("usage: profile_local_runtime.py [--routing | --routing-reversed | --matched-reuse]")
    raise SystemExit(profile(routing=routing[tuple(sys.argv[1:])]))
