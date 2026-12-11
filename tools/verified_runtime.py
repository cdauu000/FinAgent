"""Non-persistent Windows runtime lease owned by one trusted broker."""
from array import array
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path

from finagent.contracts.base import ContractError


kernel=c.WinDLL("kernel32",use_last_error=True)
kernel.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE]
kernel.CreateFileW.restype=w.HANDLE
kernel.CloseHandle.argtypes=[w.HANDLE]
kernel.GetFileInformationByHandleEx.argtypes=[w.HANDLE,c.c_int,w.LPVOID,w.DWORD]
kernel.GetFileInformationByHandleEx.restype=w.BOOL
kernel.GetFileInformationByHandle.argtypes=[w.HANDLE,w.LPVOID]
kernel.GetFileInformationByHandle.restype=w.BOOL
kernel.ReadFile.argtypes=[w.HANDLE,w.LPVOID,w.DWORD,c.POINTER(w.DWORD),w.LPVOID]
kernel.ReadFile.restype=w.BOOL
kernel.CopyFileW.argtypes=[w.LPCWSTR,w.LPCWSTR,w.BOOL]
kernel.CopyFileW.restype=w.BOOL
INVALID_HANDLE=c.c_void_p(-1).value


def copy_new(source,destination):
    if not kernel.CopyFileW(str(source),str(destination),True):
        raise c.WinError(c.get_last_error())


def open_shared_read(path,*,directory=False):
    # A file handle excludes writers and deletion, including other broker handles.
    flags=0x00200000|(0x02000000 if directory else 0)
    access=0x80 if directory else 0x80000000
    share=3 if directory else 1
    handle=kernel.CreateFileW(str(path),access,share,None,3,flags,None)
    if handle in (None,INVALID_HANDLE):
        raise c.WinError(c.get_last_error())
    return handle


def identity(stat,*,directory=False):
    if (stat.st_file_attributes&0x400 or not stat.st_ino or
            not directory and stat.st_nlink!=1):
        raise ContractError("RUNTIME_LEASE_OBJECT")
    return stat.st_dev,stat.st_ino


class RuntimeLease:
    """Hold the exact verified bytes until the enclosing worker profiles drain."""

    def __init__(self,root):
        self.root=root
        self.handles=array("Q")
        self.files={}
        self.pin=None
        self.buffer=c.create_string_buffer(1_048_576)
        self.view=memoryview(self.buffer).cast("B")

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.pin=None
        while self.handles:
            kernel.CloseHandle(self.handles.pop())

    def file(self,path):
        if self.pin is not None or path in self.files or len(self.files)>=32768 or not path.is_relative_to(self.root):
            raise ContractError("RUNTIME_LEASE_SCOPE")
        actual=identity(path.lstat())
        handle=open_shared_read(path)
        self.handles.append(handle)
        info=c.create_string_buffer(4096)
        if not kernel.GetFileInformationByHandleEx(handle,7,info,len(info)):
            raise c.WinError(c.get_last_error())
        next_offset,name_bytes=(int.from_bytes(info.raw[i:i+4],"little") for i in (0,4))
        if next_offset or info.raw[24:24+name_bytes]!="::$DATA".encode("utf-16-le"):
            raise ContractError("RUNTIME_LEASE_STREAMS")
        marker=(w.DWORD*13)()
        if not kernel.GetFileInformationByHandle(handle,marker):
            raise c.WinError(c.get_last_error())
        file_id=c.create_string_buffer(24)
        if not kernel.GetFileInformationByHandleEx(handle,18,file_id,len(file_id)):
            raise c.WinError(c.get_last_error())
        handle_identity=(int.from_bytes(file_id.raw[:8],"little"),int.from_bytes(file_id.raw[8:],"little"))
        if marker[0]&0x400 or marker[10]!=1 or handle_identity!=actual:
            raise ContractError("RUNTIME_LEASE_OBJECT")
        # Retain a kernel HANDLE rather than a CRT file descriptor for each entry.
        hashed=hashlib.sha256()
        count=w.DWORD()
        while True:
            if not kernel.ReadFile(handle,self.buffer,len(self.buffer),c.byref(count),None):
                raise c.WinError(c.get_last_error())
            if not count.value:
                break
            hashed.update(self.view[:count.value])
        sha=hashed.hexdigest()
        self.files[path]=(actual,sha)
        return sha

    def entries(self,root):
        if root.resolve(strict=True)!=root or not root.is_relative_to(self.root):
            raise ContractError("RUNTIME_LEASE_SCOPE")
        for parent,dirs,files in os.walk(root,followlinks=False,onerror=self.fail_walk):
            folder=Path(parent)
            for name in dirs:
                identity((folder/name).lstat(),directory=True)
            yield folder,(True,identity(folder.lstat(),directory=True))
            for name in files:
                path=folder/name
                yield path,(False,identity(path.lstat()))

    @staticmethod
    def fail_walk(error):
        raise error

    def seal(self,roots):
        self.roots=tuple(roots)
        self.inventory={}
        file_count=0
        for root in roots:
            for path,(directory,observed) in self.entries(root):
                key=str(path)
                if key in self.inventory:
                    raise ContractError("RUNTIME_LEASE_INVENTORY")
                if directory:
                    self.handles.append(open_shared_read(path,directory=True))
                    if identity(path.lstat(),directory=True)!=observed:
                        raise ContractError("RUNTIME_LEASE_OBJECT")
                else:
                    if path not in self.files or self.files[path][0]!=observed:
                        raise ContractError("RUNTIME_LEASE_OBJECT")
                    file_count+=1
                self.inventory[key]=(directory,observed)
        if file_count!=len(self.files):
            raise ContractError("RUNTIME_LEASE_INVENTORY")
        outer=open_shared_read(self.root,directory=True)
        self.handles.append(outer)
        self.root_identity=identity(self.root.lstat(),directory=True)
        entries=sorted((p.relative_to(self.root).as_posix(),sha) for p,(_,sha) in self.files.items())
        self.pin=hashlib.sha256(json.dumps(entries,separators=(",",":")).encode()).hexdigest()
        return self.pin

    def require(self,pin):
        if self.pin is None or self.pin!=pin:
            raise ContractError("RUNTIME_LEASE_PIN")
        checked=0
        for root in self.roots:
            for path,entry in self.entries(root):
                if self.inventory.get(str(path))!=entry:
                    raise ContractError("RUNTIME_LEASE_INVENTORY")
                checked+=1
        if identity(self.root.lstat(),directory=True)!=self.root_identity or checked!=len(self.inventory):
            raise ContractError("RUNTIME_LEASE_INVENTORY")
