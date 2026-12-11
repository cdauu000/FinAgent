"""One owner-authorized F.6 verification using preserved synthetic checkpoints."""
import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid
import xml.etree.ElementTree as ET

from evidence_runs import check_baseline, m7_baseline, new_run, save
from profile_m6 import ROOT, context
from profile_m6_ocr import RUNTIME
from finagent.agent_core import LocalAgent
from finagent.agent_tools import intent, requirements
from finagent.contracts.agent import AgentRequest, Selection
from finagent.contracts.analytics import Availability
from finagent.contracts.base import ContractError
from finagent.contracts.context import FlowPeriod
from finagent.contracts.execution import require_current_authorization
from finagent.contracts.identity import SourceRef
from finagent.evidence_retrieval import EvidenceIndex
from finagent.financial_inputs import checkpoint_inputs, grade_b_rows
from finagent.financial_kernel import calculate
from finagent.financial_store import FinancialStore
from finagent.local_store import BlobStore, ControlledAuthorizer, JobStore, SyntheticCatalog, digest, read_bounded, safe_path
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator
from finagent.p0_grade_b import GradeBWindow, INSTALLATIONS, OWNER_DECISION, POLICY_ID, REGISTRY, REVISION, SOURCE
from finagent.registry import bundle_digest, load_registry_json
from finagent.statements import fingerprint, map_pages

DECISION = "5bae6e740594363ba24fa4236a89082719cb3eed5eb596884fd176db0545533b"
WORKLOAD = "p0-b02-gross-current-2025-comparative-2024"
ART = ROOT / "artifacts/m7"
PRIOR = ART / "runs/20261130T074640Z-b5fbcd26b6c44f698d9a9f1e6e858c03"
P0 = ART / "runs/20261130T054827Z-0aa3455ac69045eba8fae626bb3d1740"
BASELINE_JUNIT = ART / "runs/20261130T115042Z-13de6bfe5e064b4fa087e007da864ca1/pytest.xml"
PREVIOUS_F6 = ART / "runs/20261130T115836Z-9af0064693254ee9b336f13b630c4cd6"
PREVIOUS_DECISION = "72f32ef19ef620bfacf56c9efd298a49d74239b6e33652147bf8207f6f71aec3"
PREVIOUS_DB = "f26f63e009955b8e516b83772c8210fc01ee0fd1980407eecc6b325fcf9cd202"
PREVIOUS_PIN = "4c3b37b682884a325d96e820289edfdb25a65bd5f11e658481055d8895d20f1b"
PRESERVED = ART / "runs/20261129T013043Z-223a0678125645868893175a83fb527e"
PARENT = ("job-97ba5c377978af09577eab26e688d7ad32d257e7", "6d803b392d9c8c65db6b1d9d10904024c7499c431841971c9a9dbb700f20ec0e")
CHILDREN = {
    "job-ce782a389cf38fc479f0b3641d80fd3c11464d97": "53985870eed3b8439867581900c60828b4f13af5bb3e009e0cbc1a95e5ad6e86",
    "job-d87593777b6316ab16866a76a9af969a63053895": "744bbf08f4dbf13d0c3e15c6d839a7d5bbd65bb3823bf0bfb0b4d1732c32d733",
}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def require(condition, code):
    if not condition:
        raise ContractError(code)


def load(path):
    return json.loads(path.read_bytes())


def claim_path(directory, decision):
    require(decision == DECISION, "P0_F6_DECISION_OUT_OF_SCOPE")
    return safe_path(directory, f"grade-b-{decision}.json")


def claim(path, record):
    """Existence consumes the decision, including empty/truncated crash records."""
    try:
        with path.open("xb") as handle:
            handle.write(json.dumps(record, sort_keys=True).encode() + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as error:
        raise ContractError("P0_F6_DECISION_ALREADY_CONSUMED") from error


def passed_cases(path):
    suite = ET.parse(path).getroot()
    if suite.tag == "testsuites":
        suite = suite.find("testsuite")
    cases = {(t.attrib["classname"], t.attrib["name"]) for t in suite.iter("testcase")}
    require(len(cases) == int(suite.attrib["tests"]) and
            all(int(suite.attrib[k]) == 0 for k in ("failures", "errors", "skipped")), "P0_F6_TEST_RESULT")
    return cases


def integrity(quality_run, targeted):
    baseline = m7_baseline(ROOT)
    before_p0 = len(baseline)
    history = load(PRIOR / "FOLLOWUP_CHANGED_FILES.json")["evidence"]
    p0_history = load(P0 / "P0_CHANGED_FILES.json")["evidence"]
    last = load(PREVIOUS_F6 / "F6_HANDOFF_INDEX.json")["evidence"]
    old = load(PRIOR / "FOLLOWUP_INDEX.json")
    schemas = load(ROOT / "schemas/manifest.json")["records"]
    schema_manifest = load(ART / "RUN_INDEX.json")["baseline"]["active_schema_manifest"]
    for entry in (*history, *p0_history, *last, *schemas, old["main_lock"], schema_manifest):
        require(baseline.setdefault(entry["path"], entry["sha256"]) == entry["sha256"], "P0_F6_CONFLICTING_EVIDENCE")
    require(before_p0 == 295 and len(p0_history) == 83 and len(schemas) == 63 and not check_baseline(ROOT, baseline),
            "P0_F6_IMMUTABLE_EVIDENCE")
    for quality_path in (quality_run, targeted.parent):
        require(quality_path.resolve(strict=True).parent == ART / "runs", "P0_F6_TEST_ARTIFACT_SCOPE")
    old_cases = passed_cases(BASELINE_JUNIT)
    full = passed_cases(quality_run / "pytest.xml")
    focused = passed_cases(targeted)
    gate = load(quality_run / "QUALITY_GATE.json")
    coverage = load(quality_run / "coverage.json")["totals"]["percent_covered"]
    require(len(old_cases) == 425 and old_cases <= full and len(focused) >= 34 and focused <= full
            and gate["exit_code"] == 0 and not gate["targeted"] and coverage >= 80, "P0_F6_REGRESSION_GATE")
    required = {"test_concurrent_claim_is_exclusive", "test_restart_and_duplicate_execution_keep_decision_consumed",
                "test_empty_crash_record_is_also_consumed", "test_previous_decision_is_not_an_execution_identity",
                "test_grade_b_rule_closure_requires_native_operands", "test_grade_b_authority_is_bound_to_source_window_and_current_grant",
                "test_delivery_rechecks_exact_source_bytes", "test_verified_api_lifecycle_strict_export_and_revoke",
                "test_independent_downstream_permission_rehearsal", "test_live_cancellation_seen_by_running_agent"}
    require(required <= {case[1] for case in focused}, "P0_F6_CONTROL_TESTS")
    return dict(baseline_cases=len(old_cases), full_cases=len(full), targeted_cases=len(focused), coverage=coverage,
                threshold=80, historical_hashes=before_p0, prior_p0_evidence=len(p0_history),
                prior_followup_evidence=len(history), prior_f6_evidence=len(last), schema_count=len(schemas),
                quality_run=quality_run.relative_to(ROOT).as_posix(), targeted=targeted.relative_to(ROOT).as_posix())


def active_context(auth, source):
    ctx = context(auth, ms=60_000)
    auth.revoke(ctx, "ingest", "create")
    for operation in ("read", "publish", "consume"):
        auth.grant(ctx, source.source_id.root, operation)
    return ctx


def checkpoint_preflight():
    previous = load(PRESERVED / "P0_HYBRID_CHECK.json")
    root = safe_path(RUNTIME, "m7-175a83fb527e", must_exist=True)
    catalog = SyntheticCatalog(PRESERVED / "fixture")
    source = SourceRef.model_validate_json(json.dumps(previous["snapshot"]["source"]))
    require((source.sha256, source.revision_id.root, source.tenant_id.root) == (SOURCE, REVISION, "synthetic"),
            "P0_F6_SOURCE_SCOPE")
    auth = ControlledAuthorizer()
    ctx = active_context(auth, source)
    native = NativeService(BlobStore(root, auth, catalog), JobStore(root, auth), None)
    native.blobs.read(source, ctx)
    parent = native.jobs.get(ctx, PARENT[0])
    result, rasters = native.read_rasters(ctx, parent)
    require(parent.source == result.source == source and parent.result_sha256 == PARENT[1] and result.route == "HYBRID",
            "P0_F6_PARENT_PIN")
    bundle = load_registry_json((ROOT / "config/ocr.candidates.json").read_bytes()).bundle
    require(all(a.rights_status != "REVOKED" for a in bundle.artifacts), "P0_F6_ARTIFACT_RIGHTS")
    bundle = bundle.model_copy(update={"artifacts": tuple(
        a.model_copy(update={"rights_status": "DEVELOPMENT_ONLY"}) for a in bundle.artifacts)})
    require(bundle_digest(bundle) == REGISTRY, "P0_F6_REGISTRY_PIN")
    coordinator = OcrCoordinator(native, bundle, None, None)
    profile = bundle.numeric_profiles[0]
    installs = {row[0]: row[1] for row in INSTALLATIONS.values()}
    require(all(native.jobs.get(ctx, job_id).result_sha256 == sha for job_id, sha in CHILDREN.items()), "P0_F6_CHILD_PIN")
    # This consumer only constructs candidates; it does not open a grant or run publication.
    records, summary = checkpoint_inputs(native, coordinator, installs, ctx, parent, result, rasters,
                                         tuple(CHILDREN), profile, p0_hybrid=True, authority_issue=None)
    geometry = summary["p0_hybrid"]["geometry"]
    eligibility = summary["p0_hybrid"]["eligibility"]
    require(len(records) == 2 and all(r["status"] == "OK" for r in records) and len(eligibility) == 2
            and all(r["reason"] is None for r in eligibility) and len(geometry) == 2
            and summary["support_sets"] == previous["support_sets"], "P0_F6_CANDIDATE_PIN")
    _, rows, issues = map_pages(result, profile, hybrid_slots={}, hybrid_native=True)
    candidates = list(grade_b_rows(summary, rows, profile))
    require(len(rows) == 8 and all(r["clean"] for r in rows) and not issues and len(candidates) == 2,
            "P0_F6_CLEAN_NATIVE_OPERANDS")
    require(not any(grant[-1] == "grade-b-eligibility" for grant in auth.grants), "P0_F6_PREFLIGHT_GRANT")
    info = dict(runtime=str(root), parent=dict(zip(("job", "sha256"), PARENT)), children=CHILDREN,
                candidate_pins=[fingerprint(s) for s in summary["support_sets"]], native_operands=len(rows),
                typed_checkpoint_consumer="PASS", grade_b_windows=0, publication_attempts=0)
    return native, coordinator, ctx, parent, profile, installs, info


def select_path():
    """Verify historical metadata and bytes without opening, copying or authorizing the DB."""
    previous = load(PREVIOUS_F6 / "F6_OUTCOME.json")
    meta = load(PREVIOUS_F6 / "F6_COMMIT_METADATA.json")
    old_claim = load(ART / f"grade-b-{PREVIOUS_DECISION}.json")
    path = safe_path(ROOT, previous["cleanup"]["database"], must_exist=True)
    require(digest(read_bounded(path, 4_000_000, expected_root=ROOT)) == PREVIOUS_DB == meta["db_sha256"]
            and meta["snapshot_pin"] == PREVIOUS_PIN and meta["decision_sha256"] == PREVIOUS_DECISION
            and old_claim["state"] == "CONSUMED" and previous["negative_controls"]["snapshot"] == "OCR_GRADE_AUTHORITY_REVOKED",
            "P0_F6_HISTORICAL_PIN")
    return dict(selected="B", historical_pin=PREVIOUS_PIN, historical_database_sha256=PREVIOUS_DB,
                historical_decision=PREVIOUS_DECISION, path_a="BLOCKED",
                reason="FinancialStore.pinned requires the matching stored Grade B window and its current grant. "
                "The matching historical decision is consumed and revoked. A new source grant or a copy cannot satisfy it.")


def requests_for_periods():
    requests = {}
    for year in (2025, 2024):
        period = FlowPeriod(start=date(year, 1, 1), end=date(year, 12, 31), period_type="other", fiscal_year=year)
        selection = Selection(entity="Example", scope="separate", periods=(period,), cutoff=date(2026, 3, 1))
        req = AgentRequest(question="gross margin", selection=selection, mode="Useful")
        task, target = next(intent(req.question))
        needed = requirements(task, target, selection)
        require(task == "compute_ratios" and {r.concept for r in needed} == {"Gross", "Revenue"}, "P0_F6_OUTPUT_PLAN")
        requests[year] = (req, needed)
    return requests


def expect_denied(operation, code):
    try:
        operation()
    except ContractError as error:
        if error.code == code:
            return error.code
        raise
    raise ContractError("P0_F6_NEGATIVE_ACCESS_ALLOWED")


def inspect_snapshot(store, ctx, ref):
    """Broker review is limited to this synthetic snapshot inspection."""
    require(ref.source.tenant_id.root == ctx.tenant_id.root == "synthetic", "P0_F6_REVIEW_SCOPE")
    auth = store.native.blobs.authorizer
    resource = ref.source.source_id.root
    require(not auth.authorize(ctx, resource, "review").allowed, "P0_F6_UNSCOPED_REVIEW")
    auth.grant(ctx, resource, "review")
    try:
        return store.inspect(ctx, ref)
    finally:
        auth.revoke(ctx, resource, "review")


def exercise_outputs(store, ctx, ref, requests, checks, report, *, scope=None):
    body = store.read(ctx, ref)
    evidence = inspect_snapshot(store, ctx, ref)
    require(not store.native.blobs.authorizer.authorize(ctx, ref.source.source_id.root, "review").allowed,
            "P0_F6_REVIEW_LEAK")
    candidates = {c["id"]: c["support"]["path"] for c in evidence["candidates"] if c["support"]}
    kinds = [candidates[f["candidate_id"]] for f in body["facts"]]
    rules = [r for r in evidence["rules"] if r["rule"] in ("B004.revenue", "B004.gross")]
    report.update(snapshot=ref.model_dump(mode="json"), status=body["status"], rules=rules,
                  facts={kind: kinds.count(kind) for kind in ("native", "ocr")}, blocked=body["blocked"], scoped_inspection=True)
    if scope is not None:
        require(report["facts"] == scope and
                {(r["rule"],r["column"],r["outcome"]) for r in rules} == {
                    (rule,column,"PASS") for rule in ("B004.revenue","B004.gross") for column in ("Current","Comparative")},
                "P0_F6_MANDATORY_CLOSURE")
    index = EvidenceIndex(store)
    checks["retrieval"] = lambda: index.search(ctx, [ref])
    report["outbox_applied"] = index.apply(ctx, ref)
    hits = index.search(ctx, [ref], limit=64)
    gross = [h for h in hits if h["concept"] == "Gross"]
    report["retrieval"] = {"facts": len(hits), "gross_facts": len(gross),
                           "ocr_gross_facts": sum(candidates[h["id"]] == "ocr" for h in gross)}
    require(report["outbox_applied"] and len(hits)==len(body["facts"]) and len(gross)==len(requests), "P0_F6_RETRIEVAL")
    if scope is not None:
        require(report["retrieval"]["ocr_gross_facts"] == scope["ocr"] and
                {h["period"]["fiscal_year"] for h in gross} == set(requests) and
                all(h["grade"] == "B" and h["region"]["page"]["source"] == ref.source.model_dump(mode="json") for h in gross),
                "P0_F6_OCR_RETRIEVAL")
    release = Availability(snapshot=ref, published=date(2026, 1, 2), ingested=date(2026, 1, 2),
                           effective=date(2025, 12, 31), evidence="p0-f6-single-cycle")
    agent = LocalAgent(store, index, [release])
    report["period_outputs"] = {}
    for year, (request, needed) in requests.items():
        selected = request.selection
        record = report["period_outputs"][year] = {}
        manifest = agent.registry.pin(ctx, selected, [release], needed)
        record["kernel"] = kernel = calculate(manifest, store.profile, "gross_margin", selected.periods[0])
        delivery, trace = agent.execute(ctx, request)
        artifact = json.loads(delivery.artifact)
        checks[f"receipt_{year}"] = lambda receipt=delivery.receipt, selection=selected: agent.verifier.deliver(ctx, receipt, selection)
        record.update(agent=artifact, trace=trace, receipt=delivery.receipt, artifact_sha256=digest(delivery.artifact), exact_delivery=False)
        require(checks[f"receipt_{year}"]() == delivery, "P0_F6_EXACT_DELIVERY")
        record["exact_delivery"] = True
        if kernel["status"] != "AVAILABLE":
            require(artifact["status"] == "ABSTAIN" and not any(o.get("claim") for o in artifact["outcomes"]),
                    "P0_F6_UNSUPPORTED_AGENT_CLAIM")
            continue
        require(artifact["status"] in ("ANSWER", "CAVEATS") and len(artifact["outcomes"]) == 1, "P0_F6_AGENT_OUTPUT")
        outcome = artifact["outcomes"][0]
        claim_data = outcome["claim"]
        expected = [(i["pin"],i["fact"],i["support"],i["region"]) for i in kernel["inputs"]]
        citations = [(i["snapshot"],i["fact"],i["support"],i["region"]) for i in outcome["citations"]]
        require(claim_data["calculation"] == kernel["sha256"] and claim_data["value"] == kernel["value"]
                and len(expected) == len(citations) and all(c in expected for c in citations)
                and all(c in citations for c in expected), "P0_F6_CITATION_LINEAGE")
        record["lineage_verified"] = True


def run_claimed(path, run, decision, prepared, requests, report):
    native, coordinator, ctx, parent, profile, installs, info = prepared
    auth = native.blobs.authorizer
    source = parent.source
    claim(path, dict(decision_sha256=decision, selected_path="B", workload=WORKLOAD, policy=POLICY_ID, source=source.model_dump(mode="json"),
                     parent=dict(zip(("job", "sha256"), PARENT)), children=CHILDREN,
                     candidate_pins=info["candidate_pins"], registry_sha256=REGISTRY, installations=INSTALLATIONS,
                     execution=run.name, principal=ctx.principal_id.root, claimed_at=stamp(), state="CONSUMED"))
    report.update(claimed=True, publication_attempts=0, effective_at=None, expires_at=None, revoked_at=None)
    scratch = safe_path(ROOT, f"cache/test-temp/f6-{uuid.uuid4().hex}")
    checks = {}
    grant = None
    try:
        scratch.mkdir()
        now = int(time.monotonic() * 1000)
        utc = int(time.time())
        grant = GradeBWindow(source.source_id.root, parent.job_id, tuple(sorted(CHILDREN)), now, now + 45_000,
                             utc, utc + 45, decision)
        store = FinancialStore(scratch, native, profile, coordinator=coordinator, installations=installs, grade_b=grant)
        require(grant.expires_ms < ctx.deadline.monotonic_ms, "P0_F6_EXECUTION_DEADLINE")
        window = grant.evidence()
        report["expires_at"] = window["expires_utc"]
        save(run, "F6_WINDOW.json", window | {"resource": grant.resource, "execution": run.name, "prepared_at": stamp()})
        auth.grant(ctx, grant.resource, "grade-b-eligibility")
        report.update(window_opened=True, effective_at=stamp())
        grant.check(ctx, source, auth, now_ms=int(time.monotonic() * 1000))
        report["publication_attempts"] = 1
        request_key = f"f6-{decision}"
        ref = store.publish(ctx, parent.job_id, 0, request_key, ocr_jobs=tuple(CHILDREN))
        report["publication"] = "COMMITTED"
        checks["snapshot"] = lambda: store.read(ctx, ref)
        # This broker has no ack of its own. The index applies and acks under its existing consumer identity.
        checks["pending_outbox"] = lambda: store.pending(ctx, source)
        require(store.pending(ctx, source) == (ref,), "P0_F6_OUTBOX_PIN")
        exercise_outputs(store, ctx, ref, requests, checks, report, scope={"native":8,"ocr":2})
        require(all(record["kernel"]["status"] == "AVAILABLE" and record.get("lineage_verified")
                    for record in report["period_outputs"].values()), "P0_F6_KERNEL_UNAVAILABLE")
        report["downstream_verified"] = True
    finally:
        if grant is not None:
            auth.revoke(ctx, grant.resource, "grade-b-eligibility")
            if report.get("window_opened"):
                report["revoked_at"] = stamp()
        negatives = report["negative_controls"] = {}
        for name, access in checks.items():
            try:
                negatives[name] = expect_denied(access, "OCR_GRADE_AUTHORITY_REVOKED")
            except Exception as error:
                negatives[name] = f"FAIL: {type(error).__name__}: {error}"
        database = scratch / "financial.sqlite3"
        if report.get("downstream_verified"):
            # The existing intent branch must deny before any write. First prove that it will hit the exact existing row.
            try:
                with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
                    replay_row = db.execute("SELECT rev,pin FROM revisions WHERE request=?", (request_key,)).fetchone()
                require(replay_row == (1,ref.sha256), "P0_F6_REPLAY_PIN")
                report["idempotent_replay_probes"] = 1
                negatives["idempotent_replay"] = expect_denied(
                    lambda: store.publish(ctx, parent.job_id,0,request_key,ocr_jobs=tuple(CHILDREN)), "OCR_GRADE_AUTHORITY_REVOKED")
                negatives["expired_grant"] = expect_denied(
                    lambda: grant.check(ctx,source,auth,now_ms=grant.expires_ms),"OCR_GRADE_AUTHORITY_EXPIRED")
            except Exception as error:
                negatives["replay_or_expiry_error"] = f"FAIL: {type(error).__name__}: {error}"
        for operation in ("read", "publish", "consume"):
            auth.revoke(ctx, source.source_id.root, operation)
        report["cleanup"] = {"grade_b_grants_remaining": sum(g[-1] == "grade-b-eligibility" for g in auth.grants),
                             "review_grants_remaining": sum(g[-1] == "review" for g in auth.grants),
                             "source_grants_remaining": sum(g[2] == source.source_id.root for g in auth.grants),
                             "ocr_inference_started": False, "checkpoint_store_read_only": True}
        if database.exists():
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                report["cleanup"]["database_rows"] = {name: db.execute("SELECT COUNT(*) FROM " + name).fetchone()[0]
                    for name in ("revisions", "outbox", "acknowledgments", "evidence_projection", "agent_verified_receipts") if name in tables}
            report["cleanup"]["database"] = database.relative_to(ROOT).as_posix()
            report["cleanup"]["database_sha256"] = digest(database.read_bytes())
            report["cleanup"]["sqlite_handles_closed"] = True
    required_negatives = {name:"OCR_GRADE_AUTHORITY_REVOKED" for name in (*checks,"idempotent_replay")}
    required_negatives["expired_grant"] = "OCR_GRADE_AUTHORITY_EXPIRED"
    require(len(checks) == 5 and negatives == required_negatives,"P0_F6_REVOKE_EVIDENCE")
    require(report["cleanup"]["database_rows"] == dict(revisions=1,outbox=1,acknowledgments=1,evidence_projection=10,
            agent_verified_receipts=2), "P0_F6_DOWNSTREAM_ROWS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "execute"))
    parser.add_argument("--decision-file", type=Path, required=True)
    parser.add_argument("--quality-run", type=Path, required=True)
    parser.add_argument("--targeted-junit", type=Path, required=True)
    args = parser.parse_args()
    run = new_run(ROOT, "m7")
    report = dict(mode=args.mode, execution=run.name, command=[sys.executable, *sys.argv], started_at=stamp(),
                  claimed=False, publication="NOT_RUN", publication_attempts=0)
    path = None
    try:
        decision = digest(read_bounded(args.decision_file, 16_000))
        path = claim_path(ART, decision)
        require(load(ART / f"grade-b-{OWNER_DECISION}.json")["status"] == "CONSUMED_NO_COMMIT", "P0_F6_PRIOR_DECISION")
        report["regression"] = integrity(args.quality_run.resolve(), args.targeted_junit.resolve())
        report["path_selection"] = select_path()
        prepared = checkpoint_preflight()
        report["checkpoints"] = prepared[-1]
        requests = requests_for_periods()
        ctx, source, auth = prepared[2], prepared[3].source, prepared[0].blobs.authorizer
        for operation in ("read", "publish", "consume"):
            require_current_authorization(ctx, source.source_id.root, operation, auth)
        require(not auth.authorize(ctx,source.source_id.root,"review").allowed,"P0_F6_UNSCOPED_REVIEW")
        report["permissions"] = dict(read="canonical/retrieval/kernel/verifier/delivery", publish="one broker transaction",
                                     consume="projection acknowledgment", review="temporary inside broker inspect only")
        require(not path.exists(), "P0_F6_DECISION_ALREADY_CONSUMED")
        report["preflight"] = "PASS"
        save(run, "F6_PREFLIGHT.json", report)
        if args.mode == "execute":
            run_claimed(path, run, decision, prepared, requests, report)
        report["completed_at"] = stamp()
    except BaseException as error:
        report.update(failed_at=stamp(), error=f"{type(error).__name__}: {error}")
        if not report.get("preflight"):
            report["preflight"] = "BLOCKED"
        if report["publication_attempts"] and report["publication"] == "NOT_RUN":
            revisions = report.get("cleanup", {}).get("database_rows", {}).get("revisions")
            report["publication"] = {0: "FAILED_NO_COMMIT", 1: "COMMIT_OBSERVED"}.get(revisions, "OUTCOME_UNKNOWN")
    finally:
        if path is not None:
            report["decision_marker_present"] = path.exists()
        save(run, "F6_OUTCOME.json", report)
        print(run.relative_to(ROOT), report.get("preflight"), report["publication"], report.get("error", ""))
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
