"""Explicit schema generation/check for consumed IMPLEMENTED_UNREVIEWED contracts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from finagent.contracts.base import SafeError
from finagent.contracts.identity import SourceRef,PageRef
from finagent.contracts.execution import ExecutionContext,Deadline,ResourceBudget,AttemptRef,LeaseRef,AuthorizationDecision
from finagent.contracts.numeric import NumericProfile,IntegerValue,DecimalValue,SourceNumber,DivisionResult
from finagent.contracts.geometry import Box,Affine,CoordinateSpace,RegionRef,PageGeometry,RasterProvenance
from finagent.contracts.context import StockPeriod,FlowPeriod,SourcePrecision,ContextBinding
from finagent.contracts.ocr import (
    ArtifactSpec,BackendSpec,EngineSpec,ReadingAncestry,OcrTask,OcrObservation,OcrBatchResult,
    OcrCandidate,EvidenceSupportSet,OcrInstalledFile,OcrInstallation,OcrDispatch,OcrWorkerResponse,
)
from finagent.registry import RegistryDocument
from finagent.contracts.publication import PublicDevSnapshotRef, SnapshotRef
from finagent.contracts.analytics import MultiPeriodSnapshotManifest, PublicDevSnapshotManifest
from finagent.contracts.agent import AgentRequest,AnswerSet,AnswerDraft
from finagent.gateway import MockComposeRequest,MockComposeReply
from finagent.local_api import CancelRun
from finagent.contracts.native import (LocaleProfile,NormalizedToken,IngestResult,NativeLimits,Glyph,TextSpan,ImageOccurrence,
    RouteDecision,NativeCell,TableCandidate,MetadataCandidate,PageInspection,OcrRequirement,NativeResult,JobRecord,WorkerRequest,WorkerResponse)

CONTRACT_GROUPS=(
    ("DATA_MODEL.md D.3/D.7","tests/test_public_checkpoint_integration.py",(PublicDevSnapshotRef,PublicDevSnapshotManifest)),
    ("LLM_GATEWAY_DESIGN.md G.5","tests/test_m7_application.py",(MockComposeRequest,MockComposeReply)),
    ("ARCHITECTURE.md 11.6/23.5","tests/test_m7_application.py",(CancelRun,)),
    ("AGENT_CORE_DESIGN.md A.4/A.5","tests/test_local_agent.py",(AgentRequest,AnswerSet,AnswerDraft)),
    ("DATA_MODEL.md D.7","tests/test_financial_analytics.py",(MultiPeriodSnapshotManifest,)),
    ("DATA_MODEL.md D.3/D.7","tests/test_financial_understanding.py",(SnapshotRef,)),
    ("DATA_MODEL.md D", "tests/test_identity_execution.py",(SafeError,SourceRef,PageRef)),
    ("SECURITY_POLICY.md S.4; ARCHITECTURE.md 11.6","tests/test_identity_execution.py",
        (ExecutionContext,Deadline,ResourceBudget,AttemptRef,LeaseRef,AuthorizationDecision)),
    ("DATA_MODEL.md D.6/D.8","tests/test_numeric.py",
        (NumericProfile,IntegerValue,DecimalValue,SourceNumber,DivisionResult)),
    ("DATA_MODEL.md D.2; OCR_ARCHITECTURE.md O.4","tests/test_geometry.py",
        (Box,Affine,CoordinateSpace,RegionRef,PageGeometry,RasterProvenance)),
    ("DATA_MODEL.md D.5/D.8","tests/test_context.py",(StockPeriod,FlowPeriod,SourcePrecision,ContextBinding)),
    ("OCR_ARCHITECTURE.md O.5; DATA_MODEL.md D.5","tests/test_ocr_registry.py",
        (ArtifactSpec,BackendSpec,EngineSpec,ReadingAncestry,OcrTask,OcrObservation,OcrBatchResult,OcrCandidate,EvidenceSupportSet)),
    ("OCR_ARCHITECTURE.md 6.3/O.5","tests/test_ocr_registry.py",(RegistryDocument,)),
    ("DATA_MODEL.md D.10; SECURITY_POLICY.md S.9","tests/test_native_numeric.py",(LocaleProfile,NormalizedToken)),
    ("SECURITY_POLICY.md S.9","tests/test_native_store.py",(IngestResult,JobRecord)),
    ("DATA_MODEL.md D.10; OCR_ARCHITECTURE.md O.6","tests/test_native_pdf.py",
        (NativeLimits,Glyph,TextSpan,ImageOccurrence,RouteDecision,NativeCell,TableCandidate,MetadataCandidate,PageInspection,OcrRequirement,NativeResult)),
    ("SECURITY_POLICY.md S.9","tests/test_native_worker.py",(WorkerRequest,WorkerResponse)),
    ("DATA_MODEL.md D.11; OCR_ARCHITECTURE.md O.7","tests/test_m2_bindings.py",
        (OcrInstalledFile,OcrInstallation,OcrDispatch,OcrWorkerResponse)),
)


def generated_files() -> dict[str,bytes]:
    generated={}
    records=[]
    for owner,test,models in CONTRACT_GROUPS:
        for model in models:
            key=model.__name__
            schema=model.model_json_schema(mode="validation")
            schema["$schema"]="https://json-schema.org/draft/2020-12/schema"
            milestone="m2" if model in (OcrInstalledFile,OcrInstallation,OcrDispatch,OcrWorkerResponse) else "m1" if model.__module__=="finagent.contracts.native" else "m0"
            if model is SnapshotRef:
                milestone="m3"
            if model is MultiPeriodSnapshotManifest:
                milestone="m4"
            if model in (AgentRequest,AnswerSet,AnswerDraft):
                milestone="m5"
            if model in (MockComposeRequest,MockComposeReply,CancelRun):
                milestone="m7"
            if model in (PublicDevSnapshotRef,PublicDevSnapshotManifest):
                milestone="m7"
            schema["$id"]="urn:finagent:"+milestone+":"+key+":0.1.0"
            schema["x-finagent-status"]="IMPLEMENTED_UNREVIEWED"
            content=(json.dumps(schema,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii")
            path="schemas/draft/"+key+".schema.json"
            generated[path]=content
            records.append({
                "contract_id":key,"version":"0.1.0","owner":"docs/"+owner,
                "path":path,"sha256":hashlib.sha256(content).hexdigest(),
                "implementation":{"module":model.__module__,"symbol":key},
                "compatibility_status":"INITIAL_DRAFT_NO_FROZEN_PREDECESSOR",
                "approval_status":"IMPLEMENTED_UNREVIEWED","owner_approval_ref":None,
                "test_evidence":{"test_source":test,"execution":"artifacts/ocr/QUALITY_GATE.json",
                                 "scope":"M0/M1 regression + M2 synthetic boundaries; not OS isolation, admission or OCR exactness"},
            })
            if milestone=="m3":
                records[-1]["test_evidence"].update(execution="artifacts/m3/QUALITY_GATE.json",scope="Synthetic SQLite publication, pinned reads and outbox")
            if milestone=="m4":
                records[-1]["test_evidence"].update(execution="artifacts/m4/QUALITY_GATE.json",scope="Synthetic cutoff selection and analytics lineage")
            if milestone=="m5":
                records[-1]["test_evidence"].update(execution="artifacts/m5/runs",scope="Local synthetic request, claims and closed draft")
            if milestone=="m7":
                records[-1]["test_evidence"].update(execution="artifacts/m7/runs",scope="Value-blind mock transport and local job cancellation")
            if model in (PublicDevSnapshotRef,PublicDevSnapshotManifest):
                records[-1]["test_evidence"].update(scope="Public DEV namespace on authored B01 checkpoint fixtures")
    manifest={
        "manifest_version":"0.1.0","scope":"M0 foundation + consumed M1/M2/M3/M4/M5/M7 subset; Windows CPython 3.12; controlled synthetic only",
        "approval_status":"IMPLEMENTED_UNREVIEWED","records":records,
        "deferred_contracts":[
            {"contract":name,"status":"DRAFT","milestone":milestone}
            for name,milestone in (
                ("FinancialAdmission/RuleGraph","M3"),("MultiPeriodSnapshotManifestFullSelectionPolicies","M4"),
                ("FinancialDefinitions/Piotroski/Trend","M4"),("DistributedReceiptAndExternalSinks","M7"),
                ("LiveGateway/Office/RemainingAPI","M7"),("Assessment/Benchmark","M8"),
            )
        ],
    }
    generated["schemas/manifest.json"]=(json.dumps(manifest,indent=2,ensure_ascii=True)+"\n").encode("ascii")
    return generated


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write",action="store_true",help="Regenerate draft snapshots; never approve/freeze")
    parser.add_argument("--check",action="store_true",help="Read-only compatibility snapshot check")
    args=parser.parse_args()
    if args.write==args.check:
        parser.error("Choose exactly one of --write or --check")
    root=Path(__file__).resolve().parents[1]
    failures=[]
    generated=generated_files()
    for relative,content in generated.items():
        path=root/relative
        if args.write:
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(content)
        elif not path.exists() or path.read_bytes()!=content:
            failures.append(relative)
    if args.check:
        expected={root/p for p in generated if p!="schemas/manifest.json"}
        actual=set((root/"schemas/draft").glob("*.schema.json"))
        failures.extend(str(p.relative_to(root)) for p in actual-expected)
    if failures:
        print("Schema snapshot mismatch: "+", ".join(sorted(failures)))
        return 1
    print(str(len(generated)-1)+" IMPLEMENTED_UNREVIEWED schemas "+("written" if args.write else "checked")+"; no approval/freeze")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
