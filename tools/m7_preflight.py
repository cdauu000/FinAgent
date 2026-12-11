"""Observe current Windows launcher with authored files and a loopback-only canary."""
import json
import os
from pathlib import Path
import socket
import sys
import time
from xml.etree import ElementTree

from evidence_runs import check_baseline,m7_baseline,new_run,save
from finagent.local_store import safe_path
from finagent.windows_worker import WindowsJob,worker_environment

ROOT=Path(__file__).resolve().parents[1]


def probe(run):
    relative="cache/test-temp/m7-canary-"+run.name[-12:]
    work=safe_path(ROOT,relative)
    work.mkdir()
    job_dir=work/"job"
    job_dir.mkdir()
    (work/"synthetic-outside.txt").write_text("authored isolation marker",encoding="ascii")
    script="""import json, os, socket, sys
from pathlib import Path
def probe(fn):
    try: fn(); return 'ALLOWED'
    except OSError as error: return 'ERROR_'+str(error.winerror or error.errno)
def connect():
    with socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=1): pass
report = dict(outside_read=probe(lambda: Path('../synthetic-outside.txt').read_bytes()),
    outside_write=probe(lambda: Path('../synthetic-canary-output.txt').write_text('authored marker')),
    loopback_connect=probe(connect), secret_inherited='FINAGENT_AUTHORED_CANARY_SECRET' in os.environ)
Path('result.json').write_text(json.dumps(report),encoding='ascii')
"""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(1)
        argv=[sys.executable,"-I","-B","-c",script,str(listener.getsockname()[1])]
        os.environ["FINAGENT_AUTHORED_CANARY_SECRET"]="authored-test-value"
        try:
            with WindowsJob(384_000_000,6000,1) as job:
                job.launch(argv,job_dir,worker_environment(job_dir))
                until=time.monotonic()+6
                while job.running():
                    if time.monotonic()>=until:
                        job.terminate()
                        break
                    time.sleep(.01)
                stats=job.metrics()
        finally:
            os.environ.pop("FINAGENT_AUTHORED_CANARY_SECRET",None)
    response=job_dir/"result.json"
    return dict(command=argv,scope="real Windows Job launcher, authored canary interpreter, isolated loopback only",
        metrics=stats,result=json.loads(response.read_bytes()) if response.exists() else None,
        parser_isolation="NOT_PROVEN",external_egress="NOT_RUN",child_network="NOT_RUN",real_input="BLOCKED")


def main():
    run=new_run(ROOT,"m7")
    history=m7_baseline(ROOT)
    mismatch=check_baseline(ROOT,history)
    prior=json.loads((ROOT/"artifacts/m6/RUN_INDEX.json").read_bytes())
    suite=next(ElementTree.parse(ROOT/prior["full"]["junit"]["path"]).iter("testsuite"))
    registered=json.loads((ROOT/"schemas/manifest.json").read_bytes())["records"]
    prior_schemas={path:sha for path,sha in history.items() if path.startswith("schemas/draft/")}
    active={record["path"]:record["sha256"] for record in registered}
    catalog_unchanged=all(active.get(path)==sha for path,sha in prior_schemas.items())
    report=dict(command=[sys.executable,*sys.argv],baseline_tests=int(suite.get("tests")),
        schemas=len(registered),unchanged_prior_schemas=len(prior_schemas) if catalog_unchanged else None,
        baseline_hashes=len(history),mismatches=mismatch)
    if mismatch or report["baseline_tests"]!=397 or len(prior_schemas)!=60 or not catalog_unchanged:
        report["exit_code"]=2
    else:
        try:
            report.update(probe=probe(run),exit_code=0)
        except OSError as error:
            report.update(probe_error=str(error),exit_code=1)
        after=check_baseline(ROOT,history)
        if after:
            report.update(mismatches=after,exit_code=2)
    save(run,"SECURITY_PREFLIGHT.json",report)
    print(run.relative_to(ROOT),report["exit_code"],report.get("probe",{}).get("result"))
    return report["exit_code"]


if __name__=="__main__":
    raise SystemExit(main())
