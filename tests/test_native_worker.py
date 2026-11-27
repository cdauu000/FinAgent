import ctypes
import json
import os
from pathlib import Path
import sys
import threading
import time

import pytest

from finagent.contracts.base import ContractError
from finagent.windows_worker import NativeWorker, WindowsJob, worker_environment
from test_native_pdf import harness, request_for


def test_actual_worker_typed_ipc_job_limits_and_cleanup(harness):
    _,ctx,_,catalog,store=harness;request=request_for(harness,"native.pdf")
    worker=NativeWorker(store.root/"workers",catalog)
    run=worker.run(store.read(request.source,ctx),request)
    assert run.state=="COMPLETED",run.evidence
    assert run.response.result.route=="NATIVE" and run.response.attempt==request.attempt
    assert run.evidence["peak_job_committed_bytes"]>0 and run.evidence["active_process_limit"]==2
    # Cumulative Job accounting can include rejected process creation attempts;
    # the actual hard cap is checked independently by the child-process canary.
    assert run.evidence["active_processes"]==0 and run.evidence["total_processes"]>=2
    assert run.evidence["network_denial"]=="NOT_ENFORCED" and run.evidence["untrusted_processing"]=="NOT_READY"
    assert not (run.directory/"source.pdf").exists() and (run.directory/"output/page-0.png").is_file()
    worker.purge_attempt(run.directory);assert not run.directory.exists()


def test_timeout_cancel_and_attempt_deadline_guards(harness):
    _,ctx,_,catalog,store=harness;request=request_for(harness,"scan.pdf")
    worker=NativeWorker(store.root/"workers",catalog);data=store.read(request.source,ctx)
    expired=request.model_copy(update={"execution":ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":0})})})
    with pytest.raises(ContractError,match="DEADLINE_EXCEEDED"):worker.run(data,expired)
    short=request.model_copy(update={"execution":ctx.model_copy(update={"deadline":ctx.deadline.model_copy(update={"monotonic_ms":int(time.monotonic()*1000)+50})})})
    run=worker.run(data,short);assert run.state=="TIMED_OUT" and run.response is None
    event=threading.Event();event.set()
    run=worker.run(data,request,cancel=event);assert run.state=="CANCELLED" and run.evidence["active_processes"]==0
    with pytest.raises(ContractError,match="UNSAFE_PURGE_PATH"):worker.purge_attempt(store.root)


def test_os_job_denies_child_process_and_environment_secret(harness,monkeypatch):
    _,_,_,_,store=harness
    directory=store.root/"canary";directory.mkdir();monkeypatch.setenv("FINAGENT_TEST_SECRET","never-in-child")
    # This controlled canary only attempts a child that immediately exits. The
    # Job Object active-process hard limit must deny it before it can execute.
    script="""import json,os,subprocess,sys
from pathlib import Path
denied=False
try:subprocess.run([sys.executable,'-I','-c','pass'],check=True)
except OSError:denied=True
Path('canary.json').write_text(json.dumps({'child_denied':denied,'secret_inherited':'FINAGENT_TEST_SECRET' in os.environ}))
"""
    with WindowsJob(128_000_000,5000) as job:
        job.launch([sys.executable,"-I","-c",script],directory,worker_environment(directory))
        until=time.monotonic()+5
        while job.running() and time.monotonic()<until:time.sleep(.01)
        assert not job.running()
        metrics=job.metrics();assert metrics["active_processes"]==0
    observed=json.loads((directory/"canary.json").read_text())
    assert observed=={"child_denied":True,"secret_inherited":False}


def test_os_job_memory_limit_is_queried_and_allocation_fails(harness):
    store=harness[-1];directory=store.root/"memory-canary";directory.mkdir()
    script="""from pathlib import Path
try:
 data=bytearray(200_000_000)
 Path('unexpected').write_text('allocated')
except MemoryError:Path('memory-denied').write_text('denied')
"""
    with WindowsJob(64_000_000,5000) as job:
        job.launch([sys.executable,"-I","-c",script],directory,worker_environment(directory))
        until=time.monotonic()+5
        while job.running() and time.monotonic()<until:time.sleep(.01)
        assert not job.running();metrics=job.metrics()
        assert metrics["memory_limit_bytes"]==64_000_000
    assert not (directory/"unexpected").exists() and (directory/"memory-denied").exists()


def test_filesystem_scope_is_explicitly_not_enforced(harness):
    store=harness[-1];directory=store.root/"filesystem-canary";directory.mkdir()
    outside=store.root/"authored-outside-worker.txt";outside.write_text("synthetic canary",encoding="ascii")
    script="from pathlib import Path; import json; p=Path("+repr(str(outside))+ "); Path('fs.json').write_text(json.dumps({'outside_worker_readable':p.read_text()=='synthetic canary'}))"
    with WindowsJob(64_000_000,5000) as job:
        job.launch([sys.executable,"-I","-c",script],directory,worker_environment(directory))
        until=time.monotonic()+5
        while job.running() and time.monotonic()<until:time.sleep(.01)
        assert not job.running();assert job.metrics()["active_processes"]==0
    # This is evidence of a missing control. It MUST keep the real-input gate closed.
    assert json.loads((directory/"fs.json").read_text())["outside_worker_readable"] is True


def test_supervisor_cpu_time_budget_terminates_busy_tree(harness):
    directory=harness[-1].root/"cpu-canary";directory.mkdir()
    with WindowsJob(64_000_000,100) as job:
        job.launch([sys.executable,"-I","-c","while True: pass"],directory,worker_environment(directory))
        until=time.monotonic()+4
        while job.running() and time.monotonic()<until:
            if job.enforce_cpu_budget():break
            time.sleep(.01)
        if job.running():job.terminate();pytest.fail("CPU-time supervisor did not terminate busy worker")
        metrics=job.metrics()
        assert metrics["job_cpu_ms"]>=100 and metrics["active_processes"]==0 and metrics["exit_code"]!=0
