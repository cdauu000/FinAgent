"""Single-source, explicit-revision SQLite publication for controlled development."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .b01_evidence import B01_TEMPLATE, B003_DEPENDENCIES, B003_ROWS
from .contracts.base import ContractError
from .contracts.execution import require_current_authorization
from .contracts.ocr import EvidenceSupportSet, HumanEvidence, candidate_digest
from .contracts.publication import PublicDevSnapshotRef, SnapshotRef
from .financial_inputs import checkpoint_inputs, grade_b_rows, reported_rows
from .financial_validation import evaluate, evaluate_reported
from .local_store import ControlledAuthorizer, safe_path
from .public_development import AS_REPORTED, AsReportedApproval, CheckpointFixtureApproval, FinancialApproval, ReportedFlowApproval, VERIFIED_JSON, require_profile
from .registry import bundle_digest
from .statements import (EQUATIONS, INDIRECT_ROWS, INDIRECT_TEMPLATE_ROWS, LAYOUT, POLICY, ROWS, TEMPLATE,
                         fingerprint, map_pages, note_evidence, review_notes)

DDL = """
CREATE TABLE IF NOT EXISTS revisions (
 source TEXT NOT NULL, rev INTEGER NOT NULL CHECK(rev>0), pin TEXT NOT NULL UNIQUE,
 intent TEXT NOT NULL, request TEXT NOT NULL, body TEXT NOT NULL, evidence TEXT NOT NULL,
 removed INTEGER NOT NULL CHECK(removed IN (0,1)),
 PRIMARY KEY(source,rev), UNIQUE(source,request));
CREATE TABLE IF NOT EXISTS outbox (pin TEXT PRIMARY KEY REFERENCES revisions(pin));
CREATE TABLE IF NOT EXISTS acknowledgments (
 pin TEXT NOT NULL REFERENCES outbox(pin), consumer TEXT NOT NULL, PRIMARY KEY(pin,consumer));
"""


class FinancialStore:
    def __init__(self, directory, native, profile, *, coordinator=None, installations=None, p0_hybrid=False, grade_b=None,
                 checkpoint_fixture=None, as_reported=None, execution=None):
        self.public_development = native.blobs.catalog.public_development
        if self.public_development is not None:
            self.public_development.require_root(directory)
            if coordinator is not None or installations or p0_hybrid or grade_b is not None:
                raise ContractError("PUBLIC_DEVELOPMENT_OCR_DISABLED")
        self.checkpoint_fixture=checkpoint_fixture
        if checkpoint_fixture is not None:
            if (not isinstance(checkpoint_fixture,CheckpointFixtureApproval) or self.public_development is not None
                    or grade_b is not None or p0_hybrid or coordinator is None or coordinator.native is not native
                    or bundle_digest(coordinator.registry)!=checkpoint_fixture.registry_sha256):
                raise ContractError("PUBLIC_CHECKPOINT_FIXTURE_SCOPE")
        self.as_reported=as_reported
        self.native, self.profile = native, profile
        if as_reported is not None:
            if (not isinstance(as_reported,AsReportedApproval) or execution is None or self.public_development is not None
                    or checkpoint_fixture is not None or grade_b is not None or p0_hybrid or coordinator is None
                    or coordinator.native is not native or bundle_digest(coordinator.registry)!=as_reported.registry_sha256
                    or coordinator.registry.numeric_profile(profile.profile_id)!=profile
                    or not as_reported.accepts_numeric_profile(profile) or not self.financial_ready()):
                raise ContractError("AS_REPORTED_POLICY_SCOPE")
            if as_reported.source.tenant_id.root!="synthetic" and isinstance(native.blobs.authorizer,ControlledAuthorizer):
                raise ContractError("AS_REPORTED_OWNER_AUTHORITY_REQUIRED")
            as_reported.require(execution,as_reported.source,"publish" if as_reported.jobs else "execute",native.blobs.authorizer)
        policy=self.public_development or checkpoint_fixture or as_reported
        self.policy_pin = fingerprint(policy.model_dump(mode="json")) if policy else None
        root = Path(__file__).resolve().parents[2]
        if as_reported is not None:
            if (Path(directory).absolute()!=as_reported.root or not as_reported.root.is_dir()
                    or as_reported.root!=as_reported.root.resolve(strict=True)):
                raise ContractError("FINANCIAL_STORAGE_SCOPE")
            root=as_reported.root
            self.path=safe_path(root,"as-reported.sqlite3")
        else:
            relative = Path(directory).absolute().relative_to(root)
            if relative.parts[:2] != ("cache","test-temp"):
                raise ContractError("FINANCIAL_STORAGE_SCOPE")
            filename="public-dev-financial.sqlite3" if checkpoint_fixture else "financial.sqlite3"
            self.path = safe_path(root,(relative/filename).as_posix())
        self.directory_root = root
        self.coordinator, self.installations = coordinator, dict(installations or {})
        self.p0_hybrid = p0_hybrid or grade_b is not None
        self.grade_b = grade_b
        with closing(self.connect()) as db:
            db.executescript(DDL)

    def connect(self):
        if self.public_development is not None:
            self.public_development.require_root(self.path.parent)
        for suffix in ("","-journal","-wal","-shm"):
            safe_path(self.directory_root,self.path.relative_to(self.directory_root).as_posix()+suffix)
        db = sqlite3.connect(self.path, timeout=3.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA journal_mode=PERSIST")
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    def bind_reported_checkpoints(self,ctx,approval):
        before=self.as_reported
        if (before is None or before.jobs or len(approval.jobs)<2
                or before.model_copy(update={"jobs":approval.jobs})!=approval):
            raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
        approval.require(ctx,approval.source,"publish",self.native.blobs.authorizer)
        approval.require(ctx,approval.source,"consume",self.native.blobs.authorizer)
        for job in approval.jobs:
            dispatch,_=self.coordinator.read_checkpoint(ctx,job,fresh=True)
            if dispatch.parent_job_id!=approval.parent_id or dispatch.task.source!=approval.source:
                raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM revisions LIMIT 1").fetchone() or self.as_reported!=before:
                raise ContractError("STALE_FINANCIAL_REVISION")
            self.as_reported=approval
            self.policy_pin=fingerprint(approval.model_dump(mode="json"))

    def authorize(self,ctx,source,operation):
        if self.as_reported is not None:
            if bundle_digest(self.coordinator.registry)!=self.as_reported.registry_sha256:
                raise ContractError("AS_REPORTED_POLICY_SCOPE")
            self.as_reported.require(ctx,source,operation,self.native.blobs.authorizer)
            return
        policy = require_profile(self.public_development,ctx)
        if policy is not None:
            policy.require(ctx,operation,source)
            policy.require(ctx,"read",source)
        elif (ctx.tenant_id!=source.tenant_id or ctx.tenant_id.root!="synthetic"
                or ctx.semantic_policy.root!=POLICY or ctx.deadline.monotonic_ms<=int(time.monotonic()*1000)):
            raise ContractError("FINANCIAL_AUTH_SCOPE")
        for permission in {"read",operation}:
            require_current_authorization(ctx,source.source_id.root,permission,self.native.blobs.authorizer)
        if self.checkpoint_fixture is not None:
            if bundle_digest(self.coordinator.registry)!=self.checkpoint_fixture.registry_sha256:
                raise ContractError("PUBLIC_CHECKPOINT_FIXTURE_SCOPE")
            self.checkpoint_fixture.require(ctx,source,self.native.blobs.authorizer)

    def authorize_output(self,ctx,operation,*,sink=VERIFIED_JSON):
        if self.as_reported is not None:
            if sink!=VERIFIED_JSON:
                raise ContractError("PUBLIC_DEVELOPMENT_SINK_DENIED")
            self.authorize(ctx,self.as_reported.source,operation)
            return
        policy = require_profile(self.public_development,ctx)
        if policy is not None:
            self.authorize(ctx,policy.source,"read")
            policy.authorize(ctx,self.native.blobs.authorizer,operation,sink=sink)

    def financial_ready(self):
        policy=self.public_development or self.checkpoint_fixture or self.as_reported
        if policy is None:
            return True
        from .financial_kernel import DEFINITIONS_SHA256
        if isinstance(policy,ReportedFlowApproval):
            from .b01_evidence import FLOW_ROWS
            from .flow_policy import FLOW_NUMERIC_PROFILE, RULES, policy_manifest

            if self.profile!=FLOW_NUMERIC_PROFILE or policy.policy_sha256!=policy_manifest(self.profile)["policy_sha256"]:
                return False
            layout,rules=FLOW_ROWS["B02"],tuple(r for r in RULES if r[1]=="B02")
        else:
            layout,rules=([B01_TEMPLATE,B003_ROWS],B003_DEPENDENCIES) if self.as_reported is not None else ([LAYOUT,ROWS],EQUATIONS)
        return policy.financial == FinancialApproval(
            template=fingerprint(layout),rules=fingerprint(rules),
            numeric_profile=fingerprint(self.profile.model_dump(mode="json")),definitions=DEFINITIONS_SHA256)

    @staticmethod
    def head(db,source):
        return db.execute("SELECT * FROM revisions WHERE source=? ORDER BY rev DESC LIMIT 1",
                          (source.source_id.root,)).fetchone()

    @staticmethod
    def ref(source,rev,pin):
        return SnapshotRef(namespace="controlled-synthetic-m3",source=source,revision=rev,sha256=pin)

    def snapshot_ref(self,source,rev,pin):
        if self.checkpoint_fixture is not None or self.as_reported is not None:
            return PublicDevSnapshotRef(namespace="public-development-m3",source=source,revision=rev,sha256=pin)
        return self.ref(source,rev,pin)

    def publish(self,ctx,parent_id,expected_revision,request,*,ocr_jobs=(),review=None,tombstone=False,commit_guard=None,
                complete_ocr=False):
        parent = self.native.jobs.get(ctx,parent_id)
        source = parent.source
        operation = "review" if review is not None else "tombstone" if tombstone else "publish"
        self.authorize(ctx,source,operation)
        fixture=self.checkpoint_fixture
        reported=self.as_reported
        if self.public_development is not None:
            if ocr_jobs:
                raise ContractError("PUBLIC_DEVELOPMENT_OCR_DISABLED")
            if review is not None:
                raise ContractError("PUBLIC_DEVELOPMENT_REVIEW_DISABLED")
            if not self.financial_ready():
                raise ContractError("POLICY_UNAPPROVED")
        if (type(expected_revision)!=int or expected_revision<0 or type(request)!=str or not 1<=len(request)<=128
                or type(tombstone)!=bool or type(ocr_jobs) not in (list,tuple)
                or len(ocr_jobs)>(4 if reported and reported.source.tenant_id.root!="synthetic" else 2)
                or any(type(job) is not str for job in ocr_jobs)):
            raise ContractError("INVALID_PUBLICATION_REQUEST")
        if fixture is not None and (not self.financial_ready() or fixture.parent_id!=parent_id
                or tuple(sorted(ocr_jobs))!=tuple(sorted(fixture.jobs)) or review is not None or tombstone or complete_ocr):
            raise ContractError("PUBLIC_CHECKPOINT_FIXTURE_SCOPE")
        if reported is not None and (not self.financial_ready() or reported.parent_id!=parent_id
                or tuple(sorted(ocr_jobs))!=tuple(sorted(reported.jobs)) or review is not None or tombstone or complete_ocr):
            raise ContractError("AS_REPORTED_CHECKPOINT_SCOPE")
        if tombstone and (review is not None or ocr_jobs or expected_revision==0):
            raise ContractError("INVALID_TOMBSTONE")
        intent = fingerprint([parent_id,expected_revision,operation,sorted(ocr_jobs),review,ctx.principal_id.root])
        with self.transaction() as db:
            self.authorize(ctx,source,operation)
            head = self.head(db,source)
            previous = db.execute("SELECT * FROM revisions WHERE source=? AND request=?",
                                  (source.source_id.root,request)).fetchone()
            if head and head["removed"] and not (previous and previous["removed"] and previous["intent"]==intent):
                raise ContractError("SOURCE_TOMBSTONED")
            if previous:
                if previous["intent"]!=intent:
                    raise ContractError("IDEMPOTENCY_CONFLICT")
                previous_body=json.loads(previous["body"])
                if fingerprint(previous_body)!=previous["pin"] or previous_body.get("public_development")!=self.policy_pin:
                    raise ContractError("SNAPSHOT_INTEGRITY")
                if "grade_b" in previous_body:
                    self.check_grade_b(ctx,source,previous_body["grade_b"])
                if fixture:
                    for job in fixture.jobs:
                        self.coordinator.read_checkpoint(ctx,job,fresh=True)
                if reported:
                    for job in reported.jobs:
                        self.coordinator.read_checkpoint(ctx,job,fresh=True)
                return self.snapshot_ref(source,previous["rev"],previous["pin"])
            if expected_revision!=(head["rev"] if head else 0):
                raise ContractError("STALE_FINANCIAL_REVISION")
            if parent.stage!="NATIVE" or not parent.attempt:
                raise ContractError("FINANCIAL_NATIVE_REQUIRED")
            self.native.blobs.read(source,ctx)
            result,rasters = self.native.read_rasters(ctx,parent)
            if self.public_development is not None and (result.route!=self.public_development.route or result.ocr_requirements):
                raise ContractError("PUBLIC_DEVELOPMENT_NATIVE_REQUIRED")
            if any(h.attempt!=parent.attempt for h in result.ocr_requirements) or result.source!=source:
                raise ContractError("FINANCIAL_PARENT_IDENTITY")
            evidence = {"native_job":parent_id,"native_sha256":parent.result_sha256,"rasters":[p.raster.sha256 for p in result.pages]}
            if head and not tombstone:
                # Every revision must preserve the actual OCR inputs of its predecessor.
                old = json.loads(head["evidence"])
                old_body=json.loads(head["body"])
                if (fingerprint(old_body)!=head["pin"] or old_body.get("public_development")!=self.policy_pin
                        or fingerprint(old)!=old_body["evidence_sha256"]
                        or old["native_job"]!=parent_id):
                    raise ContractError("FINANCIAL_REVISION_CONFLICT")
                if not set(ocr_jobs).issuperset(o["job"] for o in old.get("ocr",())):
                    raise ContractError("FINANCIAL_EVIDENCE_REMOVAL")
            grade_issue="OCR_GRADE_AUTHORITY_MISSING"
            if self.grade_b is not None:
                try:
                    self.check_grade_b(ctx,source,self.grade_b.evidence())
                    if self.grade_b.parent_id!=parent.job_id or self.grade_b.jobs!=tuple(sorted(ocr_jobs)):
                        raise ContractError("OCR_GRADE_CHECKPOINT_SCOPE")
                    grade_issue=None
                except ContractError as error:
                    grade_issue=error.code
            ocr,ocr_summary = checkpoint_inputs(self.native,self.coordinator,self.installations,ctx,parent,result,rasters,ocr_jobs,
                                               self.profile,p0_hybrid=self.p0_hybrid,authority_issue=grade_issue,
                                               fresh=complete_ocr or fixture is not None or reported is not None,
                                               checkpoint_b01=fixture is not None,reported=reported)
            if complete_ocr:
                eligibility=ocr_summary.get("p0_hybrid",{}).get("eligibility",())
                if grade_issue is not None or len(eligibility)!=2 or any(e["reason"] is not None for e in eligibility):
                    raise ContractError("OCR_RECOVERY_EVIDENCE_INCOMPLETE")
            eligibility=ocr_summary.get("checkpoint_b01" if fixture else "p0_hybrid",{}).get("eligibility",())
            if fixture:
                approved={proof["candidate"]["candidate_id"] for proof in ocr_summary.get("support_sets",())
                          if proof["candidate"]["binding"]["column_id"] in fixture.columns}
                eligibility=[entry for entry in eligibility if entry["candidate"] in approved]
            eligible=any(e["reason"] is None for e in eligibility)
            if fixture and (len(eligibility)!=len(fixture.columns) or any(e["reason"] is not None for e in eligibility)):
                raise ContractError("OCR_RECOVERY_EVIDENCE_INCOMPLETE")
            narrative_pages,section_notes=review_notes(result.pages) if reported is None else ((),[])
            if reported:
                obs,rows,ocr_proofs=reported_rows(ocr_summary,reported,self.coordinator.registry,self.profile)
                issues=[]
            else:
                obs,rows,issues = map_pages(result,self.profile,hybrid_slots={} if eligible else None,hybrid_native=eligible,
                    checkpoint_b01=fixture is not None,narrative_pages=narrative_pages,
                    indirect_cash_flow=self.policy_pin is None and not self.p0_hybrid and source.tenant_id.root=="synthetic")
                ocr_proofs=set()
                for observation,candidate in grade_b_rows(ocr_summary,rows,self.profile,checkpoint_b01=fixture is not None):
                    if fixture and candidate["column"] not in fixture.columns:
                        continue
                    obs.append(observation)
                    rows.append(candidate)
                    ocr_proofs.add(fingerprint(candidate["support"]))
            issues.extend(dict(reason=r["disposition"],checkpoint=r["checkpoint"]) for r in ocr)
            evidence["ocr_support"]=ocr_summary
            human_ref=None
            ocr_review=False
            if review is not None:
                keys={"candidate","binding","region","reason"}
                if not head or set(review) not in (keys,keys|{"confirmed_number"}) or not isinstance(review["reason"],str) or not 1<=len(review["reason"].strip())<=512:
                    raise ContractError("INVALID_REVIEW")
                row = next((r for r in rows if r["id"]==review["candidate"]),None)
                observed = next((o for o in obs if o["span_id"]==review["candidate"]),None)
                if row is None:
                    matching=[s for s in ocr_summary.get("support_sets",()) if s["candidate"]["candidate_id"]==review["candidate"]]
                    if (len(matching)!=1 or matching[0] not in old["ocr_support"].get("support_sets",())
                            or review["region"]!=matching[0]["candidate"]["region"]
                            or review["binding"]!=fingerprint(matching[0]["candidate"]["binding"])
                            or "confirmed_number" in review):
                        raise ContractError("REVIEW_SOURCE_BINDING")
                    ocr_review=True
                elif (not observed or review["binding"]!=fingerprint(row["context"]) or
                        review["region"]!=observed["region"] or not any(r["id"]==row["id"] and r["context"]==row["context"]
                            and r["token"]==row["token"] for r in old["candidates"])):
                    raise ContractError("REVIEW_SOURCE_BINDING")
                if "confirmed_number" in review:
                    if row["support"] and row["support"]["path"]=="ocr":
                        raise ContractError("REVIEW_SOURCE_BINDING")
                    self.authorize(ctx,source,"synthetic-human-confirm")
                    if (ctx.principal_id.root==old_body["publisher"] or not row["support"] or
                            review["confirmed_number"]!=row["token"]["number"]):
                        raise ContractError("HUMAN_CONFIRMATION_MISMATCH")
                    native_proof=EvidenceSupportSet.model_validate_json(json.dumps(row["support"]))
                    candidate=native_proof.candidate
                    human_ref="review-"+fingerprint([intent,expected_revision])
                    human=HumanEvidence(review_ref=human_ref,reviewer_id=ctx.principal_id,expected_revision=source.revision_id,
                        reason_ref="reason-"+fingerprint(review["reason"]),region=candidate.region,candidate_sha256=candidate_digest(candidate))
                    row["support"]=EvidenceSupportSet(candidate=candidate,path="human",native_evidence=(),
                                                      human_evidence=human,supports=()).model_dump(mode="json")
            if fixture:
                rows=[row for row in rows if row["statement"]=="B01" and row["column"] in fixture.columns]
            evaluation = (evaluate_reported(obs,rows,self.profile,ocr_proofs=ocr_proofs,approval=reported,
                              registry=self.coordinator.registry) if reported else
                          evaluate(obs,rows,issues,self.profile,human_ref=human_ref,ocr_proofs=ocr_proofs))
            if isinstance(reported,ReportedFlowApproval) and reported.symbol_item is not None and (
                    len(evaluation["facts"])!=len(reported.cells) or len(evaluation["rules"])!=2
                    or any(check["outcome"]!="PASS" for check in evaluation["rules"])):
                raise ContractError("AS_REPORTED_SYMBOL_ADMISSION_INCOMPLETE")
            if fixture:
                checks=[rule for rule in evaluation["rules"] if rule["rule"].startswith("B003.")
                        and rule["column"] in fixture.columns]
                if (len(ocr_proofs)!=len(fixture.columns) or len(checks)!=3*len(fixture.columns)
                        or any(rule["outcome"]!="PASS" for rule in checks)):
                    raise ContractError("OCR_RECOVERY_DEPENDENCY_INCOMPLETE")
            if complete_ocr:
                scoped_facts={(f["concept"],f["column"]) for f in evaluation["facts"]}
                required={(concept,column) for concept in ("Gross","Sales","Returns","Revenue","Cost")
                          for column in ("Current","Comparative")}
                checks={(r["rule"],r["column"]) for r in evaluation["rules"] if r["outcome"]=="PASS"}
                required_checks={(rule,column) for rule in ("B004.revenue","B004.gross") for column in ("Current","Comparative")}
                if scoped_facts!=required or not required_checks<=checks or len(ocr_proofs)!=2:
                    raise ContractError("OCR_RECOVERY_DEPENDENCY_INCOMPLETE")
            evidence.update(observations=obs,candidates=rows,ocr=ocr,issues=evaluation["issues"],
                            repairs=evaluation["repairs"],rules=evaluation["rules"])
            notes = [note for page in result.pages for note in note_evidence(page)]+section_notes
            if notes:
                evidence["narrative"] = notes
            if review is not None:
                admitted = not ocr_review and any(f["candidate_id"]==row["id"] for f in evaluation["facts"])
                evidence["review"] = dict(review, reviewer=ctx.principal_id.root, expected_revision=expected_revision,
                    source_revision=source.revision_id.root,outcome="CONFIRMED_BY_REVALIDATION" if admitted else "BLOCK_RETAINED")
            rev = expected_revision+1
            namespace=self.snapshot_ref(source,rev,"0"*64).namespace
            for fact in evaluation["facts"]:
                fact["namespace"]=namespace
            has_indirect=any(row["statement"]=="B03" and row["concept"] in INDIRECT_ROWS for row in rows)
            template_rows=INDIRECT_TEMPLATE_ROWS if has_indirect else ROWS
            body = dict(namespace=namespace,source=source.model_dump(mode="json"),revision=rev,
                        previous=head["pin"] if head else None,selection="explicit-revision",policy=POLICY,template=TEMPLATE,
                        publisher=ctx.principal_id.root,
                        template_sha256=fingerprint([LAYOUT,template_rows]),rules_sha256=fingerprint(EQUATIONS),
                        numeric_profile_sha256=fingerprint(self.profile.model_dump(mode="json")),
                        evidence_sha256=fingerprint(evidence),status="TOMBSTONED" if tombstone else evaluation["status"],
                        facts=[] if tombstone else evaluation["facts"],blocked=evaluation["blocked"],
                        unavailable_outputs=[(r["rule"],r["column"]) for r in evaluation["rules"] if r["outcome"] in ("FAIL","NOT_EVALUATED")])
            if reported:
                body.update(policy=reported.output_policy,template=reported.template,reporting=reported.cells[0].reporting.model_dump(mode="json"),
                            template_sha256=reported.financial.template,rules_sha256=reported.financial.rules)
                if isinstance(reported,ReportedFlowApproval):
                    body["flow_policy"]=reported.flow_policy_evidence()
                    if reported.symbol_item is not None:
                        body["symbol_proof_sha256"]=fingerprint(ocr_summary["symbol_proof"])
            if fixture is None and reported is None and any(f["support_sha256"] in ocr_proofs for f in body["facts"]):
                body["grade_b"]=self.grade_b.evidence()
                if complete_ocr:
                    body["fresh_ocr"]=True
            if self.policy_pin is not None:
                body["public_development"]=self.policy_pin
            pin = fingerprint(body)
            db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?)",
                       (source.source_id.root,rev,pin,intent,request,json.dumps(body),json.dumps(evidence),int(tombstone)))
            db.execute("INSERT INTO outbox VALUES(?)",(pin,))
            if self.native.jobs.get(ctx,parent_id)!=parent:
                raise ContractError("STALE_NATIVE_PARENT")
            for entry in ocr:
                if complete_ocr or fixture or reported:
                    self.coordinator.read_checkpoint(ctx,entry["job"],fresh=True)
                else:
                    self.coordinator.read_checkpoint(ctx,entry["job"])
                if self.native.jobs.get(ctx,entry["job"]).result_sha256!=entry["checkpoint"]:
                    raise ContractError("STALE_OCR_RESULT")
            self.authorize(ctx,source,operation)
            if human_ref is not None:
                self.authorize(ctx,source,"synthetic-human-confirm")
            if "grade_b" in body:
                self.check_grade_b(ctx,source,body["grade_b"])
            if commit_guard is not None:
                commit_guard()
            return self.snapshot_ref(source,rev,pin)

    def check_grade_b(self,ctx,source,record):
        if self.grade_b is None or self.grade_b.evidence()!=record:
            raise ContractError("OCR_GRADE_AUTHORITY_MISSING")
        self.grade_b.check(ctx,source,self.native.blobs.authorizer,now_ms=int(time.monotonic()*1000))

    def pinned(self,db,ctx,ref,operation):
        self.authorize(ctx,ref.source,operation)
        if type(ref) is not type(self.snapshot_ref(ref.source,ref.revision,ref.sha256)):
            raise ContractError("SNAPSHOT_INTEGRITY")
        if not self.financial_ready():
            raise ContractError("POLICY_UNAPPROVED")
        head = self.head(db,ref.source)
        row = db.execute("SELECT * FROM revisions WHERE source=? AND rev=? AND pin=?",
                         (ref.source.source_id.root,ref.revision,ref.sha256)).fetchone()
        if not row or head["removed"] and (not row["removed"] or operation!="consume"):
            raise ContractError("SNAPSHOT_UNAVAILABLE")
        body = json.loads(row["body"])
        if (fingerprint(body)!=ref.sha256 or body["source"]!=ref.source.model_dump(mode="json")
                or body["namespace"]!=ref.namespace or body.get("public_development")!=self.policy_pin):
            raise ContractError("SNAPSHOT_INTEGRITY")
        if isinstance(self.as_reported,ReportedFlowApproval) and (
                (body.get("policy"),body.get("flow_policy")) not in (
                    (AS_REPORTED,None),(self.as_reported.output_policy,self.as_reported.flow_policy_evidence()))):
            raise ContractError("SNAPSHOT_INTEGRITY")
        if "grade_b" in body:
            self.check_grade_b(ctx,ref.source,body["grade_b"])
            if body.get("fresh_ocr"):
                for job_id in self.grade_b.jobs:
                    self.coordinator.read_checkpoint(ctx,job_id,fresh=True)
        approval=self.checkpoint_fixture or self.as_reported
        if approval is not None:
            for job in approval.jobs:
                self.coordinator.read_checkpoint(ctx,job,fresh=True)
        return body

    def read(self,ctx,ref):
        with self.transaction() as db:
            return self.pinned(db,ctx,ref,"read")

    def verify_symbol_publication(self,db,ctx,ref,body):
        """Recompute the committed proof and F.6 facts from original worker inputs."""
        approval=self.as_reported
        if not isinstance(approval,ReportedFlowApproval) or approval.symbol_item is None:
            if "symbol_proof_sha256" in body:
                raise ContractError("VERIFIER_SYMBOL_SUPPORT")
            return
        self.verify_reported_publication(db,ctx,ref,body)

    def verify_reported_publication(self,db,ctx,ref,body):
        approval=self.as_reported
        if not isinstance(approval,ReportedFlowApproval) or approval.source!=ref.source:
            raise ContractError("VERIFIER_REPORTED_POLICY")
        self.authorize(ctx,ref.source,"consume")
        raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0]
        evidence=json.loads(raw)
        if fingerprint(evidence)!=body["evidence_sha256"] or evidence["native_job"]!=approval.parent_id:
            raise ContractError("VERIFIER_SYMBOL_SUPPORT")
        parent=self.native.jobs.get(ctx,approval.parent_id)
        if parent.result_sha256!=evidence["native_sha256"]:
            raise ContractError("VERIFIER_SYMBOL_SUPPORT")
        result,rasters=self.native.read_rasters(ctx,parent)
        ocr,summary=checkpoint_inputs(self.native,self.coordinator,self.installations,ctx,parent,result,rasters,
                                      approval.jobs,self.profile,fresh=True,reported=approval)
        proof=summary.get("symbol_proof")
        if (ocr!=evidence["ocr"] or (fingerprint(proof) if proof is not None else None)!=body.get("symbol_proof_sha256")
                or fingerprint(summary)!=fingerprint(evidence["ocr_support"])):
            raise ContractError("VERIFIER_SYMBOL_SUPPORT")
        observations,rows,allowed=reported_rows(summary,approval,self.coordinator.registry,self.profile)
        evaluation=evaluate_reported(observations,rows,self.profile,ocr_proofs=allowed,approval=approval,
                                     registry=self.coordinator.registry)
        if ([fact | {"namespace":body["namespace"]} for fact in evaluation["facts"]]!=body["facts"]
                or evaluation["rules"]!=evidence["rules"]):
            raise ContractError("VERIFIER_SYMBOL_SUPPORT")

    def projection(self,db,ctx,ref,operation="read"):
        """Expose admitted facts and separately typed B09 observations."""
        body=self.pinned(db,ctx,ref,operation)
        if body["status"]=="TOMBSTONED":
            return body,{},()
        raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0]
        evidence=json.loads(raw)
        if fingerprint(evidence)!=body["evidence_sha256"]:
            raise ContractError("PROJECTION_INTEGRITY")
        candidates={r["id"]:r for r in evidence["candidates"]}
        regions={}
        facts=[]
        for fact in body["facts"]:
            candidate=candidates.get(fact["candidate_id"],{})
            support=candidate.get("support")
            if not support or fingerprint(support)!=fact["support_sha256"]:
                raise ContractError("PROJECTION_SUPPORT")
            regions[fact["candidate_id"]]=support["candidate"]["region"]
            facts.append(fact | {"printed_code":candidate.get("code")})
        return body | {"facts":facts},regions,tuple(evidence.get("narrative",()))

    def analytics_snapshot(self,ctx,ref):
        with self.transaction() as db:
            body,regions,_=self.projection(db,ctx,ref)
            raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0]
            blocked={tuple(key) for key in body["blocked"]}
            rejected=[dict(concept=r["concept"],entity=r["entity"],scope=r["context"]["scope"],period=r["context"]["period"])
                      for r in json.loads(raw)["candidates"] if (r["statement"],r["column"],r["concept"]) in blocked]
            return body | {"blocked_contexts":rejected},regions

    def source_status(self,ctx,ref):
        with self.transaction() as db:
            body=self.pinned(db,ctx,ref,"read")
            raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0]
            evidence=json.loads(raw)
            if fingerprint(evidence)!=body["evidence_sha256"]:
                raise ContractError("PROJECTION_INTEGRITY")
            if evidence.get("ocr") and not body["facts"]:
                eligibility=evidence["ocr_support"].get("p0_hybrid",{}).get("eligibility",())
                if len(eligibility)==2 and all(item["reason"]=="OCR_GRADE_AUTHORITY_MISSING" for item in eligibility):
                    return "OCR_GRADE_AUTHORITY_MISSING"
                return "OCR_CONTEXT_UNRESOLVED"
            return body["status"]

    def inspect(self,ctx,ref):
        """Resolve quarantined source references under a current review grant."""
        with self.transaction() as db:
            body=self.pinned(db,ctx,ref,"review")
            raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0]
            evidence=json.loads(raw)
            if fingerprint(evidence)!=body["evidence_sha256"]:
                raise ContractError("REVIEW_EVIDENCE_INTEGRITY")
            return evidence

    def consume(self,ctx,ref):
        """Minimal transactional consumer. Each principal acknowledges a pinned event once."""
        with self.transaction() as db:
            body = self.pinned(db,ctx,ref,"consume")
            applied=self.acknowledge(db,ref,ctx.principal_id.root)
            return {"applied":applied,"pin":ref.sha256,"status":body["status"]}

    @staticmethod
    def acknowledge(db,ref,consumer):
        event=db.execute("SELECT pin FROM outbox WHERE pin=?",(ref.sha256,)).fetchone()
        if not event:
            raise ContractError("OUTBOX_EVENT_REQUIRED")
        newest=db.execute("""SELECT max(rev) FROM acknowledgments JOIN revisions USING(pin)
                             WHERE source=? AND consumer=?""",(ref.source.source_id.root,consumer)).fetchone()[0]
        if newest is not None and newest>ref.revision:
            raise ContractError("STALE_OUTBOX_EVENT")
        return bool(db.execute("INSERT OR IGNORE INTO acknowledgments VALUES(?,?)",(ref.sha256,consumer)).rowcount)

    def pending(self,ctx,source):
        with self.transaction() as db:
            self.authorize(ctx,source,"consume")
            head=self.head(db,source)
            if not head:
                return ()
            rows=db.execute("""SELECT rev,pin FROM outbox JOIN revisions USING(pin)
                               WHERE source=? AND (?>0 AND removed=1 OR ?=0)
                               AND rev>COALESCE((SELECT max(r.rev) FROM revisions r JOIN acknowledgments a USING(pin)
                                   WHERE r.source=? AND a.consumer=?),0) ORDER BY rev LIMIT 64""",
                            (source.source_id.root,head["removed"],head["removed"],source.source_id.root,ctx.principal_id.root))
            refs=tuple(self.snapshot_ref(source,row["rev"],row["pin"]) for row in rows)
            for ref in refs:
                self.pinned(db,ctx,ref,"consume")
            return refs
