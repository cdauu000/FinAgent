"""Prepare and validate the exact FY2025 symbol activation. Live entry requires a trusted authorizer."""
import argparse
import json
from pathlib import Path
import re

from check_b01_checkpoint import checkpoint_bytes
from evidence_runs import new_run, save
from profile_b01_cells import load_run
from profile_public_ocr import AUTHORITY, ROOT, approved_model
from run_fpt_admission import AdmissionAuthority, ENGINES, millis
from run_vas_b02 import CURRENT_MANIFEST, POLICY, current_inputs, main as run_publication

from finagent.contracts.base import ContractError
from finagent.contracts.execution import require_current_authorization
from finagent.contracts.ocr import OcrInspectionDispatch
from finagent.flow_policy import FLOW_NUMERIC_PROFILE, policy_manifest
from finagent.local_store import ControlledAuthorizer, digest, read_bounded, safe_path, strict_json
from finagent.public_development import AS_REPORTED
from finagent.registry import bundle_digest, load_registry_json
from finagent.statements import fingerprint


REVIEW = "464827bea6ea9588b038443e544ad550cd07753955f2c5cad7611f9efd738576"
SOURCE = "ee996ffcb87f0699a59c20b102082666f6716fcf9be8ee314ad2de055f79c940"
CROP = "d10ffadebdb13254f880f6c1ab248bde7d0499312b0150ce045ecd456c1cf821"
ITEM = "b02-20-0"
EXECUTABLE = "vas-b02-committed-symbol-1"
SHA = re.compile(r"[a-f0-9]{64}")


def artifact(path,pin=None,*,limit=4_000_000):
    relative=Path(path)
    if relative.is_absolute() or relative.parts[:3]!=("artifacts","m7","runs"):
        raise ContractError("VAS_B02_EXECUTABLE_PATH")
    raw=read_bounded(safe_path(ROOT,relative.as_posix(),must_exist=True),limit,expected_root=ROOT)
    if pin is not None and (not SHA.fullmatch(pin) or digest(raw)!=pin):
        raise ContractError("VAS_B02_EXECUTABLE_PIN")
    return raw


def code_inventory(review):
    paths=set(review["code_sha256"])
    paths.update(p.relative_to(ROOT).as_posix() for p in (ROOT/"src/finagent").rglob("*.py"))
    paths.update(("tools/run_vas_b02_symbol.py","tools/evidence_runs.py","tools/profile_b01_cells.py",
        "tools/profile_public_native.py","tools/profile_m6.py","tools/check_vas_flow.py",
        "artifacts/ocr/CAPABILITY_REPRODUCIBILITY.json","artifacts/ocr/PUBLIC_DEV_RUNTIME_AUTHORITY.json"))
    return {path:digest(read_bounded(safe_path(ROOT,path,must_exist=True),4_000_000,expected_root=ROOT))
            for path in sorted(paths)}


def inspect_review(review_path):
    review=strict_json(artifact(review_path,REVIEW),4_000_000)
    pin=review["policy"]
    canonical=policy_manifest(FLOW_NUMERIC_PROFILE)
    canonical.pop("policy_sha256")
    if (pin["sha256"]!=POLICY or artifact(pin["path"],POLICY)!=json.dumps(canonical,sort_keys=True,separators=(",",":")).encode()
            or review["source"]["sha256"]!=SOURCE or review["scope"]["item"]!=ITEM
            or review["scope"]["crop_sha256"]!=CROP or review["scope"]["page"]!=10
            or review["scope"]["algorithm"]!="tesseract-grouped-integer-1"
            or review["review_is_execution_authority"] is not False or review["engine_rights_reference"]!=AUTHORITY
            or len(review["code_sha256"])!=49 or not all(SHA.fullmatch(p) for p in review["code_sha256"].values())):
        raise ContractError("VAS_B02_SYMBOL_REVIEW_SCOPE")
    registry=review["registry"]
    doc=load_registry_json(artifact(registry["path"],registry["sha256"]))
    if doc.content_sha256!=review["registry_sha256"]:
        raise ContractError("VAS_B02_REGISTRY_PIN")
    for engine in ENGINES:
        _,installed,record=approved_model(engine)
        declared=review["installations"][engine]
        sealed=installed.model_copy(update={"registry_sha256":doc.content_sha256})
        if (digest(sealed.model_dump_json().encode())!=declared["installation_sha256"]
                or declared["files"]!=[file.model_dump(mode="json") for file in sealed.files]):
            raise ContractError("VAS_B02_INSTALLATION_PIN")
        root=Path(record["root"])/"installations"/sealed.installation_id
        for file in sealed.files:
            blob=read_bounded(safe_path(root,file.relative_path,must_exist=True),file.byte_length,expected_root=root)
            if len(blob)!=file.byte_length or digest(blob)!=file.sha256:
                raise ContractError("VAS_B02_INSTALLATION_PIN")
    return review


def executable(review_path,runtime_path):
    review=inspect_review(review_path)
    raw=artifact(runtime_path)
    evidence=strict_json(raw,4_000_000)
    runtime=evidence["runtime"]
    if (evidence["status"]!="VERIFIED_STAGING_ONLY" or evidence["cleanup"] is not True
            or evidence["inventory_sha256"]!=fingerprint(runtime) or not runtime
            or not all(SHA.fullmatch(pin) for pin in runtime.values())):
        raise ContractError("VAS_B02_RUNTIME_PIN")
    code=code_inventory(review)
    for path,pin in code.items():
        if path.startswith("src/finagent/") and runtime.get("Lib/site-packages/"+path.removeprefix("src/"))!=pin:
            raise ContractError("VAS_B02_POLICY_CODE_DELTA")
    return dict(kind=EXECUTABLE,status="OWNER_ACTIVATION_REQUIRED",review=dict(path=review_path,sha256=REVIEW),
        runtime=dict(path=runtime_path,sha256=digest(raw)),runtime_inventory_sha256=fingerprint(runtime),
        scope=review["scope"],source=review["source"],policy_sha256=POLICY,registry_sha256=review["registry_sha256"],
        code_sha256=code,review_code_delta={p:dict(before=sha,after=code[p]) for p,sha in review["code_sha256"].items() if code[p]!=sha},
        execution_operation="vas-b02-execute",financial_admission=False)


class CurrentSymbolActivation:
    """Only trusted broker code may supply the current exact executable authorization."""

    def __init__(self,path,sha256,context,authorizer,*,shared_runtime=None,seal_publication=None):
        self.sha256,self.context,self.authorizer=sha256,context,authorizer
        self.shared_runtime,self.seal_publication=shared_runtime,seal_publication
        self.resource="vas-b02-executable-"+sha256
        self.item_id=ITEM
        self.require()
        self.manifest=strict_json(artifact(path,sha256),4_000_000)
        candidate=executable(self.manifest["review"]["path"],self.manifest["runtime"]["path"])
        if self.manifest.get("code_sha256")!=candidate["code_sha256"]:
            raise ContractError("VAS_B02_POLICY_CODE_DELTA")
        if self.manifest!=candidate:
            raise ContractError("VAS_B02_EXECUTABLE_SCOPE")
        self.review=inspect_review(self.manifest["review"]["path"])
        runtime=self.manifest["runtime"]
        self.runtime=strict_json(artifact(runtime["path"],runtime["sha256"]),4_000_000)["runtime"]
        self.require()

    def require(self):
        ctx=self.context
        if (not SHA.fullmatch(self.sha256) or isinstance(self.authorizer,ControlledAuthorizer)
                or ctx.tenant_id.root!="public-dev-vn" or ctx.principal_id.root!="owner-dev-operator"
                or ctx.semantic_policy.root!=AS_REPORTED or ctx.source_tier!="public"
                or ctx.deadline.clock_id!="host-monotonic" or ctx.deadline.monotonic_ms<=millis()):
            raise ContractError("VAS_B02_SYMBOL_ACTIVATION_SCOPE")
        require_current_authorization(ctx,self.resource,"vas-b02-execute",self.authorizer)

    def require_installations(self,registry,bound):
        self.require()
        if (bundle_digest(registry)!=self.manifest["registry_sha256"] or set(bound)!=set(ENGINES)
                or any(pin!=self.review["installations"][engine]["installation_sha256"] for engine,(_,pin) in bound.items())):
            raise ContractError("VAS_B02_INSTALLATION_PIN")

    def require_runtime(self,hashes):
        self.require()
        if hashes!=self.runtime or code_inventory(self.review)!=self.manifest["code_sha256"]:
            raise ContractError("VAS_B02_POLICY_CODE_DELTA")

    def stage_authority(self,ctx,source,window):
        activation=self

        class ScopedAuthority(AdmissionAuthority):
            def authorize(self,current,resource_id,operation):
                activation.require()
                return super().authorize(current,resource_id,operation)

        self.require()
        authority=ScopedAuthority(ctx,source,window)
        authority.extra.update((source.source_id.root,op) for op in ("review","ocr-symbol-prepare"))
        return authority

    def inputs(self,evidence):
        self.require()
        evidence["executable_sha256"]=self.sha256
        return reviewed_inputs(self.review,evidence)


def reviewed_inputs(review,evidence):
    activation=review["previous_activation"]
    old=strict_json(artifact(activation["path"],CURRENT_MANIFEST),4_000_000)
    if old["source"]!=review["source"] or old["period"]!=review["scope"]["period"]:
        raise ContractError("VAS_B02_EXECUTABLE_SCOPE")
    original=review["previous_review"]
    proof=strict_json(artifact(original["path"],original["sha256"]),4_000_000)
    regions=[]
    for reader in ("tesseract","paddle"):
        ref=proof[reader]
        profile_path=Path(ref["profile"])
        record=load_run(profile_path.parent.name,ref["sha256"])
        pins=record["ocr"]["inspection_checkpoint"]
        packet=checkpoint_bytes(record,Path(record["local_checkpoint_packet"]),set(pins))
        dispatch=OcrInspectionDispatch.model_validate_json(packet["dispatch"])
        item,=dispatch.task.items
        if (dispatch.task.source.model_dump(mode="json")!=review["source"] or item.item_id.root!=ITEM
                or item.region.page.physical_number!=review["scope"]["page"] or item.input_raster.sha256!=CROP):
            raise ContractError("VAS_B02_SYMBOL_CROP_SCOPE")
        regions.append(item)
    if regions[0].region!=regions[1].region or regions[0].input_raster!=regions[1].input_raster:
        raise ContractError("VAS_B02_SYMBOL_CROP_SCOPE")
    return current_inputs(old,evidence,committed_symbol=regions[0])


def execute(path,sha256,context,authorizer,questions,*,shared_runtime=None,seal_publication=None):
    activation=CurrentSymbolActivation(path,sha256,context,authorizer,
                                       shared_runtime=shared_runtime,seal_publication=seal_publication)
    return run_publication([path,"--current-2025",*(word for question in questions for word in ("--question",question))],
                           activation=activation)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review")
    parser.add_argument("runtime")
    args=parser.parse_args()
    body=executable(args.review,args.runtime)
    evidence={}
    reviewed_inputs(inspect_review(args.review),evidence)
    run=new_run(ROOT,"m7")
    name="VNM_FY2025_B02_SYMBOL_EXECUTABLE.json"
    save(run,name,body)
    save(run,"VNM_FY2025_SYMBOL_PREFLIGHT.json",evidence|dict(execution_authorized=False))
    print((run/name).relative_to(ROOT),digest((run/name).read_bytes()))


if __name__=="__main__":
    main()
