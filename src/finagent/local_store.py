"""Bounded M1 local adapters. Controlled synthetic profile, one coordinator per root.

No cross-process job transaction guarantee; multi-writer/distributed use is rejected by scope.
Path checks are defense in depth, not filesystem confinement of a compromised native worker.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import threading
import uuid

from .contracts.base import ContractError
from .contracts.execution import AuthorizationDecision, CurrentAuthorizer, ExecutionContext, require_current_authorization
from .contracts.identity import DocumentId, RevisionId, SourceId, SourceRef
from .contracts.native import IngestResult, JobRecord


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strict_json(data: bytes, max_bytes: int):
    if len(data)>max_bytes:raise ContractError("IPC_SIZE_LIMIT")
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise ContractError("DUPLICATE_JSON_KEY")
            result[key]=value
        return result
    def invalid(value):raise ContractError("NONFINITE_JSON")
    try:return json.loads(data,object_pairs_hook=pairs,parse_constant=invalid)
    except (UnicodeError,ValueError) as error:raise ContractError("INVALID_JSON") from error


def safe_path(root: Path, relative: str, *, must_exist=False) -> Path:
    root=root.resolve(strict=True)
    if type(relative) is not str or not 1<=len(relative)<=4096:raise ContractError("INVALID_PATH_TYPE_OR_LENGTH")
    p=PureWindowsPath(relative)
    if (not relative or p.is_absolute() or p.drive or any(x in ("..", ".", "") for x in relative.replace("\\","/").split("/"))
            or any(ord(c)<32 or c in ':<>"|?*' for c in relative) or any(part.endswith((" ",".")) for part in p.parts)
            or any(part.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))} for part in p.parts)):
        raise ContractError("UNSAFE_PATH")
    candidate=root.joinpath(*p.parts)
    current=root
    for component in p.parts:
        current=current/component
        if current.exists() or current.is_symlink():
            info=current.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
                raise ContractError("REPARSE_PATH_DENIED")
    resolved=candidate.resolve(strict=must_exist)
    if not resolved.is_relative_to(root):raise ContractError("PATH_ESCAPE")
    return resolved


def read_bounded(path: Path, limit: int, *, expected_root: Path | None=None) -> bytes:
    # On Windows deny concurrent write/delete and reject an opened reparse point.
    if os.name=="nt":
        import msvcrt
        from ctypes import wintypes as w
        k=ctypes.WinDLL("kernel32",use_last_error=True)
        k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
        k.CreateFileW.restype=w.HANDLE
        handle=k.CreateFileW(str(path),0x80000000,1,None,3,0x00200000,None)
        if handle==ctypes.c_void_p(-1).value:raise ContractError("SOURCE_OPEN_DENIED")
        try:
            if expected_root is not None:
                k.GetFinalPathNameByHandleW.argtypes=[w.HANDLE,w.LPWSTR,w.DWORD,w.DWORD]
                k.GetFinalPathNameByHandleW.restype=w.DWORD
                buffer=ctypes.create_unicode_buffer(32768)
                length=k.GetFinalPathNameByHandleW(handle,buffer,len(buffer),0)
                if not 0<length<len(buffer):raise ContractError("SOURCE_FINAL_PATH_FAILED")
                final=buffer.value
                if final.startswith("\\\\?\\"):final=final[4:]
                if not Path(final).is_relative_to(expected_root.resolve(strict=True)):
                    raise ContractError("OPENED_PATH_ESCAPE")
            fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
        except BaseException:
            k.CloseHandle.argtypes=[w.HANDLE];k.CloseHandle(handle);raise
        stream=os.fdopen(fd,"rb")
    else:stream=path.open("rb")
    with stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:raise ContractError("SOURCE_NOT_REGULAR")
        if info.st_size>limit:raise ContractError("SOURCE_SIZE_LIMIT")
        data=stream.read(limit+1)
        if len(data)>limit:raise ContractError("SOURCE_SIZE_LIMIT")
        return data


def atomic_write(path: Path, data: bytes, *, replace=False) -> bool:
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name("tmp-"+uuid.uuid4().hex)
    try:
        with temp.open("xb") as out:out.write(data);out.flush();os.fsync(out.fileno())
        if replace:os.replace(temp,path)
        else:
            try:os.link(temp,path)
            except FileExistsError:return False
        return True
    finally:temp.unlink(missing_ok=True)


class ControlledAuthorizer:
    """Server-configured current grants for local synthetic harness; no authentication service."""
    def __init__(self):self.grants=set()
    def grant(self,ctx,resource,operation):self.grants.add((ctx.tenant_id.root,ctx.principal_id.root,resource,operation))
    def revoke(self,ctx,resource,operation):self.grants.discard((ctx.tenant_id.root,ctx.principal_id.root,resource,operation))
    def authorize(self,ctx,resource_id,operation):
        return AuthorizationDecision(tenant_id=ctx.tenant_id,principal_id=ctx.principal_id,resource_id=resource_id,
            operation=operation,allowed=(ctx.tenant_id.root,ctx.principal_id.root,resource_id,operation) in self.grants,
            decision_ref="local-current-grant")


class SyntheticCatalog:
    """Trusted harness supplies the catalog, never accepted from ingestion/request JSON."""
    def __init__(self, fixture_root: Path):
        self.root=fixture_root.resolve(strict=True)
        manifest=strict_json(read_bounded(self.root/"manifest.json",64_000),64_000)
        if manifest["gold"] is not False or manifest["split"]!="development/regression":raise ContractError("INVALID_SYNTHETIC_CATALOG")
        self.hashes=frozenset(r["sha256"] for r in manifest["records"])
    def require(self,data: bytes):
        if digest(data) not in self.hashes:raise ContractError("UNTRUSTED_PROCESSING_NOT_READY")


class BlobStore:
    def __init__(self,root: Path,authorizer: CurrentAuthorizer,catalog: SyntheticCatalog):
        root.mkdir(parents=True,exist_ok=True)
        self.root=root.resolve(strict=True);self.authorizer=authorizer;self.catalog=catalog
    def _path(self,source):return safe_path(self.root,f"blobs/{source.tenant_id.root}/{source.sha256}.pdf")
    def put(self,data: bytes,ctx: ExecutionContext) -> tuple[SourceRef,bool]:
        require_current_authorization(ctx,"ingest","create",self.authorizer);self.catalog.require(data)
        sha=digest(data);uid=uuid.uuid5(uuid.NAMESPACE_URL,ctx.tenant_id.root+":"+sha).hex
        source=SourceRef(tenant_id=ctx.tenant_id,document_id=DocumentId("doc-"+uid),source_id=SourceId("src-"+uid),
                         revision_id=RevisionId("rev-"+uid),sha256=sha,byte_length=len(data))
        path=self._path(source);created=atomic_write(path,data)
        if read_bounded(path,len(data))!=data:raise ContractError("BLOB_INTEGRITY_ERROR")
        return source,not created
    def read(self,source: SourceRef,ctx: ExecutionContext) -> bytes:
        if ctx.tenant_id!=source.tenant_id:raise ContractError("TENANT_MISMATCH")
        require_current_authorization(ctx,source.source_id.root,"read",self.authorizer)
        data=read_bounded(self._path(source),source.byte_length,expected_root=self.root)
        if len(data)!=source.byte_length or digest(data)!=source.sha256:raise ContractError("BLOB_INTEGRITY_ERROR")
        self.catalog.require(data)
        return data


class Ingestor:
    def __init__(self,source_root: Path,store: BlobStore,max_bytes=8_000_000):
        self.source_root=source_root.resolve(strict=True);self.store=store;self.max_bytes=max_bytes
    def ingest(self,relative: str,ctx: ExecutionContext,mime="application/pdf") -> IngestResult:
        try:
            require_current_authorization(ctx,"ingest","create",self.store.authorizer)
            path=safe_path(self.source_root,relative,must_exist=True)
            data=read_bounded(path,self.max_bytes,expected_root=self.source_root)
            self.store.catalog.require(data)
            if path.suffix.lower()!=".pdf" or mime!="application/pdf" or not data.startswith(b"%PDF-"):
                return IngestResult(state="REJECTED",source=None,reason="TYPE_MISMATCH")
            if b"%%EOF" not in data[-1024:]:
                qid="q-"+uuid.uuid4().hex
                atomic_write(safe_path(self.store.root,f"quarantine/{ctx.tenant_id.root}/{qid}.bin"),data)
                return IngestResult(state="QUARANTINED",source=None,reason="TRUNCATED_CONTAINER",quarantine_id=qid)
            source,duplicate=self.store.put(data,ctx)
            return IngestResult(state="DUPLICATE" if duplicate else "ACCEPTED",source=source,reason="EXACT_BYTES_STORED")
        except ContractError as error:return IngestResult(state="REJECTED",source=None,reason=str(error))
        except OSError:return IngestResult(state="REJECTED",source=None,reason="SOURCE_IO_ERROR")


class JobStore:
    """Atomic persisted records + expected revision fence; single coordinator (RLock), no distributed claims."""
    def __init__(self,root: Path,authorizer: CurrentAuthorizer):
        root.mkdir(parents=True,exist_ok=True);self.root=root.resolve();self.auth=authorizer;self.lock=threading.RLock()
    def _path(self,ctx,job_id):return safe_path(self.root,f"jobs/{ctx.tenant_id.root}/{job_id}.json")
    def _load(self,ctx,job_id):return JobRecord.model_validate_json(read_bounded(self._path(ctx,job_id),64_000))
    def create(self,ctx,source,idempotency_key,request_hash):
        if type(idempotency_key) is not str or not 1<=len(idempotency_key)<=128:raise ContractError("INVALID_IDEMPOTENCY_KEY")
        if ctx.tenant_id!=source.tenant_id:raise ContractError("TENANT_MISMATCH")
        require_current_authorization(ctx,source.source_id.root,"process",self.auth)
        jid="job-"+digest((source.tenant_id.root+":"+idempotency_key).encode())[:40]
        with self.lock:
            p=self._path(ctx,jid)
            if p.exists():
                old=self._load(ctx,jid)
                if old.request_hash!=request_hash or old.source!=source:raise ContractError("IDEMPOTENCY_CONFLICT")
                return old
            job=JobRecord(job_id=jid,source=source,request_hash=request_hash,revision=1,stage="INGESTED",state="QUEUED",attempt=None)
            if not atomic_write(p,job.model_dump_json().encode()):
                concurrent=self._load(ctx,jid)
                if concurrent.source!=source or concurrent.request_hash!=request_hash:raise ContractError("IDEMPOTENCY_CONFLICT")
                return concurrent
            return job
    def get(self,ctx,job_id):
        with self.lock:
            job=self._load(ctx,job_id)
            require_current_authorization(ctx,job.source.source_id.root,"read",self.auth);return job
    def transition(self,ctx,job_id,expected_revision,state,attempt=None,error_code=None,result_sha256=None):
        with self.lock:
            old=self._load(ctx,job_id)
            require_current_authorization(ctx,old.source.source_id.root,"process",self.auth)
            if old.revision!=expected_revision:raise ContractError("STALE_JOB_REVISION")
            allowed={"QUEUED":{"RUNNING","CANCELLED"},"RUNNING":{"COMPLETED","PARTIAL","FAILED","CANCELLED"},"FAILED":{"RUNNING"},"PARTIAL":{"RUNNING"}}
            if state not in allowed.get(old.state,set()):raise ContractError("INVALID_JOB_TRANSITION")
            if state=="RUNNING":
                if attempt is None or attempt.source_revision!=old.source.revision_id or attempt.epoch!=(old.attempt.epoch+1 if old.attempt else 1):raise ContractError("INVALID_NEW_ATTEMPT")
                if old.attempt is not None and attempt.attempt_id==old.attempt.attempt_id:raise ContractError("ATTEMPT_ID_REUSED")
            elif old.state=="RUNNING" and attempt!=old.attempt:raise ContractError("STALE_ATTEMPT")
            if state in ("COMPLETED","PARTIAL") and result_sha256 is None:raise ContractError("MISSING_RESULT_HASH")
            job=old.model_copy(update={"revision":old.revision+1,"state":state,"stage":"NATIVE",
                                      "attempt":attempt or old.attempt,"error_code":error_code,"result_sha256":result_sha256})
            atomic_write(self._path(ctx,job_id),job.model_dump_json().encode(),replace=True);return job
    def require_current(self,ctx,job_id,attempt):
        job=self.get(ctx,job_id)
        if job.state!="RUNNING" or job.attempt!=attempt:raise ContractError("STALE_ATTEMPT")
        return job
