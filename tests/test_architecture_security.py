"""Actual import graph and Python-level offline startup; NOT an OS sandbox test."""
import ast
import hashlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]

def module_name(path):
    relative=path.relative_to(ROOT/"src").with_suffix("")
    parts=list(relative.parts)
    if parts[-1]=="__init__":parts.pop()
    return ".".join(parts)

@pytest.mark.architecture
def test_source_import_graph_has_no_cycles_or_forbidden_dependencies():
    modules={module_name(p):p for p in (ROOT/"src/finagent").rglob("*.py")}
    allowed={"__future__","copy","datetime","decimal","fractions","hashlib","json","math","re","typing","pydantic"}
    # M1 introduces explicit I/O adapters; the M0 pure boundary remains intact.
    adapter_allowlists={
        "finagent.local_store":{"ctypes","os","pathlib","stat","threading","uuid","msvcrt"},
        "finagent.native_pdf":{"ctypes","contextlib","pathlib","time","pypdfium2","io"},
        "finagent.windows_worker":{"ctypes","dataclasses","os","pathlib","shutil","subprocess","sys","threading","time","uuid"},
        "finagent.native_worker_main":{"pathlib","sys","time"},
        "finagent.native_service":{"pathlib","threading","time"},
    }
    graph={m:set() for m in modules}
    forbidden_calls={"eval","exec","compile","__import__","open"}
    for mod,path in modules.items():
        tree=ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                imports=[alias.name for alias in node.names]
            elif isinstance(node,ast.ImportFrom):
                if node.level:
                    package=mod if path.name=="__init__.py" else mod.rpartition(".")[0]
                    imports=[importlib.util.resolve_name("."*node.level+(node.module or ""),package)]
                else:imports=[node.module or ""]
            else:imports=[]
            for name in imports:
                if name.startswith("finagent"):
                    assert name in modules, (mod,name)
                    graph[mod].add(name)
                else:assert name.split(".")[0] in allowed|adapter_allowlists.get(mod,set()),(mod,name)
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name):
                assert node.func.id not in forbidden_calls,(mod,node.func.id)
    assert not any(dep in adapter_allowlists for mod,deps in graph.items()
                   if mod.startswith("finagent.contracts") or mod in ("finagent.registry","finagent.native_numbers") for dep in deps)
    visiting,done=set(),set()
    def visit(name):
        assert name not in visiting, "circular imports"
        if name in done:return
        visiting.add(name)
        for dep in graph[name]:visit(dep)
        visiting.remove(name);done.add(name)
    for name in graph:visit(name)
    assert graph["finagent.contracts.numeric"] <= {"finagent.contracts.base"}

@pytest.mark.security
def test_isolated_python_startup_no_network_or_model_download():
    script=r"""
import importlib, json, socket, sys
def denied(*args,**kwargs):
    raise AssertionError('Unexpected Python network activity')
socket.socket=denied
socket.create_connection=denied
socket.getaddrinfo=denied
for name in ('finagent.contracts.identity','finagent.contracts.execution','finagent.contracts.numeric',
             'finagent.contracts.geometry','finagent.contracts.context','finagent.contracts.ocr','finagent.registry',
             'finagent.contracts.native','finagent.local_store','finagent.native_numbers','finagent.native_pdf',
             'finagent.windows_worker','finagent.native_worker_main','finagent.native_service'):
    importlib.import_module(name)
bad={'torch','paddle','paddleocr','rapidocr','docling','openai','anthropic','requests','httpx','psycopg','redis'}
assert not bad.intersection(sys.modules)
assert not {'pypdfium2','PIL'}.intersection(sys.modules), 'PDF/image providers must load only during explicit processing'
print(json.dumps({'imported':True,'python_network_calls':0,'os_isolation_proved':False}))
"""
    result=subprocess.run([sys.executable,"-I","-c",script],capture_output=True,text=True,check=False)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)["python_network_calls"]==0

@pytest.mark.architecture
def test_venv_isolation_and_no_forbidden_runtime_packages():
    assert sys.prefix!=sys.base_prefix
    installed={d.metadata["Name"].lower().replace("_","-") for d in importlib.metadata.distributions()}
    assert not installed & {"torch","paddlepaddle","paddleocr","docling","openai","redis","psycopg","fastapi","hypothesis"}

def test_schema_manifest_has_real_hashes_draft_status_and_compatibility_snapshots():
    manifest=json.loads((ROOT/"schemas/manifest.json").read_text())
    assert manifest["approval_status"]=="IMPLEMENTED_UNREVIEWED"
    assert len(manifest["records"])==len({r["contract_id"] for r in manifest["records"]})
    for record in manifest["records"]:
        assert record["owner_approval_ref"] is None
        assert record["approval_status"]=="IMPLEMENTED_UNREVIEWED"
        path=ROOT/record["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest()==record["sha256"]
        assert (ROOT/record["test_evidence"]["test_source"]).is_file()
        assert record["compatibility_status"]=="INITIAL_DRAFT_NO_FROZEN_PREDECESSOR"
    assert all(r["status"]=="DRAFT" for r in manifest["deferred_contracts"])
    schema=json.loads((ROOT/"schemas/draft/IntegerValue.schema.json").read_text())
    assert schema["properties"]["value"]["type"]=="string"
    assert schema["additionalProperties"] is False
    source_schema=json.loads((ROOT/"schemas/draft/OcrObservation.schema.json").read_text())
    assert not {"grade","fact_id","admitted"} & set(source_schema["properties"])

def test_schema_check_is_read_only_and_matches_snapshots():
    p=ROOT/"schemas/manifest.json"
    before=p.read_bytes()
    result=subprocess.run([sys.executable,str(ROOT/"tools/schema_catalog.py"),"--check"],
                          capture_output=True,text=True,check=False)
    assert result.returncode==0,result.stderr+result.stdout
    assert p.read_bytes()==before
