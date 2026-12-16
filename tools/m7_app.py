"""Local CLI host for one authorized, authored synthetic catalog."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys

from pydantic import ValidationError

from profile_m6 import ROOT, context, native_setup
from finagent.agent_core import LocalAgent
from finagent.agent_jobs import AgentJobs,RESOURCE
from finagent.contracts.analytics import Availability
from finagent.contracts.base import ContractError
from finagent.contracts.publication import SnapshotRef
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_store import FinancialStore
from finagent.gateway import LocalMock,MockGateway
from finagent.local_api import LocalAPI
from finagent.local_store import BlobStore,ControlledAuthorizer,JobStore,SyntheticCatalog,digest,read_bounded,safe_path
from finagent.native_service import NativeService
from finagent.registry import load_registry_json


AUTHORED_FIXTURES = {
    "basic":"9641c810144ed8eb84af00ccc40dfb3a041104104d58f69d96f132611288117c",
    "analysis":"8b461995588891ff75e908ff5362b89eb8c854ebc0e6ee669d9d6fd2383094ab",
}


def runtime(name):
    if not re.fullmatch(r"m7-[a-z0-9]{6,25}",name):
        raise ContractError("CLI_RUNTIME_SCOPE")
    return safe_path(ROOT,"cache/test-temp/"+name)


def initialize(name,fixture="basic"):
    root=runtime(name)
    root.mkdir()
    sys.path.insert(0,str(ROOT/"tests"))
    from financial_fixtures import INDIRECT_CASH_ROWS,SPRINT_NOTE,SPRINT_PAGES,write
    if fixture=="analysis":
        write(root/"fixtures",pages=(*SPRINT_PAGES,("B03",INDIRECT_CASH_ROWS)),note=SPRINT_NOTE,column_x=(20,82,310,408))
    else:
        write(root/"fixtures",note="Cash movements discussed separately")
    original=read_bounded(root/"fixtures/statements.pdf",65536,expected_root=root/"fixtures")
    if digest(original)!=AUTHORED_FIXTURES[fixture]:
        raise ContractError("CLI_AUTHORED_FIXTURE_PIN_MISMATCH")
    catalog=SyntheticCatalog(root/"fixtures")
    native,_,ctx,req=native_setup(root/"native",catalog,"statements.pdf")
    parent,_,_=native.process(req,"m7-demo-parent")
    profile=load_registry_json((ROOT/"config/foundation.synthetic.json").read_bytes()).bundle.numeric_profiles[0]
    storage=FinancialStore(root,native,profile)
    ref=storage.publish(ctx,parent.job_id,0,"m7-demo-snapshot")
    EvidenceIndex(storage).apply(ctx,ref)
    with safe_path(root,"catalog-ref.json").open("x",encoding="utf-8") as handle:
        handle.write(ref.model_dump_json())
    return root


def open_workspace(name,*,shell=False,requested_snapshot=None):
    root=runtime(name)
    ref=SnapshotRef.model_validate_json(read_bounded(safe_path(root,"catalog-ref.json",must_exist=True),4096,expected_root=root))
    fixture=next((label for label,sha in AUTHORED_FIXTURES.items() if ref.source.sha256==sha),None)
    if shell and (fixture is None or ref.source.tenant_id.root!="synthetic" or ref.revision!=1):
        raise ContractError("CLI_AUTHORED_SNAPSHOT_REQUIRED")
    if requested_snapshot is not None and requested_snapshot!=ref.sha256:
        raise ContractError("CLI_SNAPSHOT_PIN_MISMATCH")
    auth=ControlledAuthorizer()
    if shell:
        ctx=context(auth)
        auth.revoke(ctx,"ingest","create")
        for operation in ("read","review"):
            auth.grant(ctx,ref.source.source_id.root,operation)
    else:
        ctx=context(auth,ref.source)
        for op in ("submit","read","work","cancel","export"):
            auth.grant(ctx,RESOURCE,op)
        auth.grant(ctx,MockGateway.RESOURCE,"compose")
    catalog=SyntheticCatalog(safe_path(root,"fixtures",must_exist=True))
    native_root=safe_path(root,"native",must_exist=True)
    native=NativeService(BlobStore(native_root,auth,catalog),JobStore(native_root,auth),None)
    native.blobs.read(ref.source,ctx)
    profile=load_registry_json((ROOT/"config/foundation.synthetic.json").read_bytes()).bundle.numeric_profiles[0]
    store=FinancialStore(root,native,profile)
    release=Availability(snapshot=ref,published=date(2026,1,2),effective=date(2025,12,31),
                         ingested=date(2026,1,2),evidence="m7-authored-demo")
    return store,release,ctx,auth,fixture


def application(name):
    store,release,ctx,_,_=open_workspace(name)
    agent=LocalAgent(store,EvidenceIndex(store),[release],gateway=MockGateway(store,LocalMock()))
    return LocalAPI(AgentJobs(store,agent)),ctx


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace",help="Local workspace name, such as m7-ownerdev")
    parser.add_argument("operation",choices=["init","submit","work","status","events","result","export","cancel","shell"])
    parser.add_argument("argument",nargs="?")
    parser.add_argument("--official",action="store_true")
    parser.add_argument("--fixture",choices=AUTHORED_FIXTURES,default="basic",help="Authored document for init")
    parser.add_argument("--source-mode",choices=("authored","historical","actual"),default="authored",
                        help="Execution mode for shell")
    args=parser.parse_args()
    try:
        if args.operation=="init":
            initialize(args.workspace,args.fixture)
            print('{"status":"SYNTHETIC_INITIALIZED"}')
            return 0
        if args.operation=="shell":
            from m7_owner_shell import shell
            return shell(args.source_mode,lambda:open_workspace(args.workspace,shell=True,requested_snapshot=args.argument))
        api,ctx=application(args.workspace)
        job=args.argument
        if args.operation=="work":
            print(json.dumps(api.jobs.run_one(ctx,job)))
            return 0
        if args.operation=="submit":
            response=api.handle("POST","/v1/agent/run",ctx,body=sys.stdin.buffer.read(8193),idempotency_key=job)
        else:
            paths={"status":f"/v1/jobs/{job}","events":f"/v1/jobs/{job}/events","result":f"/v1/agent/runs/{job}",
                   "export":f"/v1/agent/runs/{job}/export?format=json"+("&purpose=official" if args.official else ""),
                   "cancel":f"/v1/jobs/{job}/cancel"}
            cancel=args.operation=="cancel"
            response=api.handle("POST" if cancel else "GET",paths[args.operation],ctx,
                                body=sys.stdin.buffer.read(8193) if cancel else b"")
        if "X-FinAgent-Receipt" in response.headers:
            print(response.headers["X-FinAgent-Receipt"],file=sys.stderr)
        sys.stdout.buffer.write(response.body)
        return 0 if response.status<400 else 1
    except ContractError as error:
        print(json.dumps({"code":error.code}))
        return 1
    except (ValidationError,FileNotFoundError,FileExistsError) as error:
        code={ValidationError:"CLI_CATALOG_INVALID",FileNotFoundError:"CLI_WORKSPACE_NOT_INITIALIZED",
              FileExistsError:"CLI_WORKSPACE_ALREADY_EXISTS"}[type(error)]
        print(json.dumps({"code":code}))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
