"""Run one Owner-initiated AppContainer HTML control using only authored bytes."""
import argparse
import ctypes as c
import json
import os
from pathlib import Path
import sys
import time

from evidence_runs import new_run, save
from finagent.contracts.base import ContractError
from finagent.contracts.execution import AttemptRef, Deadline
from finagent.contracts.identity import TenantId
from finagent.html_observation import HtmlObservation, HtmlObservationRequest, MAX_HTML_RESPONSE_BYTES, verify_observation
from finagent.local_store import atomic_write, digest, read_bounded, safe_path, source_for, strict_json
import p0_appcontainer as ac
from verified_runtime import RuntimeLease


REPO = Path(__file__).resolve().parents[1]
OWNER = "S-1-5-21-3709245559-1221102809-3453343041-1001"
SOURCE = (b'<h2 id="control">Example Trust Statement</h2><h3 id="cash">Cash flow statement</h3>'
          b'<table><tr><th>Line</th><th>2024-25</th><th>2023-24</th></tr>'
          b'<tr><td>Authored only</td><td>17</td><td>12</td></tr></table>')
SCOPE = "CMA_HTML_AUTHORED_CONTROL_ONLY"
PINS = ("tools/cma_html_owner_canary.py", "tools/html_observation_worker.py", "tools/p0_appcontainer.py",
        "tools/verified_runtime.py", "tools/evidence_runs.py", "src/finagent/html_observation.py",
        "src/finagent/agent_core.py", "src/finagent/agent_tools.py", "src/finagent/local_store.py",
        "src/finagent/windows_worker.py", "src/finagent/contracts/execution.py", "uv.lock")
DIAGNOSTIC_BOOTSTRAP = r'''
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import json
import runpy
import sys

class BoundedOutput:
    def __init__(self):
        self.text = ""
        self.truncated = False

    def write(self, text):
        room = 1024-len(self.text)
        self.text += text[:room]
        self.truncated |= len(text)>room
        return len(text)

    def flush(self):
        pass

stdout, stderr = BoundedOutput(), BoundedOutput()
sys.argv = sys.argv[1:]
compare_input_roots = sys.argv[:1]==["--compare-input-roots"]
if compare_input_roots:
    del sys.argv[0]
details = dict(argv=sys.argv, cwd=str(Path.cwd()), executable=sys.executable,
               python=sys.version.split()[0], import_paths=sys.path)
exit_code = 0
try:
    if compare_input_roots:
        attempt = Path.cwd().parent
        details["input_path_controls"] = {}
        for label,path in (("attempt_parent",attempt),("input_directory",attempt/"input")):
            try:
                resolved = path.resolve(strict=True)
            except OSError as error:
                result = dict(operation="Path.resolve(strict=True)", error_type=type(error).__name__,
                              winerror=getattr(error,"winerror",None), errno=error.errno)
            else:
                result = dict(operation="Path.resolve(strict=True)", matches_expected=resolved==path)
            details["input_path_controls"][label] = result
    with redirect_stdout(stdout), redirect_stderr(stderr):
        runpy.run_path(sys.argv[0],run_name="__main__")
except SystemExit as error:
    exit_code = error.code if type(error.code) is int else 1
except Exception as error:
    exit_code = 1
    details["startup_error"] = dict(type=type(error).__name__, winerror=getattr(error,"winerror",None),
        errno=getattr(error,"errno",None), dependency=getattr(error,"name",None),
        filename=Path(error.filename).name if getattr(error,"filename",None) else None)
    stderr.write(type(error).__name__)
finally:
    details["loaded_dependencies"] = {name:getattr(sys.modules[name],"__file__",None)
        for name in ("ctypes","html.parser","finagent","pydantic","pydantic_core") if name in sys.modules}
    details.update(exit_code=exit_code,stdout=stdout.text,stderr=stderr.text,
                   stdout_truncated=stdout.truncated,stderr_truncated=stderr.truncated)
    with Path("worker-exit.json").open("x",encoding="utf-8") as out:
        json.dump(details,out,ensure_ascii=True)
raise SystemExit(exit_code)
'''


def manifest(path, expected):
    raw=read_bounded(safe_path(REPO,path,must_exist=True),16_384,expected_root=REPO)
    if digest(raw)!=expected:
        raise ContractError("HTML_CANARY_MANIFEST_PIN")
    body=strict_json(raw,16_384)
    if (not isinstance(body,dict) or body.get("scope")!=SCOPE or body.get("broker_sid")!=OWNER
            or body.get("authored_sha256")!=digest(SOURCE) or set(body.get("code_pins",{}))!=set(PINS)
            or any(digest(read_bounded(safe_path(REPO,name,must_exist=True),2_000_000,expected_root=REPO))!=body["code_pins"][name]
                   for name in PINS)):
        raise ContractError("HTML_CANARY_CODE_PIN")
    return body


def require_worker(result, sid):
    token=result["identity"]
    if (result["exit_code"]!=0 or result["trigger"] or result["active_processes"]!=0
            or token["sid"]!=sid or not token["appcontainer"] or token["capabilities"] or not token["job_member"]):
        raise ContractError("HTML_CANARY_WORKER_FAILED")


def run_control(body, temp, run, report, *, diagnostic):
    root=temp/("attempt-"+run.name[-12:])
    if not diagnostic:
        ac.profile_preflight(run,report)
    else:
        report["profile_preflight"]={"status":"NOT_REPEATED", "prior_run":body["prior_failure"]["path"]}
    root.mkdir()
    try:
        runtime,inputs,work,broker=(root/name for name in ("runtime","input","work","broker"))
        for directory in (runtime,inputs,work,broker):
            directory.mkdir()
        with RuntimeLease(root) as lease:
            stage=ac.stage(runtime,native_only=True,lease=lease,deadline=time.perf_counter()+180)
            for path,expected in (("python.exe",body["interpreter_sha256"]),
                                  ("Lib/site-packages/finagent/html_observation.py",body["code_pins"]["src/finagent/html_observation.py"])):
                if lease.files[runtime/path][1]!=expected:
                    raise ContractError("HTML_CANARY_STAGED_PIN")
            worker=runtime/"html_observation_worker.py"
            atomic_write(worker,(REPO/"tools/html_observation_worker.py").read_bytes())
            if lease.file(worker)!=body["code_pins"]["tools/html_observation_worker.py"]:
                raise ContractError("HTML_CANARY_STAGED_WORKER_PIN")
            source=source_for(SOURCE,TenantId("synthetic"))
            key="html-"+run.name[-12:]
            attempt=AttemptRef(task_id=key,attempt_id=key,epoch=1,lease_id=key,owner_id="html-owner-control",
                               source_revision=source.revision_id)
            raw_input=inputs/"source.html"
            atomic_write(raw_input,SOURCE)
            runtime_marker=runtime/"access-marker.txt"
            work_marker=work/"access-marker.txt"
            broker_marker=broker/"access-marker.txt"
            for marker in (runtime_marker,work_marker,broker_marker):
                atomic_write(marker,b"authored HTML canary ACL marker")
            with ac.profile("FinAgent.HtmlControl."+run.name[-12:],run,report) as active:
                sid=active[1]
                ac.acl(root,"/grant:r",f"*{sid}:(X)")
                for directory in (runtime,inputs):
                    ac.acl(directory,"/grant:r",f"*{sid}:(OI)(CI)(RX)")
                ac.acl(work,"/grant:r",f"*{sid}:(OI)(CI)(M)")
                ac.acl(work,"/grant",f"*{OWNER}:(WO)")
                try:
                    ac.acl(work,"/setintegritylevel","(OI)(CI)L")
                finally:
                    ac.acl(work,"/remove:g",f"*{OWNER}")
                if not diagnostic:
                    probes={"input":str(raw_input),"runtime":str(runtime_marker),"broker":str(broker_marker)}
                    for path in probes.values():
                        with Path(path).open("r+b"):
                            pass
                    proof=ac.execute(work,runtime,["-I","-B","-c",ac.ACCESS_PROBE,str(work_marker),json.dumps(probes)],active,8_000)
                    require_worker(proof,sid)
                    report["acl_controls"]=strict_json(read_bounded(work/"access-proof.json",8_192,expected_root=work),8_192)
                    if report["acl_controls"]!={"input":{"read":0,"write":5},"runtime":{"read":0,"write":5},
                                                "broker":{"read":5,"write":5},"own":{"read":0,"write":0}}:
                        raise ContractError("HTML_CANARY_ACCESS_UNPROVEN")
                deadline=Deadline(clock_id="host-monotonic",monotonic_ms=time.monotonic_ns()//1_000_000+15_000)
                request=HtmlObservationRequest(source=source,attempt=attempt,deadline=deadline)
                request_path=inputs/"request.json"
                atomic_write(request_path,request.model_dump_json().encode("utf-8"))
                for path in (runtime_marker,raw_input,request_path):
                    lease.file(path)
                if lease.files[raw_input][1]!=source.sha256:
                    raise ContractError("HTML_CANARY_AUTHORED_INPUT_PIN")
                report["runtime_input_seal"]=lease.seal((runtime,inputs))
                lease.require(report["runtime_input_seal"])
                path_controls=diagnostic and "input_directory_failure" in body
                args=["-I","-B","-c",DIAGNOSTIC_BOOTSTRAP]
                if path_controls:
                    args.append("--compare-input-roots")
                args.append(str(worker))
                report["launch"]=dict(executable=str(runtime/"python.exe"),cwd=str(work),worker_argv=[str(worker)],
                    flags=args[:3],bootstrap_sha256=digest(DIAGNOSTIC_BOOTSTRAP.encode("utf-8")),
                    compares_input_roots=path_controls,request_path=str(request_path),source_path=str(raw_input),
                    staged_packages=stage["packages"])
                proof=ac.execute(work,runtime,args,active,8_000,deadline_ms=deadline.monotonic_ms)
                report["worker"]=proof
                diagnostic_path=work/"worker-exit.json"
                if diagnostic_path.is_file():
                    report["worker_exit_diagnostic"]=strict_json(read_bounded(
                        safe_path(work,"worker-exit.json",must_exist=True),16_384,expected_root=work),16_384)
                else:
                    report["worker_exit_diagnostic"]={"status":"NOT_WRITTEN"}
                if report["worker_exit_diagnostic"].get("exit_code",proof["exit_code"])!=proof["exit_code"]:
                    raise ContractError("HTML_CANARY_EXIT_CODE_MISMATCH")
                require_worker(proof,sid)
                lease.require(report["runtime_input_seal"])
                response=HtmlObservation.model_validate_json(read_bounded(
                    work/"response.json",MAX_HTML_RESPONSE_BYTES,expected_root=work))
                observation=verify_observation(request,response)
                if len(observation.regions)!=2 or observation.regions[-1].cells!=("Authored only","17","12"):
                    raise ContractError("HTML_CANARY_OBSERVATION_MISMATCH")
                report.update(observed_regions=len(observation.regions),staged_file_count=len(stage["files"]),
                              staged_bytes=sum(entry["bytes"] for entry in stage["files"]))
            if report.get("profile_delete_hresult")!="0x00000000" or report.get("profile_storage_removed") is not True:
                raise ContractError("HTML_CANARY_PROFILE_CLEANUP")
    finally:
        ac.purge_owned(root,temp)
        report["attempt_removed"]=not root.exists()
        if not report["attempt_removed"]:
            raise ContractError("HTML_CANARY_SCRATCH_CLEANUP")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest",required=True)
    parser.add_argument("--sha256",required=True)
    parser.add_argument("--exit-diagnostics",action="store_true")
    args=parser.parse_args()
    report=dict(scope=SCOPE,status="BLOCKED",real_input=False,financial_admission=False,external_endpoints_contacted=False,
                definitive_network_deny="NOT_RUN")
    body=manifest(args.manifest,args.sha256)
    broker=ac.broker_sid()
    if broker!=OWNER or c.WinDLL("shell32").IsUserAnAdmin():
        raise ContractError("HTML_CANARY_REQUIRES_NON_ELEVATED_OWNER_SESSION")
    if args.exit_diagnostics:
        prior=body.get("prior_failure")
        if not isinstance(prior,dict) or set(prior)!={"path","sha256"}:
            raise ContractError("HTML_CANARY_PRIOR_PIN")
        raw=read_bounded(safe_path(REPO,prior["path"],must_exist=True),16_384,expected_root=REPO)
        if digest(raw)!=prior["sha256"]:
            raise ContractError("HTML_CANARY_PRIOR_PIN")
        prior=strict_json(raw,16_384)
        if (prior["scope"]!=SCOPE or prior["broker_sid"]!=broker
                or prior["profile_preflight"]["status"]!="PROFILE_AVAILABLE"
                or prior["blocker"]!="HTML_CANARY_WORKER_FAILED" or prior["worker"]["exit_code"]!=2
                or prior["worker"]["trigger"] is not None or not prior["attempt_removed"]
                or not prior["profile_storage_removed"]):
            raise ContractError("HTML_CANARY_PRIOR_EXIT_SCOPE")
        if "input_directory_failure" in body:
            failure=body["input_directory_failure"]
            raw=read_bounded(safe_path(REPO,failure["path"],must_exist=True),16_384,expected_root=REPO)
            if digest(raw)!=failure["sha256"]:
                raise ContractError("HTML_CANARY_INPUT_DIRECTORY_FAILURE_PIN")
            failed=strict_json(raw,16_384)
            stderr=strict_json(failed["worker_exit_diagnostic"]["stderr"].encode("utf-8"),4_096)
            if (failed["scope"]!=SCOPE or failed["broker_sid"]!=broker or failed["real_input"]
                    or failed["worker"]["exit_code"]!=2 or failed["worker"]["trigger"] is not None
                    or not failed["worker"]["identity"]["appcontainer"] or not failed["attempt_removed"]
                    or not failed["profile_storage_removed"] or stderr["stage"]!="input_directory"
                    or stderr["error_type"]!="PermissionError" or stderr["winerror"]!=5):
                raise ContractError("HTML_CANARY_INPUT_DIRECTORY_FAILURE_SCOPE")
    local=Path(os.environ["LOCALAPPDATA"])
    temp=(local/"Temp").resolve(strict=True)
    if local!=Path(r"C:\Users\ADMIN\AppData\Local") or temp!=local/"Temp":
        raise ContractError("HTML_CANARY_TEMP_SCOPE")
    ac.verify_plain(temp)
    run=new_run(REPO,"m7")
    report.update(broker_sid=broker,manifest_sha256=args.sha256,authored_sha256=digest(SOURCE))
    print(run.relative_to(REPO),flush=True)
    try:
        run_control(body,temp,run,report,diagnostic=args.exit_diagnostics)
        report["status"]="AUTHORED_CONTROL_PASS"
        return 0
    except (ContractError,RuntimeError,OSError,ValueError) as error:
        report["blocker"]=error.code if isinstance(error,ContractError) else str(error)
        return 1
    finally:
        save(run,"CMA_HTML_OWNER_CANARY.json",report)


if __name__=="__main__":
    raise SystemExit(main())
