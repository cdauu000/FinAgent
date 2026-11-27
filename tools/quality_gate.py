"""Run offline M0 regression + M1 controlled synthetic gate. No installs/network."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from datetime import datetime,timezone


def main() -> int:
    root=Path(__file__).resolve().parents[1]
    if sys.prefix==sys.base_prefix or not Path(sys.prefix).resolve().is_relative_to(root):
        print("Run with a repo-local virtual environment interpreter")
        return 2
    if sys.version_info[:2]!=(3,12):
        print("This gate is qualified only for the selected CPython 3.12 foundation profile")
        return 2
    artifact=root/"artifacts/native"
    artifact.mkdir(parents=True,exist_ok=True)
    temp=(root/"cache/test-temp"/uuid.uuid4().hex).resolve()
    # pytest may recursively clean its basetemp: allocate a fresh, verified workspace path.
    if (not temp.is_relative_to(root) or
            not temp.is_relative_to((root/"cache/test-temp").resolve()) or temp.exists()):
        print("Unsafe test temp root")
        return 2
    temp.parent.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1",
               PYTHONHASHSEED="0",PYTHONUTF8="1",PYTHONNOUSERSITE="1",
               UV_PYTHON_DOWNLOADS="never",UV_OFFLINE="true",COVERAGE_FILE="artifacts/native/.coverage")
    env.pop("PYTHONPATH",None)
    uv=shutil.which("uv")
    if uv is None:
        print("Existing pinned uv tool is required; no automatic tool install")
        return 2
    commands=[
        [uv,"--no-config","--cache-dir","cache/uv","lock","--check","--offline","--python",sys.executable],
        [uv,"--no-config","--cache-dir","cache/uv","pip","check","--python",sys.executable,"--offline"],
        [sys.executable,"tools/check_fixtures.py"],
        [sys.executable,"tools/check_native_fixtures.py"],
        [sys.executable,"tools/schema_catalog.py","--check"],
        [sys.executable,"-m","pytest","-p","pytest_cov","-q","--tb=short",
         "--basetemp",str(temp),"--cov=finagent","--cov-report=term-missing",
         "--cov-report=json:artifacts/native/coverage.json",
         "--junitxml=artifacts/native/pytest.xml","tests"],
    ]
    records=[]
    status=0
    for command in commands:
        print("> "+" ".join(command),flush=True)
        completed=subprocess.run(command,cwd=root,env=env,text=True,encoding="utf-8",
                                 errors="replace",capture_output=True,check=False)
        print(completed.stdout,end="")
        print(completed.stderr,end="",file=sys.stderr)
        records.append({"command":command,"exit_code":completed.returncode,
                        "stdout":completed.stdout,"stderr":completed.stderr})
        if completed.returncode:
            status=completed.returncode
            break
    report={"executed_at_utc":datetime.now(timezone.utc).isoformat(),"profile":"Windows CPython 3.12; M0 regression and M1 controlled synthetic",
            "commands":records,"exit_code":status,"scope_excludes":["OCR","financial admission","Agent","OS isolation","provider APIs","benchmark"],
            "not_os_network_isolation":True}
    (artifact/"QUALITY_GATE.json").write_text(json.dumps(report,indent=2,ensure_ascii=True)+"\n",encoding="utf-8")
    with (artifact/"QUALITY_GATE_HISTORY.jsonl").open("a",encoding="utf-8") as history:
        history.write(json.dumps(report,ensure_ascii=True)+"\n")
    return status


if __name__=="__main__":
    raise SystemExit(main())
