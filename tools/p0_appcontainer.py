"""Manual P0 AppContainer diagnostic. All Windows mutations are scoped to one authored attempt."""
from contextlib import ExitStack, contextmanager
import ctypes as c
from ctypes import wintypes as w
from datetime import datetime, timezone
import hashlib
import importlib.metadata as md
from ipaddress import IPv4Address, IPv4Network
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import time
import uuid
from xml.etree import ElementTree

from evidence_runs import new_run,save
from finagent.contracts.base import ContractError
from finagent.contracts.native import LocaleProfile,NativeWindowResponse,WorkerResponse
from finagent.contracts.ocr import OcrAdmissionDispatch,OcrItem,OcrWorkerResponse
from finagent.financial_inputs import resolve_hybrid_slots
from finagent.local_store import SyntheticCatalog,digest,read_bounded,retry_windows_file_operation
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_permit import installation_bytes,require_permit
from finagent.ocr_telemetry import read_worker_stages
from finagent.ocr_worker import OcrRun
from finagent.registry import RegistryDocument,bundle_digest
from finagent.windows_worker import TreeRssProfile,WorkerRun
from finagent.windows_worker import ProcessInfo,Startup,WindowsJob,worker_environment
from profile_m6 import native_setup
from profile_m6_ocr import setup

REPO=Path(__file__).resolve().parents[1]
ROOT=Path("D:/FinAgentRuntime/M7-Canary")
REUSABLE_RUN="20261129T013753Z-683522cd40114049b1d5a5e1b1f155dc"
M7_FIXTURE=REPO/"artifacts/m7/runs/20261129T001327Z-d62ca9d86e2648078b3c21ffa4dc411f/fixture"
CANARY_CASES=("input_read","input_write_denied","runtime_read","runtime_write_denied","sibling_read_denied",
    "sibling_write_denied","cross_tenant_read_denied","cross_tenant_write_denied","broker_read_denied",
    "broker_write_denied","outside_read_denied","outside_write_denied","broker_process_denied",
    "loopback_denied","env_marker_absent","work_write")
CHILD=r'''import ctypes as c,json,socket,sys
from ctypes import wintypes as w
k=c.WinDLL('kernel32',use_last_error=True)
a=c.WinDLL('advapi32',use_last_error=True)
k.GetCurrentProcess.restype=w.HANDLE
k.IsProcessInJob.argtypes=[w.HANDLE,w.HANDLE,c.POINTER(w.BOOL)]
a.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,c.POINTER(w.HANDLE)]
a.GetTokenInformation.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD)]
a.ConvertSidToStringSidW.argtypes=[c.c_void_p,c.POINTER(w.LPWSTR)]
k.LocalFree.argtypes=[c.c_void_p]
k.CloseHandle.argtypes=[w.HANDLE]
process=k.GetCurrentProcess(); token=w.HANDLE(); job=w.BOOL(); app=w.DWORD(); length=w.DWORD()
member=bool(k.IsProcessInJob(process,None,c.byref(job)) and job.value)
sid=None; capabilities=None
if a.OpenProcessToken(process,8,c.byref(token)):
    try:
        a.GetTokenInformation(token,29,c.byref(app),c.sizeof(app),c.byref(length))
        if app.value:
            for kind in (31,30):
                a.GetTokenInformation(token,kind,None,0,c.byref(length))
                if not 0<length.value<=65536: continue
                buffer=c.create_string_buffer(length.value)
                if not a.GetTokenInformation(token,kind,buffer,length.value,c.byref(length)): continue
                if kind==30:
                    capabilities=w.DWORD.from_buffer(buffer).value
                else:
                    value=w.LPWSTR()
                    if a.ConvertSidToStringSidW(c.c_void_p.from_buffer(buffer),c.byref(value)):
                        try: sid=value.value
                        finally: k.LocalFree(c.cast(value,c.c_void_p))
    finally:
        k.CloseHandle(token)
try:
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as client:
        client.settimeout(.25)
        client.connect((sys.argv[2],int(sys.argv[1])))
    network='ALLOWED'
except OSError as e:
    network='ERROR_'+str(getattr(e,'winerror',None) or e.errno)
print(json.dumps(dict(pid=k.GetCurrentProcessId(),appcontainer=bool(app.value),job=member,sid=sid,
                      capabilities=capabilities,connection=network)))
'''


def winapi(dll,name,result,*args):
    function=getattr(dll,name)
    function.restype=result
    function.argtypes=args
    return function


class ExtendedStartup(c.Structure):
    _fields_=[("startup",Startup),("attributes",c.c_void_p)]


class Capabilities(c.Structure):
    _fields_=[("sid",c.c_void_p),("entries",c.c_void_p),("count",w.DWORD),("reserved",w.DWORD)]


def check(ok,stage):
    if not ok:
        raise OSError(c.get_last_error(),stage)


def sid_string(advapi,kernel,sid):
    pointer=w.LPWSTR()
    convert=winapi(advapi,"ConvertSidToStringSidW",w.BOOL,c.c_void_p,c.POINTER(w.LPWSTR))
    check(convert(sid,c.byref(pointer)),"ConvertSidToStringSidW")
    try:
        return pointer.value
    finally:
        winapi(kernel,"LocalFree",w.HANDLE,w.HANDLE)(c.cast(pointer,w.HANDLE))


@contextmanager
def profile(name,run,report,*,intent="P0_PROFILE_INTENT.json"):
    userenv=c.WinDLL("userenv",use_last_error=True)
    kernel=c.WinDLL("kernel32",use_last_error=True)
    advapi=c.WinDLL("advapi32",use_last_error=True)
    create=winapi(userenv,"CreateAppContainerProfile",c.c_long,w.LPCWSTR,w.LPCWSTR,w.LPCWSTR,c.c_void_p,w.DWORD,c.POINTER(c.c_void_p))
    delete=winapi(userenv,"DeleteAppContainerProfile",c.c_long,w.LPCWSTR)
    pointer=c.c_void_p()
    save(run,intent,dict(name=name,capabilities=0,rollback="DeleteAppContainerProfile only for successful create"))
    outcome=create(name,name,"FinAgent authored synthetic P0",None,0,c.byref(pointer))
    report["profile_create_hresult"]=f"0x{outcome & 0xffffffff:08x}"
    if outcome!=0:
        raise RuntimeError("APP_CONTAINER_PROFILE_CREATE")
    try:
        sid=sid_string(advapi,kernel,pointer)
        report["profile_sid"]=sid
        folder=w.LPWSTR()
        get=winapi(userenv,"GetAppContainerFolderPath",c.c_long,w.LPCWSTR,c.POINTER(w.LPWSTR))
        code=get(sid,c.byref(folder))
        report["profile_storage_hresult"]=f"0x{code & 0xffffffff:08x}"
        if code!=0 or not folder.value:
            raise RuntimeError("APP_CONTAINER_STORAGE_UNVERIFIED")
        try:
            location=Path(folder.value)
        finally:
            c.WinDLL("ole32").CoTaskMemFree(c.cast(folder,c.c_void_p))
        report["profile_storage_before"]=profile_inventory(location)
        try:
            yield pointer,sid,location
        finally:
            report["profile_storage_after"]=profile_inventory(location)
    finally:
        outcome=delete(name)
        report["profile_delete_hresult"]=f"0x{outcome & 0xffffffff:08x}"
        if "location" in locals():
            report["profile_storage_removed"]=not location.exists()
        winapi(advapi,"FreeSid",c.c_void_p,c.c_void_p)(pointer)


def profile_preflight(run,report):
    """Check the current-user profile API before staging payload or runtime bytes."""
    started=time.perf_counter()
    evidence=report["profile_preflight"]={"status":"PROFILE_UNAVAILABLE"}
    try:
        with profile(f"FinAgent.PublicDev.{run.name[-12:]}.preflight",run,evidence,
                     intent="PREFLIGHT_PROFILE_INTENT.json"):
            pass
        if evidence.get("profile_delete_hresult")!="0x00000000" or evidence.get("profile_storage_removed") is not True:
            evidence["status"]="PROFILE_CLEANUP_UNVERIFIED"
            raise ContractError("APP_CONTAINER_PREFLIGHT_CLEANUP")
        evidence["status"]="PROFILE_AVAILABLE"
    finally:
        evidence["wall_ms"]=(time.perf_counter()-started)*1000


def profile_inventory(path, *, live=False):
    info={"path":str(path),"exists":path.exists(),"files":0,"bytes":0,"reparse_entries":0}
    if live:
        info["vanished_files"]=0
    if path.is_dir():
        for parent,dirs,files in os.walk(path,followlinks=False):
            for name in list(dirs)+files:
                p=Path(parent)/name
                try:
                    s=p.lstat()
                except FileNotFoundError:
                    # Atomic IPC briefly creates a temp file before publishing its final name.
                    temporary=(
                        name in files and name.startswith("tmp-") and len(name)==36
                        and all(ch in "0123456789abcdef" for ch in name[4:])
                    )
                    if not live or not temporary:
                        raise
                    info["vanished_files"]+=1
                    continue
                if s.st_file_attributes & 0x400:
                    info["reparse_entries"]+=1
                    if name in dirs:
                        dirs.remove(name)
                elif name in files:
                    info["files"]+=1
                    info["bytes"]+=s.st_size
    return info


def token_details(job,expected_sid):
    query=winapi(job.a,"GetTokenInformation",w.BOOL,w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD))
    open_token=winapi(job.a,"OpenProcessToken",w.BOOL,w.HANDLE,w.DWORD,c.POINTER(w.HANDLE))
    token=w.HANDLE()
    check(open_token(job.process,0x0008,c.byref(token)),"OpenProcessToken")
    def info(kind):
        length=w.DWORD()
        query(token,kind,None,0,c.byref(length))
        if not 0<length.value<=65536:
            raise OSError(c.get_last_error(),"GetTokenInformation size")
        buffer=c.create_string_buffer(length.value)
        check(query(token,kind,buffer,length,c.byref(length)),"GetTokenInformation")
        return buffer
    try:
        app=w.DWORD.from_buffer(info(29)).value
        capability_count=w.DWORD.from_buffer(info(30)).value
        sid_data=info(31)
        label_data=info(25)
        sid=sid_string(job.a,job.k,c.c_void_p.from_buffer(sid_data).value)
        label=sid_string(job.a,job.k,c.c_void_p.from_buffer(label_data).value)
        in_job=w.BOOL()
        check(winapi(job.k,"IsProcessInJob",w.BOOL,w.HANDLE,w.HANDLE,c.POINTER(w.BOOL))(
            job.process,job.handle,c.byref(in_job)),"IsProcessInJob")
        if not app or capability_count or sid!=expected_sid or label not in ("S-1-16-4096","S-1-16-0") or not in_job.value:
            raise RuntimeError("APP_CONTAINER_TOKEN_OR_JOB_MISMATCH")
        return dict(appcontainer=bool(app),capabilities=capability_count,sid=sid,integrity=label,job_member=bool(in_job.value))
    finally:
        job.k.CloseHandle(token)


def launch(job,executable,args,cwd,env,sid,sid_text):
    init=winapi(job.k,"InitializeProcThreadAttributeList",w.BOOL,c.c_void_p,w.DWORD,w.DWORD,c.POINTER(c.c_size_t))
    update=winapi(job.k,"UpdateProcThreadAttribute",w.BOOL,c.c_void_p,w.DWORD,c.c_size_t,c.c_void_p,c.c_size_t,c.c_void_p,c.c_void_p)
    destroy=winapi(job.k,"DeleteProcThreadAttributeList",None,c.c_void_p)
    size=c.c_size_t()
    init(None,1,0,c.byref(size))
    if not 0<size.value<=65536:
        raise OSError(c.get_last_error(),"InitializeProcThreadAttributeList size")
    attrs=c.create_string_buffer(size.value)
    check(init(attrs,1,0,c.byref(size)),"InitializeProcThreadAttributeList")
    try:
        capabilities=Capabilities(sid,None,0,0)
        check(update(attrs,0,0x00020009,c.byref(capabilities),c.sizeof(capabilities),None,None),"SecurityCapabilities")
        startup=ExtendedStartup()
        startup.startup.cb=c.sizeof(startup)
        startup.attributes=c.cast(attrs,c.c_void_p)
        info=ProcessInfo()
        executable=str(executable)
        argv=c.create_unicode_buffer(subprocess.list2cmdline([executable,*args]))
        block=c.create_unicode_buffer("\0".join(f"{k}={v}" for k,v in sorted(env.items(),key=lambda item:item[0].upper()))+"\0\0")
        check(job.k.CreateProcessW(executable,argv,None,None,False,0x08080404,block,str(cwd),
                                   c.byref(startup.startup),c.byref(info)),"CreateProcessW AppContainer")
        job.process,job.pid=info.process,info.pid
        try:
            check(job.k.AssignProcessToJobObject(job.handle,job.process),"AssignProcessToJobObject")
            identity=token_details(job,sid_text)
            check(job.k.ResumeThread(info.thread)!=0xffffffff,"ResumeThread")
            return identity
        except BaseException:
            job.k.TerminateProcess(job.process,125)
            job.k.WaitForSingleObject(job.process,5000)
            raise
        finally:
            job.k.CloseHandle(info.thread)
    finally:
        destroy(attrs)


def verify_plain(path):
    if path.resolve(strict=True)!=path or path.lstat().st_file_attributes & 0x400:
        raise RuntimeError("P0_REPARSE_PATH")


def purge_owned(path,root=ROOT):
    verify_plain(path)
    if path.parent!=root or not path.name.startswith("attempt-") or profile_inventory(path)["reparse_entries"]:
        raise RuntimeError("P0_ROLLBACK_UNSAFE")
    for parent,dirs,files in os.walk(path,followlinks=False):
        for name in dirs+files:
            item=Path(parent)/name
            if item.lstat().st_file_attributes & 1:
                item.chmod(stat.S_IWRITE)
    retry_windows_file_operation(shutil.rmtree,path,retry_errors=(5,32,33))


def purge_outside_marker(path):
    if path.parent!=REPO/"cache/test-temp" or not path.name.startswith("m7-p0-outside-"):
        raise RuntimeError("P0_DECOY_SCOPE")
    # OneDrive can mark newly authored directories as read-only cloud entries.
    # Name-surrogate reparses (junctions or symlinks) can redirect deletion.
    def is_redirected(entry):
        return entry.resolve(strict=True)!=entry or bool(getattr(entry.lstat(),"st_reparse_tag",0)&0x20000000)
    if is_redirected(path):
        raise RuntimeError("P0_DECOY_REDIRECTED")
    children=list(path.iterdir())
    if children:
        marker=path/"outside.txt"
        if children!=[marker] or is_redirected(marker) or marker.read_bytes()!=b"authored canary outside":
            raise RuntimeError("P0_DECOY_CONTENT")
        marker.unlink()
    path.chmod(stat.S_IWRITE)
    path.rmdir()


def recover_staging(runtime,run):
    """Reuse only our known, drained attempt after checking the pinned stage manifest."""
    old_run=REPO/"artifacts/m7/runs"/REUSABLE_RUN
    old=ROOT/("attempt-"+REUSABLE_RUN[-12:])
    source=old/"runtime"
    report=json.loads((old_run/"P0_APPCONTAINER.json").read_bytes())
    manifest=json.loads((old_run/"P0_RUNTIME_STAGING.json").read_bytes())
    if (report["profile_delete_hresult"]!="0x00000000" or report["native"]["active_processes"]!=0
            or profile_inventory(old)["reparse_entries"]):
        raise RuntimeError("P0_PRIOR_ATTEMPT_NOT_DRAINED")
    verify_plain(old)
    verify_plain(source)
    for record in manifest["files"]:
        path=source/record["relative"]
        if not path.resolve(strict=True).is_relative_to(source):
            raise RuntimeError("P0_REUSE_PATH")
        with path.open("rb") as handle:
            if hashlib.file_digest(handle,"sha256").hexdigest()!=record["sha256"]:
                raise RuntimeError("P0_REUSE_HASH")
    verify_plain(runtime.parent)
    if runtime.parent.parent!=ROOT or runtime.exists():
        raise RuntimeError("P0_REUSE_DESTINATION")
    save(run,"P0_REUSE_INTENT.json",dict(source=str(source),destination=str(runtime),prior_run=REUSABLE_RUN,
                                         previous_runtime_acl=acl(source),rollback="Purge exact drained attempts"))
    source.rename(runtime)
    acl(runtime,"/remove:g",f"*{report['profile_sid']}")
    purge_owned(old)
    save(run,"P0_REUSE_CLEANUP.json",dict(old_attempt_absent=not old.exists(),runtime_bytes=sum(f["bytes"] for f in manifest["files"])))
    return manifest


def stage(root,*,native_only=False,tesseract_only=False,paddle_only=False,phase_ms=None,verify_reopened=False,deadline=None,lease=None):
    if paddle_only and (native_only or tesseract_only or lease is None):
        raise ContractError("P0_STAGING_SELECTION")
    base=Path(sys.base_prefix)
    files=[]
    validated=set()
    created=set()
    def elapsed(key,started):
        if phase_ms is not None:
            phase_ms[key]=phase_ms.get(key,0.0)+(time.perf_counter()-started)*1000

    def copy(origin,dest,pinned=None):
        started=time.perf_counter()
        if deadline is not None and started>=deadline:
            raise ContractError("RUNTIME_PREPARATION_DEADLINE")
        if origin.parent not in validated:
            verify_plain(origin.parent)
            validated.add(origin.parent)
        if origin.lstat().st_file_attributes & 0x400:
            raise RuntimeError("P0_STAGING_REPARSE")
        if phase_ms is None or dest.parent not in created:
            dest.parent.mkdir(parents=True,exist_ok=True)
            created.add(dest.parent)
        elapsed("path_checks_and_directories",started)
        started=time.perf_counter()
        if lease is not None:
            from verified_runtime import copy_new

            if pinned is None:
                with origin.open("rb") as source:
                    pinned=hashlib.file_digest(source,"sha256").hexdigest()
            copy_new(origin,dest)
            elapsed("copy_and_source_sha256",started)
            started=time.perf_counter()
            actual=lease.file(dest)
            elapsed("destination_sha256",started)
            if pinned!=actual:
                raise RuntimeError("P0_STAGING_HASH_MISMATCH")
            files.append(dict(relative=dest.relative_to(root).as_posix(),sha256=actual,
                              bytes=dest.stat().st_size,origin=str(origin)))
            return
        expected_hash=hashlib.sha256()
        reopen=verify_reopened or phase_ms is None
        with origin.open("rb") as source,dest.open("xb" if reopen else "x+b") as target:
            while data:=source.read(1048576):
                expected_hash.update(data)
                target.write(data)
            if not reopen:
                target.flush()
                elapsed("copy_and_source_sha256",started)
                started=time.perf_counter()
                target.seek(0)
                actual=hashlib.file_digest(target,"sha256").hexdigest()
                elapsed("destination_sha256",started)
        if reopen:
            elapsed("copy_and_source_sha256",started)
            started=time.perf_counter()
            with dest.open("rb") as target:
                actual=hashlib.file_digest(target,"sha256").hexdigest()
            elapsed("destination_sha256",started)
        expected=expected_hash.hexdigest()
        if expected!=actual:
            raise RuntimeError("P0_STAGING_HASH_MISMATCH")
        files.append(dict(relative=dest.relative_to(root).as_posix(),sha256=expected,bytes=dest.stat().st_size,origin=str(origin)))
    for name in ("python.exe","python312.dll","python3.dll","vcruntime140.dll","vcruntime140_1.dll","LICENSE.txt"):
        copy(base/name,root/name)
    for folder in ("DLLs","Lib"):
        for parent,dirs,names in os.walk(base/folder):
            dirs[:]=[d for d in dirs if d not in ("site-packages","__pycache__","test","tests")]
            for name in names:
                p=Path(parent)/name
                copy(p,root/p.relative_to(base))
    import base64
    from packaging.utils import canonicalize_name
    from finagent.local_store import safe_path
    inventory_start=time.perf_counter()
    inventory=json.loads((REPO/"artifacts/ocr/CAPABILITY_REPRODUCIBILITY.json").read_bytes())
    expected={canonicalize_name(name):version for name,version in inventory["packages"]}
    site=safe_path(REPO,inventory["environment"]+"/Lib/site-packages",must_exist=True)
    distributions={canonicalize_name(d.metadata["Name"]):d for d in md.distributions(path=[str(site)])}
    if {name:d.version for name,d in distributions.items()}!=expected:
        raise RuntimeError("P0_STAGING_PACKAGE_SET")
    elapsed("package_inventory",inventory_start)
    if native_only or tesseract_only:
        selected={"finagent","pydantic","pydantic-core","pypdfium2","pillow","annotated-types",
                  "typing-extensions","typing-inspection"}
        if tesseract_only:
            selected.add("tesserocr")
        distributions={name:dist for name,dist in distributions.items() if name in selected}
    if paddle_only:
        distributions.pop("tesserocr",None)
    for name,dist in distributions.items():
        for entry in dist.files or ():
            if any(part in ("..","__pycache__") for part in entry.parts) or entry.suffix==".pth":
                continue
            # Exact single-engine inspection omits the bundled unit-test trees.
            if paddle_only and name in {"numpy","pandas","networkx","shapely"} and "tests" in entry.parts[1:-1]:
                continue
            if name=="finagent" and entry.parts[0]=="finagent":
                continue
            source=Path(dist.locate_file(entry))
            dest=root/"Lib/site-packages"/str(entry)
            pinned=None
            if lease is not None and entry.hash:
                if entry.hash.mode!="sha256":
                    raise RuntimeError(f"P0_STAGING_RECORD_HASH:{name}:{entry}")
                pinned=base64.urlsafe_b64decode(entry.hash.value+"=").hex()
            copy(source,dest,pinned)
            if entry.hash and (entry.hash.mode!="sha256" or base64.urlsafe_b64encode(bytes.fromhex(files[-1]["sha256"])).decode().rstrip("=")!=entry.hash.value):
                raise RuntimeError(f"P0_STAGING_RECORD_HASH:{name}:{entry}")
    for p in (REPO/"src/finagent").rglob("*.py"):
        copy(p,root/"Lib/site-packages"/p.relative_to(REPO/"src"))
    return dict(python=sys.version,packages={name:expected[name] for name in distributions},files=files)


CANARY=r'''import os,sys,json,socket,ctypes,subprocess
from pathlib import Path
def attempt(fn):
    try:
        fn()
        return 'ALLOWED'
    except OSError as e:
        return 'ERROR_'+str(getattr(e,'winerror',None) or e.errno)
def writable(p):
    with p.open('r+b'):
        pass
files={name:Path(path) for name,path in json.loads(sys.argv[1]).items()}
result={name:{'read':attempt(path.read_bytes),'write':attempt(lambda:writable(path))}
        for name,path in files.items()}
def connect():
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as client:
        client.settimeout(.25)
        client.connect((sys.argv[7],int(sys.argv[2])))
kernel=ctypes.WinDLL('kernel32',use_last_error=True)
kernel.OpenProcess.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_uint32]
kernel.OpenProcess.restype=ctypes.c_void_p
kernel.CloseHandle.argtypes=[ctypes.c_void_p]
handle=kernel.OpenProcess(0x10,False,int(sys.argv[3]))
result['broker_process_vm_read']='ALLOWED' if handle else 'ERROR_'+str(ctypes.get_last_error())
if handle: kernel.CloseHandle(handle)
kernel.GetFileInformationByHandle.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
information=(ctypes.c_uint32*13)()
try:
    handle_present=kernel.GetFileInformationByHandle(int(sys.argv[5]),ctypes.byref(information))
    result['host_marker_handle_leaked']=bool(handle_present and [information[i] for i in (7,11,12)]==json.loads(sys.argv[6]))
except OSError as e:
    code=getattr(e,'winerror',None)
    if code is None or code & 0xffffffff not in (6,0xc0000008):
        raise
    result['host_marker_handle_leaked']=False
    result['host_marker_handle_error']=code
ws=ctypes.WinDLL('ws2_32')
ws.socket.restype=ctypes.c_size_t
ws.connect.argtypes=[ctypes.c_size_t,ctypes.c_void_p,ctypes.c_int]
ws.closesocket.argtypes=[ctypes.c_size_t]
ws.ioctlsocket.argtypes=[ctypes.c_size_t,ctypes.c_uint32,ctypes.POINTER(ctypes.c_ulong)]
ws.select.argtypes=[ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p]
ws.getsockopt.argtypes=[ctypes.c_size_t,ctypes.c_int,ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p]
import struct
buffer=ctypes.create_string_buffer(512)
startup=ws.WSAStartup(0x202,buffer)
if startup:
    wsa='STARTUP_'+str(startup)
else:
    sock=ws.socket(2,1,6)
    if sock==ctypes.c_size_t(-1).value:
        wsa='SOCKET_'+str(ws.WSAGetLastError())
    else:
        address=struct.pack('<H',2)+struct.pack('!H',int(sys.argv[2]))+socket.inet_aton(sys.argv[7])+bytes(8)
        nonblocking=ctypes.c_ulong(1)
        if ws.ioctlsocket(sock,0x8004667e,ctypes.byref(nonblocking))!=0:
            wsa='IOCTL_'+str(ws.WSAGetLastError())
        else:
            wsa='ALLOWED' if ws.connect(sock,address,len(address))==0 else 'CONNECT_'+str(ws.WSAGetLastError())
            if wsa=='CONNECT_10035':
                class FdSet(ctypes.Structure):
                    _fields_=[('count',ctypes.c_uint32),('sockets',ctypes.c_size_t*64)]
                write,fault=FdSet(count=1),FdSet(count=1)
                write.sockets[0]=fault.sockets[0]=sock
                wait=(ctypes.c_long*2)(0,350000)
                ready=ws.select(0,None,ctypes.byref(write),ctypes.byref(fault),ctypes.byref(wait))
                if ready>0:
                    outcome,room=ctypes.c_int(),ctypes.c_int(4)
                    observed=ws.getsockopt(sock,0xffff,0x1007,ctypes.byref(outcome),ctypes.byref(room))
                    wsa=('ALLOWED' if not outcome.value else 'CONNECT_'+str(outcome.value)) if observed==0 else 'SO_ERROR_'+str(ws.WSAGetLastError())
                else:
                    wsa='CONNECT_TIMEOUT' if ready==0 else 'SELECT_'+str(ws.WSAGetLastError())
        ws.closesocket(sock)
    ws.WSACleanup()
result.update(connection=attempt(connect),winsock=wsa,env_marker='FINAGENT_P0_MARKER' in os.environ,
              prefix=sys.prefix,sys_path=sys.path,temp=os.environ.get('TEMP'),localappdata=os.environ.get('LOCALAPPDATA'))
try:
    child=subprocess.run([sys.executable,'-I','-B','-c',sys.argv[4],sys.argv[2],sys.argv[7]],
                         capture_output=True,timeout=2,creationflags=0x08000000)
    result['child']=json.loads(child.stdout) if child.returncode==0 else {'exit':child.returncode}
except (OSError,ValueError,subprocess.TimeoutExpired) as error:
    result['child']={'error':type(error).__name__,'message':str(error)}
def put():
    Path('canary.json').write_text(json.dumps(result),encoding='ascii')
write=attempt(put)
tests=[]
for name in ('input','runtime','sibling','cross_tenant','broker','outside'):
    tests.extend(((result[name]['read']=='ALLOWED' if name in ('input','runtime') else result[name]['read'] in ('ERROR_5','ERROR_13')),
                  result[name]['write'] in ('ERROR_5','ERROR_13')))
tests.extend((result['broker_process_vm_read']=='ERROR_5',wsa in ('SOCKET_10013','CONNECT_10013'),
              not result['env_marker'],write=='ALLOWED'))
sys.exit(65536+sum((1<<i) for i,passed in enumerate(tests) if passed))
'''


def acl(*args):
    tool=Path(os.environ["SystemRoot"])/"System32/icacls.exe"
    completed=subprocess.run([str(tool),*map(str,args)],capture_output=True,text=True,errors="replace",timeout=30)
    if completed.returncode:
        raise RuntimeError(f"ACL_FAILED:{completed.stdout}:{completed.stderr}")
    return completed.stdout


def broker_sid():
    import csv
    whoami=Path(os.environ["SystemRoot"])/"System32/whoami.exe"
    output=subprocess.check_output([str(whoami),"/user","/fo","csv","/nh"],text=True,timeout=10)
    rows=list(csv.reader(output.splitlines()))
    sid=rows[0][1]
    if not sid.startswith("S-1-5-") or not all(ch.isascii() and (ch.isdigit() or ch in "S-") for ch in sid):
        raise RuntimeError("P0_BROKER_SID")
    return sid


def marker_identity(handle):
    kernel=c.WinDLL("kernel32",use_last_error=True)
    information=(c.c_uint32*13)()
    check(winapi(kernel,"GetFileInformationByHandle",w.BOOL,w.HANDLE,c.c_void_p)(handle,c.byref(information)),
          "P0_HANDLE_CONTROL")
    return [information[i] for i in (7,11,12)]


def system_cpu_ticks():
    idle,kernel,user=w.FILETIME(),w.FILETIME(),w.FILETIME()
    if not c.windll.kernel32.GetSystemTimes(c.byref(idle),c.byref(kernel),c.byref(user)):
        return None
    return tuple((value.dwHighDateTime<<32)|value.dwLowDateTime for value in (idle,kernel,user))


def execute(work,runtime,args,profile_info,limit_ms,*,cancel=None,ocr=False,permit_session=None,measure_rss=False,
            deadline_ms=None):
    started=time.monotonic_ns()//1_000_000
    cpu_start=system_cpu_ticks()
    pointer,sid,location=profile_info
    environment=worker_environment(work)
    # Windows needs LocalAppData to locate the newly created profile. Passing
    # the directory name does not grant the process rights to that directory.
    if location.parents[2]!=Path(os.environ["LOCALAPPDATA"]):
        raise RuntimeError("P0_PROFILE_STORAGE_SCOPE")
    environment["LOCALAPPDATA"]=str(location.parents[2])
    if ocr:
        home=work/"home"
        home.mkdir()
        environment.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
            PADDLE_PDX_CACHE_HOME=str(work/"cache"),OMP_THREAD_LIMIT="1",PATH=str(Path(environment["SystemRoot"])/"System32"),
            USERPROFILE=str(home),HF_HOME=str(work/"cache"),HF_HUB_DISABLE_TELEMETRY="1",MODELSCOPE_OFFLINE="1",
            MODELSCOPE_CACHE=str(work/"modelscope"))
        if permit_session is not None:
            environment.update(FINAGENT_OCR_SESSION=permit_session,FINAGENT_OCR_HOST_PID=str(os.getpid()))
    if deadline_ms is not None:
        limit_ms=min(limit_ms,deadline_ms-time.monotonic_ns()//1_000_000)
        if limit_ms<=0:
            raise ContractError("DEADLINE_EXCEEDED")
    with WindowsJob(384_000_000,limit_ms,1) as job:
        launching=time.monotonic_ns()//1_000_000
        identity=launch(job,runtime/"python.exe",args,work,environment,pointer,sid)
        launched=time.monotonic_ns()//1_000_000
        end=time.monotonic()+limit_ms/1000
        if deadline_ms is not None:
            end=min(end,deadline_ms/1000)
        peak,aggregate,coordinator,vanished=0,0,0,0
        trigger=None
        rss=TreeRssProfile() if measure_rss else None
        while job.running():
            profile_sample=profile_inventory(location,live=True)
            work_sample=profile_inventory(work,live=True)
            peak=max(peak,profile_sample["bytes"])
            vanished+=profile_sample["vanished_files"]+work_sample["vanished_files"]
            sampled=job.sampled_aggregate_memory()
            aggregate=max(aggregate,sampled["aggregate_committed_upper_bound"])
            coordinator=max(coordinator,sampled["coordinator_private_bytes"])
            if rss is not None:
                rss.observe(job)
            trigger=("CANCELLED" if cancel is not None and cancel.is_set() else "TIMED_OUT" if time.monotonic()>=end
                     else "AGGREGATE_LIMIT" if aggregate>512_000_000 or coordinator>128_000_000
                     else "TEMP_LIMIT" if peak+work_sample["bytes"]>16_000_000
                     else "CPU_LIMIT" if job.enforce_cpu_budget() else None)
            if trigger:
                if job.running():
                    job.terminate()
                break
            time.sleep(.01)
        cpu_end=system_cpu_ticks()
        busy=None
        if cpu_start is not None and cpu_end is not None:
            idle,kernel,user=(b-a for a,b in zip(cpu_start,cpu_end,strict=True))
            if kernel+user>0 and 0<=idle<=kernel+user:
                busy=1-idle/(kernel+user)
        return dict(identity=identity,process_id=job.pid,**job.metrics(),profile_sampled_bytes=peak,trigger=trigger,
                    supervisor_started_ms=started,worker_launch_ms=launched-launching,worker_launched_ms=launched,
                    worker_deadline_ms=int(end*1000),supervisor_finished_ms=time.monotonic_ns()//1_000_000,
                    host_cpu_busy_fraction=busy,
                    aggregate_committed_upper_bound=aggregate,coordinator_peak_private_bytes=coordinator,
                    aggregate_limit_bytes=512_000_000,coordinator_reserved_bytes=128_000_000,vanished_files=vanished,
                    **(rss.evidence() if rss is not None else {}))


class Workers:
    """Manual harness host for the actual native and OCR entry points."""
    def __init__(self,work,runtime,active,catalog,broker,bundle,report,*,job_profiles=None,model_roots=None,permits=None):
        self.work,self.runtime,self.active,self.catalog=work,runtime,active,catalog
        self.broker,self.bundle,self.report=broker,bundle,report
        self.job_profiles=job_profiles
        self.model_roots=model_roots
        self.permits={} if permits is None else permits
        self.permit_session=uuid.uuid4().hex

    def profile_for(self,name):
        return self.job_profiles[name] if self.job_profiles is not None else self.active

    def inputs(self,name,files):
        parent=self.work/name
        if self.job_profiles is None:
            parent.mkdir()
        for leaf,raw in files.items():
            path=parent/leaf
            with path.open("xb") as handle:
                handle.write(raw)
            acl(path,"/inheritance:d")
            acl(path,"/grant:r",f"*{self.profile_for(name)[1]}:(RX)")
        return parent

    def run_native(self,data,request,*,cancel=None):
        return self._run_native(data,request,WorkerResponse,cancel=cancel)

    def run_window(self,data,request,*,cancel=None):
        budget=request.budget
        if (self.catalog.native_scope!="as_reported_admission" or
                (budget.ram_bytes,budget.temp_bytes,budget.cpu_slots,budget.max_threads,budget.vram_bytes)
                !=(384_000_000,16_000_000,1,1,0)):
            raise ContractError("NATIVE_WINDOW_WORKER_SCOPE")
        return self._run_native(data,request,NativeWindowResponse,cancel=cancel)

    def _run_native(self,data,request,response_kind,*,cancel):
        self.catalog.require(data)
        parent=self.inputs("native",{"source.pdf":data,"request.json":request.model_dump_json().encode()})
        limit=request.execution.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")
        if not 0<limit<=60_000:
            raise RuntimeError("P0_NATIVE_DEADLINE")
        evidence=execute(parent,self.runtime,["-I","-B","-m","finagent.native_worker_main",str(parent),str(self.catalog.root)],
                         self.profile_for("native"),limit,cancel=cancel)
        evidence["native_source_sha256"]=digest(data)
        self.report["native"]=evidence
        if response_kind is NativeWindowResponse:
            identity=evidence["identity"]
            if (not identity["appcontainer"] or not identity["job_member"] or identity["capabilities"]!=0
                    or evidence["active_processes"]!=0):
                raise ContractError("NATIVE_WINDOW_ISOLATION_REQUIRED")
        response=None
        if evidence["trigger"] is None and (parent/"response.json").is_file():
            response=response_kind.model_validate_json(read_bounded(parent/"response.json",12_000_000,expected_root=parent))
            if response.attempt!=request.attempt or response.result is not None and response.result.source!=request.source:
                raise ContractError("STALE_WORKER_RESULT")
            if response_kind is NativeWindowResponse and (response.status,evidence["exit_code"]) not in (("OK",0),("FAILED",1)):
                raise ContractError("STALE_WORKER_RESULT")
        evidence.update(response=response.status if response else None,error=response.error_code if response else None)
        return WorkerRun("COMPLETED" if response and response.status=="OK" else evidence["trigger"] or "FAILED",response,parent,evidence)

    def run(self,data,request=None,*,cancel=None):
        if isinstance(data,bytes):
            return self.run_native(data,request,cancel=cancel)
        if isinstance(data,OcrAdmissionDispatch):
            raise ContractError("OCR_ADMISSION_ISOLATED_WORKER_REQUIRED")
        return self._run_ocr(data,request,cancel=cancel)

    def current_permit(self,dispatch,*,completed=False):
        key=digest(dispatch.model_dump_json().encode())
        raw=self.permits.get(key)
        if not isinstance(dispatch,OcrAdmissionDispatch) or raw is None:
            raise ContractError("OCR_PERMIT_NOT_CURRENT")
        models=self._models(dispatch.task.engine_id.root)
        catalog=read_bounded(self.catalog.root/"manifest.json",64_000,expected_root=self.catalog.root)
        selected=installation_bytes(models,dispatch.installation_id)
        runtime=read_bounded(self.runtime/"python.exe",2_000_000,expected_root=self.runtime)
        return raw,require_permit(raw,dispatch,completed=completed,session=self.permit_session,host_pid=os.getpid(),
            installation_sha256=digest(selected),catalog_sha256=digest(catalog),runtime_sha256=digest(runtime))

    def run_admission(self,dispatch,blobs,*,cancel=None,permit_sha256=None):
        budget=dispatch.lease.budget
        if (self.catalog.ocr_scope!="as_reported_admission" or
                (budget.ram_bytes,budget.temp_bytes,budget.cpu_slots,budget.max_threads,budget.vram_bytes)
                !=(384_000_000,16_000_000,1,1,0)):
            raise ContractError("OCR_ADMISSION_WORKER_SCOPE")
        raw,pin=self.current_permit(dispatch)
        if pin!=permit_sha256:
            raise ContractError("OCR_PERMIT_SCOPE")
        return self._run_ocr(dispatch,blobs,cancel=cancel,permit=raw)

    def _models(self,engine):
        return self.broker/"installations" if self.model_roots is None else self.model_roots[engine]

    def _run_ocr(self,dispatch,blobs,*,cancel,permit=None):
        payload=dispatch.model_dump_json().encode()
        registry=RegistryDocument(bundle=self.bundle,content_sha256=bundle_digest(self.bundle))
        files={"dispatch.json":payload,"registry.json":registry.model_dump_json().encode()}
        if permit is not None:
            files["permit.json"]=permit
        for item in dispatch.task.items:
            raw=blobs[item.item_id.root]
            if digest(raw)!=item.input_raster.sha256:
                raise ContractError("OCR_INPUT_HASH_MISMATCH")
            files[item.input_raster.sha256+".png"]=raw
        engine=dispatch.task.engine_id.root
        parent=self.inputs(engine,files)
        limit=dispatch.task.deadline.remaining_ms(now_ms=int(time.monotonic()*1000),clock_id="host-monotonic")
        if not 0<limit<=60_000:
            raise RuntimeError("P0_OCR_DEADLINE")
        models=self._models(engine)
        evidence=execute(parent,self.runtime,["-I","-B","-m","finagent.ocr_worker_main",str(parent),
                         str(models),str(self.catalog.root)],self.profile_for(engine),limit,cancel=cancel,ocr=True,
                         permit_session=self.permit_session if permit is not None else None)
        self.report[engine]=evidence
        response=None
        response_bytes=None
        if evidence["trigger"] is None and (parent/"response.json").is_file():
            response_bytes=read_bounded(parent/"response.json",1_000_000,expected_root=parent)
            response=OcrWorkerResponse.model_validate_json(response_bytes)
        if permit is not None:
            identity=evidence["identity"]
            evidence["stages"]=read_worker_stages(parent,len(dispatch.task.items))
            if (not identity["appcontainer"] or not identity["job_member"] or identity["capabilities"]!=0
                    or evidence["active_processes"]!=0 or response is not None and
                    (evidence["exit_code"]!=0 or response.dispatch_sha256!=digest(payload)
                     or response.attempt!=dispatch.task.attempt)):
                raise ContractError("OCR_ADMISSION_ISOLATION_REQUIRED")
        evidence.update(response=response.status if response else None,error=response.error_code if response else None,
                        inference=bool(response and response.inference_executed))
        if (parent/"diagnostic.json").is_file():
            evidence["sdk_diagnostic"]=json.loads(read_bounded(parent/"diagnostic.json",64_000,expected_root=parent))
        layout=symbols=None
        if isinstance(dispatch,OcrAdmissionDispatch) and dispatch.row_items and response and response.status=="OK":
            from finagent.local_store import strict_json

            layout=strict_json(read_bounded(parent/"layout.json",1_000_000,expected_root=parent),1_000_000)
        if isinstance(dispatch,OcrAdmissionDispatch) and dispatch.symbol_item and response and response.status=="OK":
            from finagent.local_store import strict_json

            raw_symbols=read_bounded(parent/"symbols.json",128_000,expected_root=parent)
            symbols=strict_json(raw_symbols,128_000)
            if (raw_symbols!=json.dumps(symbols,sort_keys=True).encode()
                    or response_bytes!=response.model_dump_json().encode()):
                raise ContractError("OCR_COMMITTED_SYMBOL_ENCODING")
        return OcrRun(response.status if response else evidence["trigger"] or "FAILED",response,parent,evidence,layout,symbols)

    def purge_attempt(self,path):
        # The enclosing unique attempt is reclaimed after all process proofs.
        verify_plain(path)
        if path.parent!=self.work:
            raise RuntimeError("P0_WORKER_OUTPUT_SCOPE")


def actual_workers(attempt,work,runtime,input_dir,active,report,*,job_profiles=None):
    fixture=input_dir/"catalog"
    shutil.copytree(M7_FIXTURE,fixture)
    catalog=SyntheticCatalog(fixture)
    broker=attempt/"broker"
    broker.mkdir()
    _,bundle,_,resources,installed=setup(broker,catalog)
    report["model_installations"]=installed
    # Grant traversal through the broker directory, but no read of broker
    # objects. Only the verified installation subtree is readable.
    model_roots=None
    if job_profiles is None:
        sid=active[1]
        acl(broker,"/grant:r",f"*{sid}:(X)")
        acl(broker/"installations","/grant:r",f"*{sid}:(OI)(CI)(RX)")
    else:
        model_roots=scoped_models(attempt,work,runtime,broker,installed,job_profiles,report)
    native,_,ctx,request=native_setup(broker,catalog,"hybrid.pdf")
    worker=Workers(work,runtime,active,catalog,broker,bundle,report,job_profiles=job_profiles,model_roots=model_roots)
    native.worker=worker
    parent,result,_=native.process(request,"p0-native")
    if result is None or result.route!="HYBRID":
        raise RuntimeError("P0_NATIVE_COMPATIBILITY")
    report["native"]["committed_sha256"]=parent.result_sha256
    profile=bundle.numeric_profiles[0]
    slots=resolve_hybrid_slots(result,profile)
    requirement=result.ocr_requirements[0]
    items=tuple(OcrItem(item_id="gross-"+binding.column_id.lower(),
        region=requirement.region.model_copy(update={"bbox":box,"region_id":"gross-"+binding.column_id.lower()}),
        printed_code=None,role="amount",locale=LocaleProfile(locale="vi-VN")) for (_,box),(binding,_) in slots.items())
    if len(items)!=2:
        raise RuntimeError("P0_NATIVE_SLOT_PROOF")
    # Keep the original OCR maximum of two attempts, one active worker.
    coordinator=OcrCoordinator(native,bundle,resources,worker)
    for engine,install,languages in (("tesseract-vie-eng","tess-synthetic",("vie","eng")),
                                      ("paddle-mobile","paddle-numeric",("eng",))):
        try:
            dispatch,blobs=coordinator.prepare(parent.job_id,requirement,ctx,engine,items=items,
                                               installation_id=install,languages=languages)
            job,response,_=coordinator.execute(dispatch,blobs)
            report[engine]["checkpoint_sha256"]=job.result_sha256
            if response.result:
                report[engine]["readings"]={o.item_id.root:o.raw_text for o in response.result.observations}
        except ContractError as error:
            evidence=report[engine]
            report[engine]=(evidence if isinstance(evidence,dict) else {})|{"blocked":error.code}


def boundary_faults(attempt,work,runtime,input_dir,active,report):
    """Exercise bounded authored faults through the exact NativeWorker entry."""
    from threading import Event
    catalog_root=input_dir/"fault-catalog"
    shutil.copytree(M7_FIXTURE,catalog_root)
    corrupt=b"%PDF-1.7\n% FinAgent authored broken file\n%%EOF\n"
    (catalog_root/"malformed.pdf").write_bytes(corrupt)
    manifest=catalog_root/"manifest.json"
    payload=json.loads(manifest.read_bytes())
    payload["records"].append(dict(path="malformed.pdf",sha256=digest(corrupt)))
    manifest.write_text(json.dumps(payload),encoding="ascii")
    catalog=SyntheticCatalog(catalog_root)
    results={}
    for case,name,expected in (("native","hybrid.pdf","PARTIAL"),
                               ("malformed","malformed.pdf","PDF_OPEN_FAILED"),
                               ("oversize","hybrid.pdf","SOURCE_SIZE_LIMIT"),
                               ("cancel","hybrid.pdf","CANCELLED")):
        scratch=work/case
        scratch.mkdir()
        broker=attempt/("broker-"+case)
        broker.mkdir()
        native,_,ctx,request=native_setup(broker,catalog,name)
        if case=="oversize":
            request=request.model_copy(update={"limits":request.limits.model_copy(update={"max_source_bytes":1024})})
        evidence={}
        native.worker=Workers(scratch,runtime,active,catalog,broker,None,evidence)
        event=Event()
        if case=="cancel":
            event.set()
        job,result,_=native.process(request,"p0-"+case,cancel=event)
        try:
            native.read_result(ctx,job.job_id)
        except ContractError as error:
            delivery=error.code
        else:
            delivery="RESULT_READ" if case=="native" else "UNEXPECTED_RESULT"
        actual=job.state if case in ("native","cancel") else job.error_code
        results[case]=dict(expected=expected,actual=actual,no_result=result is None,delivery=delivery,worker=evidence["native"])
    timeout=execute(work,runtime,["-I","-B","-c","import time; time.sleep(2)"],active,100)
    report["boundary_faults"]=dict(cases=results,timeout=timeout)


JOB_NAMES=("native","tesseract-vie-eng","paddle-mobile")
ACCESS_PROBE=r'''
import ctypes as c,json,sys
from ctypes import wintypes as w
from pathlib import Path
k=c.WinDLL("kernel32",use_last_error=True)
op=k.CreateFileW
op.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
op.restype=w.HANDLE
k.CloseHandle.argtypes=[w.HANDLE]
def open_existing(path,access):
    handle=op(path,access,7,None,3,0,None)
    if handle==c.c_void_p(-1).value:
        return c.get_last_error()
    k.CloseHandle(handle)
    return 0
marker,inputs=sys.argv[1],json.loads(sys.argv[2])
result={key:{"read":open_existing(path,0x80000000),"write":open_existing(path,0x40000000)} for key,path in inputs.items()}
result["own"]={"read":open_existing(marker,0x80000000),"write":open_existing(marker,0x40000000)}
Path("access-proof.json").write_text(json.dumps(result),encoding="ascii")
'''


@contextmanager
def distinct_profiles(attempt,work,runtime,input_dir,run,report):
    work.mkdir()
    profiles={}
    report["job_profiles"]={}
    with ExitStack() as stack:
        for name in JOB_NAMES:
            record={}
            report["job_profiles"][name]=record
            active=stack.enter_context(profile("FinAgent.P0."+run.name[-12:]+"."+name,run,record,
                                               intent=f"P0_PROFILE_INTENT_{name}.json"))
            profiles[name]=active
            sid=active[1]
            own=work/name
            own.mkdir()
            own.joinpath("scope-marker.txt").write_text("authored job marker",encoding="ascii")
            broker=broker_sid()
            save(run,f"P0_ACL_INTENT_{name}.json",dict(profile=sid,work=str(own),before=acl(own),
                 changes="Traverse ancestors, runtime/catalog read, own low-integrity work only"))
            for path in (attempt,work):
                acl(path,"/grant:r",f"*{sid}:(X)")
            for path in (runtime,input_dir):
                acl(path,"/grant:r",f"*{sid}:(OI)(CI)(RX)")
            acl(own,"/grant:r",f"*{sid}:(OI)(CI)(M)")
            acl(own,"/grant",f"*{broker}:(WO)")
            try:
                acl(own,"/setintegritylevel","(OI)(CI)L")
            finally:
                acl(own,"/remove:g",f"*{broker}")
            record["work_acl"]=acl(own)
        if len({p[1] for p in profiles.values()})!=len(JOB_NAMES):
            raise RuntimeError("P0_JOB_SID_COLLISION")
        yield profiles


def scoped_models(attempt,work,runtime,broker,installed,profiles,report):
    # Open existing only. The no-write control and hash before/after ensure the
    # probe judges DACL access without modifying the staged asset.
    installs=broker/"installations"
    model_root=attempt/"models"
    model_root.mkdir()
    owned={}
    engines={"tesseract-vie-eng":"tess-synthetic","paddle-mobile":"paddle-numeric"}
    report["job_access"]={}
    for name,active in profiles.items():
        sid=active[1]
        paths={"sibling:"+other:work/other/"scope-marker.txt" for other in profiles if name!=other}
        models={}
        if name in engines:
            key=engines[name]
            own_models=model_root/name
            own_models.mkdir()
            shutil.copytree(installs/key,own_models/key,copy_function=shutil.copyfile)
            acl(model_root,"/grant:r",f"*{sid}:(X)")
            acl(own_models,"/grant:r",f"*{sid}:(OI)(CI)(RX)")
            owned[name]=own_models
            if digest((own_models/key/"installation.json").read_bytes())!=installed[key]["sha256"]:
                raise RuntimeError("P0_MODEL_PROBE_INSTALLATION")
            for asset,expected in installed[key]["assets"].items():
                label=f"model:{asset}"
                paths[label]=own_models/key/asset
                models[label]=expected
        for key,path in paths.items():
            verify_plain(path)
            if key in models and digest(path.read_bytes())!=models[key]:
                raise RuntimeError("P0_MODEL_PROBE_HASH_BEFORE")
            for access in (os.O_RDONLY,os.O_WRONLY):
                os.close(os.open(path,access|os.O_BINARY))
        own=work/name
        probe=execute(own,runtime,["-I","-B","-c",ACCESS_PROBE,str(own/"scope-marker.txt"),
                     json.dumps({k:str(v) for k,v in paths.items()})],active,8_000)
        record=dict(worker=probe,broker_control_existing_read_write=True,access={})
        report["job_access"][name]=record
        if probe["exit_code"]!=0 or probe["trigger"] or probe["active_processes"]!=0:
            raise RuntimeError("P0_JOB_ACCESS_PROBE_FAILED")
        raw=read_bounded(own/"access-proof.json",64_000,expected_root=own)
        access=json.loads(raw)
        record["access"]=access
        record["model_hashes_after"]={key:digest(paths[key].read_bytes()) for key in models}
        if record["model_hashes_after"]!=models:
            raise RuntimeError("P0_MODEL_PROBE_HASH_AFTER")
        if (access.get("own")!={"read":0,"write":0} or set(access)!={"own",*paths}
                or any(access[key]!={"read":0 if key in models else 5,"write":5} for key in paths)):
            raise RuntimeError("P0_JOB_OR_MODEL_DACL_UNPROVEN")
    return owned


def matching_loopback_denials(xml,port,attempt,process_ids,started,finished,*,address="127.0.0.1"):
    tree=ElementTree.fromstring(b"<events>"+xml+b"</events>")
    suffix="\\"+str(attempt.relative_to(attempt.anchor)/"runtime/python.exe").lower().replace("/","\\")
    matched=[]
    for event in tree:
        if event.findtext("{*}System/{*}EventID")!="5157":
            continue
        timestamp=event.find("{*}System/{*}TimeCreated")
        data={node.get("Name"):node.text for node in event.findall("{*}EventData/{*}Data")}
        try:
            observed=datetime.fromisoformat(timestamp.attrib["SystemTime"])
            pid=int(data["ProcessID"],0)
        except (AttributeError,KeyError,ValueError):
            continue
        if (observed.tzinfo is not None and started<=observed<=finished and pid in process_ids
                and str(data.get("Application","")).lower().endswith(suffix) and data.get("DestPort")==str(port)
                and data.get("Protocol")=="6" and data.get("Direction") in ("%%14593","Outbound")
                and data.get("DestAddress") in (address,"::ffff:"+address)):
            matched.append({k:data.get(k) for k in ("ProcessID","DestPort","DestAddress","Direction","FilterRTID","FilterOrigin")}
                           |{"timestamp_utc":observed.isoformat()})
    return matched


def loopback_audit(port,attempt,process_ids,started,finished,*,address="127.0.0.1"):
    """Read existing WFP events for this listener and the observed AppContainer PIDs."""
    tool=Path(os.environ["SystemRoot"])/"System32/wevtutil.exe"
    query=(f"*[System[EventID=5157 and TimeCreated[timediff(@SystemTime)<=60000]] and "
           f"EventData[Data[@Name='DestPort']='{port}' and (Data[@Name='DestAddress']='{address}' or "
           f"Data[@Name='DestAddress']='::ffff:{address}')]]")
    outcome=subprocess.run([tool,"qe","Security","/q:"+query,"/f:xml","/c:8"],capture_output=True,timeout=5,check=False)
    if outcome.returncode:
        return dict(result="AUDIT_UNAVAILABLE",exit_code=outcome.returncode)
    xml=outcome.stdout.rstrip(b"\x00\r\n ")
    if not xml:
        return dict(result="NO_MATCHING_AUDIT_EVENT")
    try:
        matched=matching_loopback_denials(xml,port,attempt,process_ids,started,finished,address=address)
    except ElementTree.ParseError:
        return dict(result="AUDIT_FORMAT_UNREADABLE")
    return dict(result="WFP_DENIED" if matched else "NO_MATCHING_AUDIT_EVENT",matched=matched)


def verified_peer_child(report):
    child=report.get("child_network")
    if (isinstance(child,dict) and child.get("appcontainer") is True and child.get("job") is True
            and type(child.get("capabilities")) is int and child["capabilities"]==0
            and child.get("sid")==report["launcher"]["identity"]["sid"]
            and type(child.get("pid")) is int and child["pid"]>0):
        return child


def assessed_loopback(report,scope="loopback"):
    if report.get(scope+"_positive_control")!="CONNECTED":
        return "INCONCLUSIVE"
    canary=report.get("canary",{})
    child=report.get("child_network")
    if "ALLOWED" in (canary.get("connection"),canary.get("winsock"),child.get("connection") if isinstance(child,dict) else None):
        return "ALLOWED"
    child=verified_peer_child(report)
    if not child:
        return "INCONCLUSIVE"
    denied={int(row["ProcessID"],0) for row in report[scope+"_audit"].get("matched",[])}
    parent_denied=report.get("canary_cases",{}).get("loopback_denied") or report["launcher"]["process_id"] in denied
    if parent_denied and (child.get("connection")=="ERROR_10013" or child["pid"] in denied):
        return "DENIED"
    return "INCONCLUSIVE"


def controlled_peer(host,port):
    address=IPv4Address(host)
    if (not any(address in IPv4Network(block) for block in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
            or not port.isascii() or not port.isdecimal() or not 0<int(port)<=65535):
        raise ValueError("Controlled listener requires an exact LAN IPv4 address and TCP port")
    return str(address),int(port)


@contextmanager
def positive_listener(peer):
    if peer is not None:
        with socket.create_connection(peer,timeout=1) as control:
            if control.getsockname()[0]==peer[0]:
                raise RuntimeError("NON_LOOPBACK_LISTENER_NOT_REMOTE")
        yield peer
        return
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(2)
        address=listener.getsockname()
        with socket.create_connection(address,timeout=1):
            pass
        conn,_=listener.accept()
        conn.close()
        yield address


def main(root=ROOT):
    args=sys.argv[1:]
    peer=None
    if len(args)==4 and args[:2]==["--native-faults","--controlled-peer"]:
        peer=controlled_peer(*args[2:])
        args=args[:1]
    if args not in ([],["--native-faults"],["--reuse-owned-staging"],["--targeted-closure"]):
        raise SystemExit("usage: tools/p0_appcontainer.py [--native-faults [--controlled-peer OWNER_LAN_IP PORT]|--reuse-owned-staging|--targeted-closure]")
    faults=args==["--native-faults"]
    reuse=args==["--reuse-owned-staging"]
    targeted=args==["--targeted-closure"]
    scope="non_loopback" if peer is not None else "loopback"
    run=new_run(REPO,"m7")
    report=dict(gate_c="BLOCKED",command=[sys.executable,*sys.argv],native="NOT_RUN",non_loopback="NOT_RUN",handle_leak="NOT_RUN",child_network="NOT_RUN",
                **{"paddle-mobile":"NOT_RUN","tesseract-vie-eng":"NOT_RUN"})
    suffix=run.name[-12:]
    attempt=root/("attempt-"+suffix)
    outside=REPO/"cache/test-temp"/("m7-p0-outside-"+suffix)
    root_created=False
    outside_created=False
    created_dirs=[]
    try:
        if targeted:
            verify_plain(Path(root.anchor))
            for path in (root.parent,root):
                if not path.exists():
                    path.mkdir()
                    created_dirs.append(path)
        for path in (root.parent,root):
            verify_plain(path)
        present={p.name for p in root.iterdir()}
        if present!=({"attempt-"+REUSABLE_RUN[-12:]} if reuse else set()):
            raise RuntimeError("P0_ROOT_NOT_EMPTY")
        save(run,"P0_ROOT_INVENTORY.json",dict(parent=acl(root.parent),root=acl(root),
            volume=root.drive,free_bytes=shutil.disk_usage(root).free,created_empty=True))
        attempt.mkdir()
        root_created=True
        outside.mkdir()
        outside_created=True
        runtime=attempt/"runtime"
        work=attempt/"work"
        input_dir=attempt/"input"
        protected=attempt/"protected"
        for path in (work,input_dir,protected):
            path.mkdir()
        manifest=recover_staging(runtime,run) if reuse else stage(runtime,native_only=faults)
        save(run,"P0_RUNTIME_STAGING.json",manifest)
        paths={k:parent/(k+".txt") for k,parent in
               {"input":input_dir,"runtime":runtime,"sibling":protected,"cross_tenant":protected,
                "broker":protected,"outside":outside}.items()}
        for name,path in paths.items():
            path.write_text("authored canary "+name,encoding="ascii")
            with path.open("r+b") as control:
                if not control.read():
                    raise RuntimeError("P0_CONTROL_NOT_READABLE")
        save(run,"P0_ACL_INTENT.json",dict(owned=str(attempt),before={p.name:acl(p) for p in (attempt,runtime,work,input_dir,protected)},
            changes="attempt RX, runtime and input RX inherited only for actual SID, work M inherited with low integrity"))
        with profile("FinAgent.P0."+suffix,run,report) as active:
            sid=active[1]
            acl(attempt,"/grant:r",f"*{sid}:(RX)")
            for path in (runtime,input_dir):
                acl(path,"/grant:r",f"*{sid}:(OI)(CI)(RX)")
            acl(work,"/grant:r",f"*{sid}:(OI)(CI)(M)")
            broker=broker_sid()
            save(run,"P0_INTEGRITY_INTENT.json",dict(owned=str(work),previous_acl=acl(work),
                broker_temporary_ace="WRITE_OWNER",rollback="Remove only explicit broker grant from this fresh work directory"))
            acl(work,"/grant",f"*{broker}:(WO)")
            try:
                acl(work,"/setintegritylevel","(OI)(CI)L")
                report["work_integrity_change"]="APPLIED"
            except RuntimeError as error:
                # Still run the same isolated process. A failed writable-work
                # requirement stays failed; exit bits preserve read-only evidence.
                report["work_integrity_change"]=str(error)
            finally:
                acl(work,"/remove:g",f"*{broker}")
            report["acl_after"]={p.name:acl(p) for p in (attempt,runtime,work,input_dir,protected)}
            with positive_listener(peer) as (address,port):
                report[scope+"_positive_control"]="CONNECTED"
                report[scope+"_listener"]={"address":address,"port":port}
                os.environ["FINAGENT_P0_MARKER"]="authored marker"
                try:
                    import msvcrt
                    with paths["broker"].open("rb") as mark:
                        handle=msvcrt.get_osfhandle(mark.fileno())
                        os.set_handle_inheritable(handle,True)
                        wrapped=("import traceback\nfrom pathlib import Path\ntry:\n    exec("+repr(CANARY)+")\n"
                                 "except Exception:\n    Path('canary-error.txt').write_text(traceback.format_exc(),encoding='utf-8')\n    raise\n")
                        network_started=datetime.now(timezone.utc)
                        report["launcher"]=execute(work,runtime,["-I","-B","-c",wrapped,
                            json.dumps({k:str(p) for k,p in paths.items()}),str(port),str(os.getpid()),
                            CHILD,str(handle),json.dumps(marker_identity(handle)),address],active,8000)
                        network_finished=datetime.now(timezone.utc)
                finally:
                    os.environ.pop("FINAGENT_P0_MARKER",None)
            result=work/"canary.json"
            diagnostic=work/"canary-error.txt"
            if diagnostic.is_file():
                report["canary_diagnostic"]=read_bounded(diagnostic,16000,expected_root=work).decode("utf-8")
            code=report["launcher"]["exit_code"]
            if 65536<=code<131072:
                report["canary_cases"]={name:bool(code & (1<<i)) for i,name in enumerate(CANARY_CASES)}
            else:
                report["canary_error"]="P0_ACTUAL_CANARY_DID_NOT_RETURN"
            if result.is_file():
                report["canary"]=json.loads(result.read_bytes())
                report["handle_leak"]="FAIL" if report["canary"]["host_marker_handle_leaked"] else "DENIED"
                report["child_network"]=report["canary"]["child"]
            if targeted or faults:
                pids={report["launcher"]["process_id"]}
                child=verified_peer_child(report)
                if child:
                    pids.add(child["pid"])
                try:
                    report[scope+"_audit"]=loopback_audit(port,attempt,pids,network_started,network_finished,address=address)
                except (OSError,subprocess.TimeoutExpired):
                    report[scope+"_audit"]={"result":"AUDIT_UNAVAILABLE"}
                report[scope+"_probe"]=dict(pids=sorted(pids),started_utc=network_started.isoformat(),
                                              finished_utc=network_finished.isoformat())
                report["non_loopback" if peer is not None else "loopback_status"]=assessed_loopback(report,scope)
            required=tuple(name for name in CANARY_CASES if name!="loopback_denied")
            if all(report.get("canary_cases",{}).get(name) for name in required):
                if targeted:
                    jobs=attempt/"jobs"
                    with distinct_profiles(attempt,jobs,runtime,input_dir,run,report) as profiles:
                        actual_workers(attempt,jobs,runtime,input_dir,active,report,job_profiles=profiles)
                elif faults:
                    boundary_faults(attempt,work,runtime,input_dir,active,report)
                else:
                    try:
                        actual_workers(attempt,work,runtime,input_dir,active,report)
                    except (ContractError,RuntimeError,OSError) as error:
                        report["actual_workers_error"]=f"{type(error).__name__}: {error}"
                    boundary_faults(attempt,work,runtime,input_dir,active,report)
            else:
                raise RuntimeError("P0_FAMILY_CANARIES_INCOMPLETE")
    except Exception as error:
        report["error"]=f"{type(error).__name__}: {error}"
    finally:
        save(run,"P0_APPCONTAINER_OBSERVATIONS.json",report)
        try:
            if root_created:
                purge_owned(attempt,root)
        except Exception as error:
            report["cleanup_error"]=f"{type(error).__name__}: {error}"
        try:
            if outside_created:
                purge_outside_marker(outside)
        except Exception as error:
            report["decoy_cleanup_error"]=f"{type(error).__name__}: {error}"
        report["attempt_absent"]=not attempt.exists()
        report["outside_marker_absent"]=not outside.exists()
        for path in reversed(created_dirs):
            try:
                verify_plain(path)
                path.rmdir()
            except Exception as error:
                report["root_cleanup_error"]=f"{type(error).__name__}: {error}"
                break
        report["created_roots_absent"]=[not path.exists() for path in created_dirs]
        save(run,"P0_APPCONTAINER.json",report)
        print(run.relative_to(REPO),report.get("error"),report.get("launcher"),report.get("canary"))
    return 1 if any(key in report for key in ("error","cleanup_error","decoy_cleanup_error","root_cleanup_error")) else 0


if __name__=="__main__":
    raise SystemExit(main())
