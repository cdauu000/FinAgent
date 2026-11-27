"""Explicit schema generation/check for IMPLEMENTED_UNREVIEWED M0 contracts only."""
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
    OcrCandidate,EvidenceSupportSet,
)
from finagent.registry import RegistryDocument
from finagent.contracts.native import (LocaleProfile,NormalizedToken,IngestResult,NativeLimits,Glyph,TextSpan,ImageOccurrence,
    RouteDecision,NativeCell,TableCandidate,MetadataCandidate,PageInspection,OcrRequirement,NativeResult,JobRecord,WorkerRequest,WorkerResponse)

CONTRACT_GROUPS=(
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
)


def generated_files() -> dict[str,bytes]:
    generated={}
    records=[]
    for owner,test,models in CONTRACT_GROUPS:
        for model in models:
            key=model.__name__
            schema=model.model_json_schema(mode="validation")
            schema["$schema"]="https://json-schema.org/draft/2020-12/schema"
            milestone="m1" if model.__module__=="finagent.contracts.native" else "m0"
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
                "test_evidence":{"test_source":test,"execution":"artifacts/native/QUALITY_GATE.json",
                                 "scope":"M0 regression + M1 synthetic/native; not full OS isolation, admission or OCR proof"},
            })
    manifest={
        "manifest_version":"0.1.0","scope":"M0 foundation + consumed M1 subset; Windows CPython 3.12; controlled synthetic only",
        "approval_status":"IMPLEMENTED_UNREVIEWED","records":records,
        "deferred_contracts":[
            {"contract":name,"status":"DRAFT","milestone":milestone}
            for name,milestone in (
                ("FinancialAdmission/RuleGraph","M3"),("MultiPeriodSnapshotManifest","M3/M4"),
                ("FinancialDefinitions/Piotroski/Trend","M4"),("SemanticClaims/ClosedDraft/Receipt","M5"),
                ("Gateway/Quota/Office/FullAPI","M7"),("Assessment/Benchmark","M8"),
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
