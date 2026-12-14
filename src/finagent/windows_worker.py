"""Single-use Windows worker with actual Job Object limits, NOT a full sandbox.

Only server-catalogued synthetic bytes may be dispatched. Restricted-token launch
is attempted; privilege failure is recorded and fallback is confined to that profile.
No filesystem ACL, AppContainer or firewall changes are performed here.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from .contracts.base import ContractError
from .contracts.native import WorkerRequest, WorkerResponse
from .local_store import SyntheticCatalog, atomic_write, digest, read_bounded, retry_windows_file_operation, strict_json, workspace_bytes
from .public_development import require_profile


class BasicLimits(c.Structure):
    _fields_=[("process_time",c.c_int64),("job_time",c.c_int64),("flags",w.DWORD),("min_working_set",c.c_size_t),
              ("max_working_set",c.c_size_t),("active_processes",w.DWORD),("affinity",c.c_size_t),("priority",w.DWORD),("scheduling",w.DWORD)]
class IoCounters(c.Structure):
    _fields_=[(name,c.c_uint64) for name in ("read_ops","write_ops","other_ops","read_bytes","write_bytes","other_bytes")]
class ExtendedLimits(c.Structure):
    _fields_=[("basic",BasicLimits),("io",IoCounters),("process_memory",c.c_size_t),("job_memory",c.c_size_t),
              ("peak_process_memory",c.c_size_t),("peak_job_memory",c.c_size_t)]
class Accounting(c.Structure):
    _fields_=[("user_time",c.c_int64),("kernel_time",c.c_int64),("period_user",c.c_int64),("period_kernel",c.c_int64),
              ("page_faults",w.DWORD),("total_processes",w.DWORD),("active_processes",w.DWORD),("terminated_processes",w.DWORD)]
class CpuRate(c.Structure):_fields_=[("flags",w.DWORD),("rate",w.DWORD)]
class Startup(c.Structure):
    _fields_=[("cb",w.DWORD),("reserved",w.LPWSTR),("desktop",w.LPWSTR),("title",w.LPWSTR),
              *[(name,w.DWORD) for name in ("x","y","xsize","ysize","xchars","ychars","fill","flags")],
              ("show",w.WORD),("reserved_size",w.WORD),("reserved_bytes",c.POINTER(c.c_byte)),
              ("stdin",w.HANDLE),("stdout",w.HANDLE),("stderr",w.HANDLE)]
class ProcessInfo(c.Structure):_fields_=[("process",w.HANDLE),("thread",w.HANDLE),("pid",w.DWORD),("tid",w.DWORD)]


class WindowsJob:
    def __init__(self,ram_bytes,wall_ms,cpu_slots=1):
        if os.name!="nt":raise ContractError("WINDOWS_WORKER_UNAVAILABLE")
        self.k=c.WinDLL("kernel32",use_last_error=True);self.a=c.WinDLL("advapi32",use_last_error=True)
        signatures={"CreateJobObjectW":([c.c_void_p,w.LPCWSTR],w.HANDLE),
            "SetInformationJobObject":([w.HANDLE,c.c_int,c.c_void_p,w.DWORD],w.BOOL),
            "QueryInformationJobObject":([w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.c_void_p],w.BOOL),
            "AssignProcessToJobObject":([w.HANDLE,w.HANDLE],w.BOOL),"TerminateJobObject":([w.HANDLE,w.UINT],w.BOOL),
            "ResumeThread":([w.HANDLE],w.DWORD),"CloseHandle":([w.HANDLE],w.BOOL),
            "WaitForSingleObject":([w.HANDLE,w.DWORD],w.DWORD),"GetExitCodeProcess":([w.HANDLE,c.POINTER(w.DWORD)],w.BOOL),
            "TerminateProcess":([w.HANDLE,w.UINT],w.BOOL),"GetCurrentProcess":([],w.HANDLE),
            "CreateProcessW":([w.LPCWSTR,w.LPWSTR,c.c_void_p,c.c_void_p,w.BOOL,w.DWORD,c.c_void_p,w.LPCWSTR,c.POINTER(Startup),c.POINTER(ProcessInfo)],w.BOOL)}
        for name,(args,result) in signatures.items():
            f=getattr(self.k,name);f.argtypes=args;f.restype=result
        self.handle=self.k.CreateJobObjectW(None,None);self.process=None;self.identity_error=None;self.identity_stage=None;self.restricted=False
        if not self.handle:raise ContractError("JOB_CREATE_FAILED")
        limits=ExtendedLimits();limits.basic.flags=0x2000|0x8|0x100|0x200|0x4
        # Windows venv python.exe is a redirector that launches the base interpreter.
        # Both processes remain in this job; no further child slot is available.
        limits.basic.active_processes=2;limits.basic.job_time=max(1,wall_ms)*10_000
        limits.process_memory=ram_bytes;limits.job_memory=ram_bytes
        self.cpu_limit_ms=wall_ms
        try:
            self._set(9,limits)
            self._set(6,w.DWORD(0))  # Explicit terminate-at-end-of-job action.
            self.cpu_rate=CpuRate(1|4,max(1,min(10000,10000*cpu_slots//(os.cpu_count() or 1))))
            self._set(15,self.cpu_rate)
        except BaseException:self.close();raise
    def _set(self,kind,value):
        if not self.k.SetInformationJobObject(self.handle,kind,c.byref(value),c.sizeof(value)):
            raise ContractError("JOB_LIMIT_SETUP_FAILED")
    def _restricted_launch(self,args):
        token=w.HANDLE();restricted=w.HANDLE()
        self.a.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,c.POINTER(w.HANDLE)];self.a.OpenProcessToken.restype=w.BOOL
        self.a.CreateRestrictedToken.argtypes=[w.HANDLE,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,c.c_void_p,w.DWORD,c.c_void_p,c.POINTER(w.HANDLE)]
        self.a.CreateRestrictedToken.restype=w.BOOL
        self.a.CreateProcessAsUserW.argtypes=[w.HANDLE,*self.k.CreateProcessW.argtypes];self.a.CreateProcessAsUserW.restype=w.BOOL
        try:
            self.identity_stage="OpenProcessToken"
            if not self.a.OpenProcessToken(self.k.GetCurrentProcess(),0xB, c.byref(token)):
                self.identity_error=c.get_last_error();return False
            self.identity_stage="CreateRestrictedToken"
            if not self.a.CreateRestrictedToken(token,1,0,None,0,None,0,None,c.byref(restricted)):
                self.identity_error=c.get_last_error();return False
            self.identity_stage="CreateProcessAsUserW"
            if not self.a.CreateProcessAsUserW(restricted,*args):self.identity_error=c.get_last_error();return False
            self.restricted=True;return True
        finally:
            if restricted:self.k.CloseHandle(restricted)
            if token:self.k.CloseHandle(token)
    def launch(self,argv,cwd: Path,environment: dict[str,str]):
        startup=Startup();startup.cb=c.sizeof(startup);info=ProcessInfo()
        cmd=c.create_unicode_buffer(subprocess.list2cmdline(argv))
        block=c.create_unicode_buffer("\0".join(f"{k}={v}" for k,v in sorted(environment.items(),key=lambda p:p[0].upper()))+"\0\0")
        args=(argv[0],cmd,None,None,False,0x08000000|0x4|0x400,block,str(cwd),c.byref(startup),c.byref(info))
        if not self._restricted_launch(args):
            cmd.value=subprocess.list2cmdline(argv)
            if not self.k.CreateProcessW(*args):raise ContractError("WORKER_START_FAILED")
        self.process=info.process;self.pid=info.pid
        try:
            # The first instruction cannot execute before assignment/limits.
            if not self.k.AssignProcessToJobObject(self.handle,self.process):raise ContractError("WORKER_JOB_ASSIGN_FAILED")
            if self.k.ResumeThread(info.thread)==0xffffffff:raise ContractError("WORKER_RESUME_FAILED")
        except BaseException:
            self.k.TerminateProcess(self.process,125);raise
        finally:self.k.CloseHandle(info.thread)
    def running(self):return self.k.WaitForSingleObject(self.process,0)==258
    def terminate(self):
        if not self.k.TerminateJobObject(self.handle,124):raise ContractError("WORKER_TERMINATION_FAILED")
        if self.k.WaitForSingleObject(self.process,5000)!=0:raise ContractError("WORKER_TERMINATION_TIMEOUT")
    def enforce_cpu_budget(self):
        # Windows checks JOB_TIME periodically and observed termination overshot
        # a tiny canary budget. Poll cumulative OS user+kernel accounting as well;
        # this is a supervisor guard (10 ms polling), not an OS CPU-time hard cap.
        accounting=Accounting()
        if not self.k.QueryInformationJobObject(self.handle,1,c.byref(accounting),c.sizeof(accounting),None):raise ContractError("WORKER_METRICS_FAILED")
        if (accounting.user_time+accounting.kernel_time)/10000>=self.cpu_limit_ms:
            self.terminate();return True
        return False
    def _enumerate_pids(self, slots=2):
        """Grow only on ERROR_MORE_DATA, independently of the active-process limit."""
        for _ in range(3):
            class ProcessList(c.Structure):
                _fields_=[("assigned",w.DWORD),("count",w.DWORD),("ids",c.c_size_t*slots)]

            ids=ProcessList()
            ok=self.k.QueryInformationJobObject(self.handle,3,c.byref(ids),c.sizeof(ids),None)
            error=c.get_last_error() if not ok else 0
            listed=tuple(p for p in ids.ids[:min(ids.count,slots)] if p)
            complete=bool(ok and ids.assigned==ids.count==len(set(listed)))
            if error!=234 or not slots<ids.assigned<=32:
                return listed,complete,ids.assigned,slots
            if _==2:
                return listed,False,ids.assigned,slots
            slots=ids.assigned

    def sample_tree_memory(self):
        """Return partial observations explicitly when membership or access churns."""
        class MemoryCounters(c.Structure):
            _fields_=[("cb",w.DWORD),("faults",w.DWORD),*[(n,c.c_size_t) for n in
                ("peak_ws","working_set","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")]]
        pids,complete,assigned,slots=self._enumerate_pids()
        self.k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];self.k.OpenProcess.restype=w.HANDLE
        self.k.IsProcessInJob.argtypes=[w.HANDLE,w.HANDLE,c.POINTER(w.BOOL)]
        self.k.IsProcessInJob.restype=w.BOOL
        psapi=c.WinDLL("psapi",use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,c.c_void_p,w.DWORD];psapi.GetProcessMemoryInfo.restype=w.BOOL
        total=0;measured=0
        for pid in dict.fromkeys(pids):
            owned=pid!=self.pid
            handle=self.k.OpenProcess(0x1000,False,pid) if owned else self.process
            if not handle:
                continue
            try:
                belongs=w.BOOL()
                if not self.k.IsProcessInJob(handle,self.handle,c.byref(belongs)) or not belongs.value:
                    continue
                info=MemoryCounters();info.cb=c.sizeof(info)
                if psapi.GetProcessMemoryInfo(handle,c.byref(info),info.cb):
                    total+=info.working_set
                    measured+=1
            finally:
                if owned:self.k.CloseHandle(handle)
        if complete and measured==assigned:
            after,stable,_,_=self._enumerate_pids(slots)
            complete=stable and set(after)==set(pids)
        else:
            complete=False
        return total if measured else None,complete and measured>0,assigned,slots

    def sampled_tree_rss(self):
        total,complete,_,_=self.sample_tree_memory()
        return total if complete else None
    def sampled_aggregate_memory(self):
        """Coordinator private commit plus conservative child Job peak commit.

        Sum of peaks is an upper bound, not a simultaneous RSS measurement.
        Includes coordinator buffers/IPC and all resident child runtime/models.
        """
        class Memory(c.Structure):
            _fields_=[('cb',w.DWORD),('faults',w.DWORD),*[(n,c.c_size_t) for n in
                ('peak_ws','working_set','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]]
        psapi=c.WinDLL('psapi',use_last_error=True);psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,c.c_void_p,w.DWORD];psapi.GetProcessMemoryInfo.restype=w.BOOL
        info=Memory();info.cb=c.sizeof(info);limits=ExtendedLimits()
        if not psapi.GetProcessMemoryInfo(self.k.GetCurrentProcess(),c.byref(info),info.cb):raise ContractError('COORDINATOR_MEMORY_QUERY_FAILED')
        if not self.k.QueryInformationJobObject(self.handle,9,c.byref(limits),c.sizeof(limits),None):raise ContractError('WORKER_METRICS_FAILED')
        return {'coordinator_private_bytes':info.private,'coordinator_rss_bytes':info.working_set,
            'worker_peak_committed_bytes':limits.peak_job_memory,'aggregate_committed_upper_bound':info.private+limits.peak_job_memory}
    def metrics(self):
        limits=ExtendedLimits();accounting=Accounting();rate=CpuRate();exit_code=w.DWORD()
        # Kernel process-exit notification can precede Job accounting updates.
        # Require the whole job to drain; never infer tree cleanup from parent exit.
        until=time.monotonic()+2
        while True:
            if not self.k.QueryInformationJobObject(self.handle,1,c.byref(accounting),c.sizeof(accounting),None):raise ContractError("WORKER_METRICS_FAILED")
            if accounting.active_processes==0:break
            if time.monotonic()>=until:raise ContractError("WORKER_TREE_NOT_DRAINED")
            time.sleep(.005)
        for kind,value in ((9,limits),(1,accounting),(15,rate)):
            if not self.k.QueryInformationJobObject(self.handle,kind,c.byref(value),c.sizeof(value),None):raise ContractError("WORKER_METRICS_FAILED")
        self.k.GetExitCodeProcess(self.process,c.byref(exit_code))
        return {"peak_job_committed_bytes":limits.peak_job_memory,"job_cpu_ms":(accounting.user_time+accounting.kernel_time)/10000,
                "total_processes":accounting.total_processes,"active_processes":accounting.active_processes,"exit_code":exit_code.value,
                "memory_limit_bytes":limits.job_memory,"active_process_limit":limits.basic.active_processes,"cpu_rate_per_10000":rate.rate,
                "job_limit_flags":limits.basic.flags,"restricted_privileges_launch":self.restricted,"restricted_launch_error":self.identity_error,
                "restricted_launch_stage":self.identity_stage}
    def close(self):
        if self.handle:self.k.CloseHandle(self.handle);self.handle=None
        if self.process:self.k.CloseHandle(self.process);self.process=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()


def worker_environment(temp: Path):
    # -I additionally ignores Python environment injection. No inherited PATH/key/token.
    root=os.environ.get("SystemRoot",r"C:\Windows")
    return {"SystemRoot":root,"WINDIR":root,"TEMP":str(temp),"TMP":str(temp),"PYTHONUTF8":"1","PYTHONNOUSERSITE":"1",
            "PYTHONDONTWRITEBYTECODE":"1","OMP_NUM_THREADS":"1","OPENBLAS_NUM_THREADS":"1"}


@dataclass(frozen=True)
class WorkerRun:
    state: str
    response: WorkerResponse | None
    directory: Path
    evidence: dict


class NativeWorker:
    def __init__(self,runtime_root: Path,catalog: SyntheticCatalog,*,authorizer=None):
        if catalog.public_development is not None:
            catalog.public_development.require_root(runtime_root)
            if authorizer is None:
                raise ContractError("PUBLIC_DEVELOPMENT_COMPOSITION")
        runtime_root.mkdir(parents=True,exist_ok=True);self.root=runtime_root.resolve(strict=True);self.catalog=catalog
        self.authorizer=authorizer
        self._slot=threading.Lock()
    def run(self,data: bytes,request: WorkerRequest,*,cancel: threading.Event | None=None) -> WorkerRun:
        if not self._slot.acquire(blocking=False):raise ContractError("WORKER_BUSY")
        try:return self._run(data,request,cancel=cancel)
        finally:self._slot.release()
    def _run(self,data: bytes,request: WorkerRequest,*,cancel: threading.Event | None=None) -> WorkerRun:
        self.catalog.require(data)
        if digest(data)!=request.source.sha256:raise ContractError("SOURCE_HASH_MISMATCH")
        policy=require_profile(self.catalog.public_development,request.execution)
        if policy is not None:
            policy.native_request(request,self.root)
            policy.verify_runtime()
            policy.authorize(request.execution,self.authorizer,"process")
        now=int(time.monotonic()*1000)
        if request.execution.deadline.clock_id!="host-monotonic":raise ContractError("INVALID_CLOCK")
        wall_ms=request.execution.deadline.remaining_ms(now_ms=now,clock_id="host-monotonic")
        if wall_ms==0:raise ContractError("DEADLINE_EXCEEDED")
        if request.attempt.epoch>request.budget.max_attempts:raise ContractError("ATTEMPT_LIMIT")
        if request.budget.max_threads!=1:raise ContractError("NATIVE_SINGLE_THREAD_PROFILE_REQUIRED")
        if request.budget.ram_bytes>512_000_000 or request.budget.cpu_slots!=1 or request.budget.vram_bytes!=0 or wall_ms>60_000:
            raise ContractError("OUTSIDE_CONTROLLED_WORKER_PROFILE")
        directory=self.root/("attempt-"+uuid.uuid4().hex);directory.mkdir();(directory/"tmp").mkdir()
        atomic_write(directory/"source.pdf",data);atomic_write(directory/"request.json",request.model_dump_json().encode())
        start=time.perf_counter();ready_ms=None;state="FAILED";response=None;evidence={}
        rss=TreeRssProfile()
        temp_peak=workspace_bytes(directory)
        try:
            with WindowsJob(request.budget.ram_bytes,wall_ms,request.budget.cpu_slots) as job:
                job.launch([sys.executable,"-I","-B","-m","finagent.native_worker_main",str(directory),str(self.catalog.root)],directory,worker_environment(directory/"tmp"))
                while job.running():
                    elapsed=(time.perf_counter()-start)*1000
                    if ready_ms is None and (directory/"ready.json").exists():ready_ms=elapsed
                    if cancel is not None and cancel.is_set():state="CANCELLED";job.terminate();break
                    if int(time.monotonic()*1000)>=request.execution.deadline.monotonic_ms:
                        state="TIMED_OUT";job.terminate();break
                    if job.enforce_cpu_budget():state="CPU_LIMIT";break
                    temp_bytes=workspace_bytes(directory)
                    temp_peak=max(temp_peak,temp_bytes)
                    if temp_bytes>request.budget.temp_bytes:
                        state="TEMP_LIMIT";job.terminate();break
                    rss.observe(job)
                    time.sleep(.01)
                evidence=job.metrics()
                evidence["supervisor_stop_trigger"]=state
                # Draining/querying the killed tree can cross the absolute
                # deadline after a CPU guard fired in the same polling turn.
                # Deadline outcome takes precedence; keep the physical trigger.
                if state!="CANCELLED" and int(time.monotonic()*1000)>=request.execution.deadline.monotonic_ms:
                    state="TIMED_OUT"
                if state not in ("CANCELLED","TIMED_OUT","TEMP_LIMIT","CPU_LIMIT"):
                    path=directory/"response.json"
                    if path.is_file():
                        raw=read_bounded(path,request.limits.max_output_bytes)
                        strict_json(raw,request.limits.max_output_bytes)
                        response=WorkerResponse.model_validate_json(raw)
                        if response.attempt!=request.attempt or response.result is not None and response.result.source!=request.source:raise ContractError("STALE_WORKER_RESULT")
                        state="COMPLETED" if response.status=="OK" else "FAILED"
            evidence.update(wall_ms=(time.perf_counter()-start)*1000,startup_to_ready_ms=ready_ms,
                identity_scope="privileges_disabled_only" if evidence.get("restricted_privileges_launch") else "inherited_identity_controlled_fixture_fallback",
                filesystem_confinement="NOT_ENFORCED",network_denial="NOT_ENFORCED",untrusted_processing="NOT_READY",
                cpu_time_enforcement="supervisor_OS_accounting_poll_10ms_plus_periodic_Job_backup",
                max_threads="environment_hint_not_OS_thread_limit")
            evidence.update(rss.evidence(),sampled_peak_temp_bytes=temp_peak)
            return WorkerRun(state,response,directory,evidence)
        finally:
            cleanup=time.perf_counter()
            (directory/"source.pdf").unlink(missing_ok=True);(directory/"request.json").unlink(missing_ok=True)
            evidence["cleanup_ms"]=(time.perf_counter()-cleanup)*1000
            evidence["retained_synthetic_bytes"]=workspace_bytes(directory)

    def purge_attempt(self,directory: Path):
        # Only an explicitly supplied, server-generated attempt under this configured root.
        resolved=directory.resolve(strict=True)
        if resolved.parent!=self.root or not resolved.name.startswith("attempt-") or directory.is_symlink():raise ContractError("UNSAFE_PURGE_PATH")

        def retry_locked_entry(operation,path,error):
            if not isinstance(error,PermissionError) or getattr(error,"winerror",None) not in (32,33):
                raise error
            retry_windows_file_operation(operation,path)

        shutil.rmtree(resolved,onexc=retry_locked_entry)


class TreeRssProfile:
    """Keep incomplete sums out of the complete sampled working-set peak."""
    def __init__(self):
        self.peak=None
        self.partial_peak=None
        self.complete=0
        self.partial=0
        self.unavailable=0
        self.assigned=0
        self.slots=0

    def observe(self,job):
        total,complete,assigned,slots=job.sample_tree_memory()
        self.assigned=max(self.assigned,assigned)
        self.slots=max(self.slots,slots)
        if complete:
            self.complete+=1
            self.peak=max(self.peak or 0,total)
        else:
            self.unavailable+=1
            if total is not None:
                self.partial+=1
                self.partial_peak=max(self.partial_peak or 0,total)

    def evidence(self):
        coverage="PARTIAL" if self.unavailable else "ALL_POLLED_SAMPLES" if self.complete else "NO_SAMPLES"
        return dict(sampled_peak_tree_rss_bytes=self.peak,rss_samples_available=self.complete,
                    rss_samples_unavailable=self.unavailable,rss_samples_partial=self.partial,
                    sampled_peak_partial_tree_rss_bytes=self.partial_peak,rss_sample_coverage=coverage,
                    rss_max_assigned_pids=self.assigned,rss_max_buffer_slots=self.slots,sampling_interval_ms=10)
