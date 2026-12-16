"""Inert HTML parser and isolated worker's bounded local IPC entry point."""
import ctypes as c
from ctypes import wintypes as w
from html.parser import HTMLParser
import json
from pathlib import Path
import stat
import sys
import time

from finagent.contracts.base import ContractError
from finagent.html_observation import (HtmlObservation, HtmlObservationRequest, HtmlRegion,
    MAX_HTML_BYTES, MAX_HTML_CELLS, MAX_HTML_REGIONS, MAX_HTML_RESPONSE_BYTES, MAX_HTML_TABLES)
from finagent.local_store import atomic_write, digest, read_bounded, safe_path


class FinancialHTML(HTMLParser):
    headings = {"h2", "h3", "h4", "h5"}
    inert = {"script", "style", "template", "noscript", "iframe", "object", "svg"}

    def __init__(self, *, structured=False):
        super().__init__()
        self.structured = structured
        self.section = None
        self.capture = None
        self.buffer = []
        self.rows = []
        self.heading_stack = {}
        self.parents = {}
        self.row_regions = []
        self.table_count = 0
        self.table = None
        self.table_row = 0
        self.spans = False
        self.ignored = None
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            if tag == self.ignored:
                self.ignored_depth += 1
            return
        if tag in self.inert:
            self.ignored = tag
            self.ignored_depth = 1
            return
        if self.structured and tag == "table":
            if self.table is not None or self.table_count >= MAX_HTML_TABLES:
                raise ValueError("HTML_TABLE_STRUCTURE_LIMIT")
            self.table_count += 1
            self.table = self.table_count
            self.table_row = 0
        if tag == "tr" and self.table is not None:
            self.table_row += 1
            self.spans = False
        if tag in self.headings and (anchor := dict(attrs).get("id")):
            self.section = anchor
            self.capture = tag
            self.buffer = []
        elif self.section and (tag == "tr" or self.capture is None and tag in {"p", "li"}):
            self.capture = tag
            self.buffer = []
        elif self.capture == "tr" and tag in {"td", "th"}:
            self.buffer.append("\t")
            self.spans |= any(key in {"rowspan", "colspan"} and value != "1" for key, value in attrs)

    def handle_data(self, data):
        if self.capture and not self.ignored:
            self.buffer.append(data.replace("\t", " "))

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored_depth -= 1
                if not self.ignored_depth:
                    self.ignored = None
            return
        if tag == "table":
            self.table = None
        if tag != self.capture:
            return
        cells = tuple(" ".join(cell.split()) for cell in "".join(self.buffer).split("\t"))
        if tag in self.headings:
            if self.structured and self.section in self.parents:
                raise ValueError("HTML_DUPLICATE_ANCHOR")
            self.title = cells[0]
            level=int(tag[1])
            self.heading_stack={k:v for k,v in self.heading_stack.items() if k<level}
            self.parents[self.section]=tuple(self.heading_stack.values())
            self.heading_stack[level]=self.title
        elif any(cells):
            if len(self.rows) >= MAX_HTML_REGIONS or len(cells) > MAX_HTML_CELLS + 1 or any(len(cell) > 16_384 for cell in cells):
                raise ValueError("HTML_REGION_LIMIT")
            self.rows.append((self.section, self.title, tag, cells[1:] if tag == "tr" else cells))
            self.row_regions.append((self.table, self.table_row if self.table else None, self.spans))
        self.capture = None


def structured_regions(parser):
    for (anchor, title, tag, cells), (table, row, spans) in zip(parser.rows,parser.row_regions,strict=True):
        if tag == "tr" and table is None:
            continue
        yield HtmlRegion(anchor=anchor,hierarchy=(*parser.parents[anchor],title),tag=tag,cells=cells,
                         table=table if tag=="tr" else None,row=row if tag=="tr" else None,
                         spans=spans if tag=="tr" else False)


def observe_html_bytes(raw, request):
    if len(raw)>MAX_HTML_BYTES or len(raw)!=request.source.byte_length or digest(raw)!=request.source.sha256:
        raise ContractError("HTML_OBSERVATION_SOURCE_PIN")
    parser=FinancialHTML(structured=True)
    parser.feed(raw.decode("utf-8"))
    parser.close()
    return HtmlObservation(request=request,regions=tuple(structured_regions(parser)))


def require_isolated_worker():
    kernel=c.WinDLL("kernel32",use_last_error=True)
    advapi=c.WinDLL("advapi32",use_last_error=True)
    kernel.GetCurrentProcess.restype=w.HANDLE
    kernel.IsProcessInJob.argtypes=(w.HANDLE,w.HANDLE,c.POINTER(w.BOOL))
    kernel.CloseHandle.argtypes=(w.HANDLE,)
    advapi.OpenProcessToken.argtypes=(w.HANDLE,w.DWORD,c.POINTER(w.HANDLE))
    advapi.GetTokenInformation.argtypes=(w.HANDLE,c.c_int,c.c_void_p,w.DWORD,c.POINTER(w.DWORD))
    process=kernel.GetCurrentProcess()
    in_job=w.BOOL()
    token=w.HANDLE()
    if not kernel.IsProcessInJob(process,None,c.byref(in_job)) or not in_job.value:
        raise ContractError("HTML_WORKER_JOB_REQUIRED")
    if not advapi.OpenProcessToken(process,8,c.byref(token)):
        raise ContractError("HTML_WORKER_TOKEN_REQUIRED")
    try:
        app=w.DWORD()
        count=w.DWORD()
        if not advapi.GetTokenInformation(token,29,c.byref(app),c.sizeof(app),c.byref(count)) or app.value!=1:
            raise ContractError("HTML_WORKER_APPCONTAINER_REQUIRED")
    finally:
        kernel.CloseHandle(token)


def main(progress):
    if len(sys.argv)!=1:
        raise ContractError("HTML_WORKER_ARGUMENTS")
    progress("isolation")
    require_isolated_worker()
    progress("working_directory")
    work=Path.cwd()
    # The broker seals the attempt root and grants traverse only. Inspect the fixed,
    # readable input directory directly, without opening its parent as an object.
    input_path=work.parent/"input"
    progress("input_directory_attributes")
    info=input_path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ContractError("HTML_WORKER_INPUT_DIRECTORY")
    progress("input_directory_resolve")
    inputs=input_path.resolve(strict=True)
    if inputs!=input_path:
        raise ContractError("HTML_WORKER_INPUT_PATH_REDIRECTED")
    progress("request_path")
    request_path=safe_path(inputs,"request.json",must_exist=True)
    progress("request_read")
    payload=read_bounded(request_path,16_384,expected_root=inputs)
    progress("request_decode")
    request=HtmlObservationRequest.model_validate_json(payload)
    now=time.monotonic_ns()//1_000_000
    if not request.deadline.remaining_ms(now_ms=now,clock_id="host-monotonic"):
        raise ContractError("HTML_WORKER_DEADLINE")
    progress("source_path")
    source_path=safe_path(inputs,"source.html",must_exist=True)
    progress("source_read")
    raw=read_bounded(source_path,MAX_HTML_BYTES,expected_root=inputs)
    progress("parse_and_encode")
    response=observe_html_bytes(raw,request).model_dump_json().encode("utf-8")
    if len(response)>MAX_HTML_RESPONSE_BYTES:
        raise ContractError("HTML_WORKER_OUTPUT_LIMIT")
    if not request.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000,clock_id="host-monotonic"):
        raise ContractError("HTML_WORKER_DEADLINE")
    progress("output_path")
    output=safe_path(work,"response.json")
    if output.exists():
        raise ContractError("HTML_WORKER_OUTPUT_EXISTS")
    progress("output_commit")
    if not atomic_write(output,response):
        raise ContractError("HTML_WORKER_OUTPUT_EXISTS")


if __name__=="__main__":
    stages=["arguments"]
    try:
        main(stages.append)
    except (ContractError,ValueError,OSError) as error:
        code=error.code if isinstance(error,ContractError) else "HTML_WORKER_INPUT_REJECTED"
        print(json.dumps(dict(code=code,stage=stages[-1],error_type=type(error).__name__,
                              winerror=getattr(error,"winerror",None),errno=getattr(error,"errno",None))),file=sys.stderr)
        raise SystemExit(2)
