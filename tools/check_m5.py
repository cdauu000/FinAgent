"""Run M5 targeted regressions under a fresh workspace evidence directory."""
import json
import os
from pathlib import Path
import subprocess
import sys

from evidence_runs import baseline,check_baseline,new_run,save
from finagent.agent_core import DEFAULT_BUDGET
from finagent.local_store import safe_path
from finagent.statements import fingerprint


def main():
    repo=Path(__file__).resolve().parents[1]
    run=new_run(repo,"m5")
    history=baseline(repo)
    mismatch=check_baseline(repo,history)
    if mismatch:
        save(run,"INTEGRITY_FAILURE.json",dict(stage="before",mismatches=mismatch))
        return 2
    temp=safe_path(repo,"cache/test-temp/a"+run.name[-12:])
    if temp.exists():
        raise ValueError("Test directory already exists")
    env=os.environ.copy()
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",PYTHONNOUSERSITE="1",PYTHONUTF8="1")
    env.pop("PYTHONPATH",None)
    command=[sys.executable,"-m","pytest","-q","--tb=short","--basetemp",str(temp),"--junitxml",str(run/"pytest.xml"),
             "tests/test_local_agent.py","tests/test_financial_inputs.py","tests/test_architecture_security.py"]
    save(run,"EXECUTION_PLAN.json",dict(command=command,budget=DEFAULT_BUDGET,budget_sha256=fingerprint(DEFAULT_BUDGET)))
    result=subprocess.run(command,cwd=repo,env=env,text=True,encoding="utf-8",errors="replace",capture_output=True,check=False)
    report=dict(command=command,exit_code=result.returncode,stdout=result.stdout,stderr=result.stderr,
                budget=DEFAULT_BUDGET,budget_sha256=fingerprint(DEFAULT_BUDGET),baseline_hashes_checked=len(history))
    mismatch=check_baseline(repo,history)
    if mismatch:
        save(run,"INTEGRITY_FAILURE.json",dict(stage="after",mismatches=mismatch,diagnostic=report))
        return 2
    save(run,"TARGETED.json",report)
    if result.returncode==0:
        (fixture,)=temp.glob("*/agent_demonstration.json")
        save(run,"NATIVE_AGENT_ANSWER.json",json.loads(fixture.read_bytes()))
    print(result.stdout)
    print(result.stderr,file=sys.stderr)
    print("Run evidence",run.relative_to(repo))
    return result.returncode


if __name__=="__main__":
    raise SystemExit(main())
