"""Run the offline M0 through M7 controlled synthetic regression."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
from datetime import datetime,timezone
from evidence_runs import m7_baseline,check_baseline,new_run,save


def main() -> int:
    # Keep subprocess logs intact even on Windows terminals with limited encodings.
    sys.stdout.reconfigure(errors="backslashreplace")
    sys.stderr.reconfigure(errors="backslashreplace")
    if sys.argv[1:] not in ([],["--m7-targeted"]):
        raise SystemExit("usage: quality_gate.py [--m7-targeted]")
    targeted=bool(sys.argv[1:])
    root=Path(__file__).resolve().parents[1]
    if sys.prefix==sys.base_prefix or not Path(sys.prefix).resolve().is_relative_to(root):
        print("Run with a repo-local virtual environment interpreter")
        return 2
    if sys.version_info[:2]!=(3,12):
        print("This gate is qualified only for the selected CPython 3.12 foundation profile")
        return 2
    run_artifact=new_run(root,"m7")
    records_to_check=m7_baseline(root)
    mismatch=check_baseline(root,records_to_check)
    if mismatch:
        save(run_artifact,"INTEGRITY_FAILURE.json",dict(stage="before",mismatches=mismatch))
        print("Historical evidence mismatch",run_artifact)
        return 2
    relative=run_artifact.relative_to(root).as_posix()
    temp=(root/"cache/test-temp"/("m7-"+uuid.uuid4().hex[:16])).resolve()
    # pytest may recursively clean its basetemp: allocate a fresh, verified workspace path.
    if (not temp.is_relative_to(root) or
            not temp.is_relative_to((root/"cache/test-temp").resolve()) or temp.exists()):
        print("Unsafe test temp root")
        return 2
    temp.parent.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONDONTWRITEBYTECODE="1",
               PYTHONHASHSEED="0",PYTHONUTF8="1",PYTHONNOUSERSITE="1",
               UV_PYTHON_DOWNLOADS="never",UV_OFFLINE="true",COVERAGE_FILE=relative+"/.coverage")
    env.pop("PYTHONPATH",None)
    uv=shutil.which("uv")
    if uv is None:
        print("Existing pinned uv tool is required; no automatic tool install")
        return 2
    pytest=[sys.executable,"-m","pytest","-q","--tb=short","--basetemp",str(temp),
            "-o","cache_dir="+relative+"/pytest-cache"]
    commands=[
        [uv,"--no-config","--cache-dir","cache/uv","lock","--check","--offline","--python",sys.executable],
        [uv,"--no-config","--cache-dir","cache/uv","pip","check","--python",sys.executable,"--offline"],
        [sys.executable,"tools/check_fixtures.py"],
        [sys.executable,"tools/check_native_fixtures.py"],
        [sys.executable,"tools/check_ocr_fixtures.py"],
        [sys.executable,"tools/schema_catalog.py","--check"],
        pytest+["-p","pytest_cov","--cov=finagent","--cov-report=term-missing",
         "--cov-report=json:"+relative+"/coverage.json",
         "--junitxml="+relative+"/pytest.xml","tests"],
    ]
    if targeted:
        commands=commands[:-1]+[pytest+[
            "--junitxml="+relative+"/pytest.xml","tests/test_m7_application.py","tests/test_m6_adaptive.py",
            "tests/test_financial_inputs.py","tests/test_local_agent.py","tests/test_architecture_security.py"]]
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
    mismatch=check_baseline(root,records_to_check)
    if mismatch:
        save(run_artifact,"INTEGRITY_FAILURE.json",dict(stage="after",mismatches=mismatch,commands=records))
        return 2
    report={"executed_at_utc":datetime.now(timezone.utc).isoformat(),"profile":"Windows CPython 3.12; M0-M7 controlled synthetic regression",
            "run_artifacts":relative,
            "targeted":targeted,
            "commands":records,"exit_code":status,"baseline_hashes_checked":len(records_to_check),
            "scope_excludes":["actual OCR inference without approved installation/execution","production financial admission","OS isolation","provider APIs","benchmark"],
            "not_os_network_isolation":True}
    save(run_artifact,"QUALITY_GATE.json",report)
    for name in ("M7_LOAD.json","M7_RESTART.json","PUBLIC_CHECKPOINT_INTEGRATION.json","AS_REPORTED_EXECUTION.json",
                 "COMMITTED_SYMBOL_EXECUTION.json","FRESH_JOINT_DELIVERY.json"):
        matches=list(temp.glob(f"*/{name}"))
        if len(matches)==1:
            save(run_artifact,name,json.loads(matches[0].read_bytes()))
    print("Run evidence",relative)
    return status


if __name__=="__main__":
    raise SystemExit(main())
