"""Server-bound recovery from committed synthetic native and OCR inputs."""
from typing import NamedTuple
import json
from datetime import date, datetime, timezone
from pydantic import TypeAdapter

from .contracts.base import ContractError, IdText
from .contracts.execution import Deadline,require_current_authorization
from .contracts.identity import RegionId
from .contracts.ocr import OcrItem
from .contracts.native import LocaleProfile
from .evidence_cells import detached_rule_crop
from .financial_inputs import resolve_hybrid_slots
from .local_store import read_bounded, safe_path, strict_json
from .ocr_permit import permit_time
from .p0_grade_b import INSTALLATIONS, REVISION, SLOTS, SOURCE
from .statements import fingerprint, map_pages


OCR_RECOVERY_ACTIONS={
    "recognition":"CHECK_INDEPENDENT_READING",
    "numeric_grouping":"CHECK_GLYPH_SPACING_AND_LOCALE",
    "sign":"REVIEW_SIGN_GLYPHS",
    "geometry":"RENDER_PROVED_REGION",
    "ownership":"REVALIDATE_ROW_COLUMN_BINDING",
    "period_binding":"RETRIEVE_PERIOD_ANCHORS",
    "source_contradiction":"STOP_FOR_SOURCE_REVIEW",
    "runtime_timeout":"STOP_AND_INSPECT_LAST_STAGE",
}


def ocr_recovery_action(issue,*,geometry_verified=False,inputs_current=False):
    """Choose an evidence operation. Dispatch and current authorization stay with the broker."""
    if issue=="geometry" and not (geometry_verified and inputs_current):
        return "REVALIDATE_GEOMETRY"
    return OCR_RECOVERY_ACTIONS.get(issue,"STOP_UNRESOLVED")


def detached_rule_retry(observation, raster, image, symbols, *, lexical_status):
    """Propose a fresh crop for an unreadable numeric literal with verified glyph ownership."""
    if (lexical_status not in ("AMBIGUOUS","INVALID") or observation.status!="READ"
            or observation.input_sha256!=raster.sha256 or observation.region.page!=raster.page
            or observation.region.space.space_id!=raster.source_space
            or not raster.source_coverage.contains(observation.region.bbox)
            or image.size!=(raster.width,raster.height)):
        return None
    bounds=detached_rule_crop(image,observation.raw_text or "",symbols)
    if bounds is not None and ocr_recovery_action("geometry",geometry_verified=True,inputs_current=True)=="RENDER_PROVED_REGION":
        return bounds
    return None


class ScopedNativeRecovery:
    """Locate requested candidates in one server-selected committed job."""
    def __init__(self,store,parent,*,published,ingested,effective,evidence,acquire=None):
        reported=store.as_reported
        approval=reported or store.checkpoint_fixture
        if (store.public_development is not None or store.p0_hybrid or parent.stage!="NATIVE"
                or parent.state!=("PARTIAL" if approval is not None else "COMPLETED")
                or not parent.result_sha256 or reported is None and parent.source.tenant_id.root!="synthetic"
                or acquire is not None and (reported is None or reported.jobs)
                or reported is not None and not reported.jobs and acquire is None
                or approval is not None and (approval.parent_id!=parent.job_id or approval.source!=parent.source)):
            raise ContractError("RECOVERY_SCOPE")
        self.checkpoint_jobs=approval.jobs if approval is not None else ()
        self.store,self.parent=store,parent
        self.acquire=acquire
        self.dates=dict(published=published,ingested=ingested,effective=effective)
        if (type(ingested) is not date or type(effective) is not date
                or type(published) is not date and (published is not None or reported is None)):
            raise ContractError("RECOVERY_RELEASE_DATES")
        self.evidence=TypeAdapter(IdText).validate_python(evidence)

    def applies(self,manifest):
        reported=self.store.as_reported
        if reported is not None and (manifest.entity!=reported.entity or manifest.scope!="consolidated"
                or manifest.tenant!=reported.source.tenant_id.root or not manifest.unresolved
                or any(r.period!=reported.period or r.concept not in {c.context.concept for c in reported.cells}
                       for r,_ in manifest.unresolved)):
            return False
        return (not manifest.selected and manifest.selection in ("explicit-original","explicit-revision")
                and all(day<=manifest.cutoff for day in self.dates.values() if day is not None))

    def check_parent(self,ctx,ledger):
        ledger.check()
        if self.store.native.jobs.get(ctx,self.parent.job_id)!=self.parent:
            raise ContractError("STALE_NATIVE_PARENT")

    def observe(self,ctx,manifest,ledger):
        parent=self.parent
        if not self.applies(manifest):
            raise ContractError("RECOVERY_SCOPE")
        self.check_parent(ctx,ledger)
        reported=self.store.as_reported
        if reported is not None:
            missing={r.concept for r,reason in manifest.unresolved if reason=="MISSING"}
            if self.acquire is not None and not self.checkpoint_jobs:
                from .b01_evidence import B003_DEPENDENCIES

                closure=set(missing)
                for equation in B003_DEPENDENCIES.values():
                    closure.update(equation)
                targets=tuple(c for c in reported.cells if c.context.concept in closure)
                if len(targets)!=len(reported.cells) or len(missing)!=len(manifest.unresolved):
                    raise ContractError("AS_REPORTED_DEPENDENCY_INCOMPLETE")
                ledger.trace.append(dict(event="OCR_DEPENDENCY_CLOSURE",concepts=sorted(closure)))
                approval=self.acquire(ctx,ledger,targets,reported)
                self.store.bind_reported_checkpoints(ctx,approval)
                self.checkpoint_jobs=approval.jobs
            for job in self.checkpoint_jobs:
                self.store.coordinator.read_checkpoint(ctx,job,fresh=True)
            return [dict(concept=c.context.concept,region=c.region.model_dump(mode="json"),
                         checkpoints=self.checkpoint_jobs) for c in reported.cells if c.context.concept in missing]
        result=self.store.native.read_result(ctx,parent.job_id)
        if self.checkpoint_jobs:
            self.store.authorize(ctx,parent.source,"publish")
            slots=resolve_hybrid_slots(result,self.store.profile,checkpoint_b01=True)
            missing={(r.concept,r.period) for r,reason in manifest.unresolved if reason=="MISSING"}
            targets={("Assets",binding.period) for binding,_ in slots.values()
                     if binding.scope==manifest.scope and ("Debt",binding.period) in missing
                     and binding.column_id in self.store.checkpoint_fixture.columns}
            if not targets:
                return []
            wanted={(manifest.entity,manifest.scope,concept,period) for concept,period in targets}
            _,rows,_=map_pages(result,self.store.profile,hybrid_slots={},hybrid_native=True,
                               native_targets=wanted,checkpoint_b01=True)
            self.check_parent(ctx,ledger)
            return [dict(id=r["id"],concept=r["concept"],region=r["support"]["candidate"]["region"],
                         recovery_target="Debt",checkpoints=self.checkpoint_jobs)
                    for r in rows if r["clean"] and r["support"]]
        if result.route!="NATIVE" or result.ocr_requirements:
            raise ContractError("RECOVERY_SCOPE")
        wanted={(manifest.entity,manifest.scope,r.concept,r.period) for r,issue in manifest.unresolved if issue=="MISSING"}
        _,rows,_=map_pages(result,self.store.profile,native_targets=wanted)
        self.check_parent(ctx,ledger)
        return [dict(id=r["id"],concept=r["concept"],region=r["support"]["candidate"]["region"])
                for r in rows if r["clean"] and r["support"]]


class RecoveryResult(NamedTuple):
    status: str
    reason: str
    checkpoint: str | None = None
    observations: int = 0


class ScopedOcrRecovery:
    """One pre-authorized plan, reusing the original OCR parent and its lease ledger."""
    def __init__(self,store,snapshot,parent,requirement,items,*,engine,installation,languages):
        if (store.coordinator is None or not items or requirement.source!=snapshot.source
                or requirement.attempt!=parent.attempt or installation not in store.installations
                or engine!="tesseract-vie-eng" or installation!="tess-synthetic"):
            raise ContractError("RECOVERY_SCOPE")
        self.store,self.snapshot,self.parent,self.requirement=store,snapshot,parent,requirement
        self.items,self.engine,self.installation,self.languages=tuple(items),engine,installation,languages

    def applies(self,manifest):
        return any(a.snapshot==self.snapshot for a in manifest.selected)

    def permit_covers(self,deadline,now_ms):
        root=self.store.coordinator.worker.installations
        path=safe_path(root,self.installation+"/controlled-permit.json")
        if not path.is_file():
            return False
        receipt=strict_json(read_bounded(path,64000,expected_root=root),64000)
        if not isinstance(receipt,dict):
            return False
        utc_ms=int(datetime.now(timezone.utc).timestamp()*1000)
        return (receipt.get("installation_sha256")==self.store.installations[self.installation]
                and permit_time(receipt,deadline.monotonic_ms,now_ms=now_ms,utc_ms=utc_ms))

    def require_current(self,ctx):
        with self.store.transaction() as db:
            body=self.store.pinned(db,ctx,self.snapshot,"read")
            if self.store.head(db,self.snapshot.source)["pin"]!=self.snapshot.sha256:
                raise ContractError("RECOVERY_STALE_SNAPSHOT")
            raw=db.execute("SELECT evidence FROM revisions WHERE pin=?",(self.snapshot.sha256,)).fetchone()[0]
            origin=json.loads(raw)
            if (fingerprint(origin)!=body["evidence_sha256"] or origin["native_job"]!=self.parent.job_id
                    or origin["native_sha256"]!=self.parent.result_sha256):
                raise ContractError("RECOVERY_SOURCE_BINDING")
        try:
            require_current_authorization(ctx,self.snapshot.source.source_id.root,"ocr-recover",self.store.native.blobs.authorizer)
        except ContractError as error:
            if error.code=="AUTHORIZATION_DENIED":
                raise ContractError("OCR_RECOVERY_AUTHORIZATION_DENIED") from error
            raise
        if self.store.native.jobs.get(ctx,self.parent.job_id)!=self.parent:
            raise ContractError("STALE_NATIVE_PARENT")

    def execute(self,ctx,ledger):
        self.require_current(ctx)
        child=Deadline(clock_id=ctx.deadline.clock_id,monotonic_ms=min(ledger.deadline-ledger.profile["reserve_ms"],
            ledger.now()+8000,self.requirement.execution.deadline.monotonic_ms))
        ctx=ctx.model_copy(update={"deadline":child})
        coordinator=self.store.coordinator
        if not self.permit_covers(child,ledger.now()):
            return RecoveryResult("UNRESOLVED","OCR_RECOVERY_PERMIT_NOT_CURRENT")
        try:
            dispatch,blobs=coordinator.prepare(self.parent.job_id,self.requirement,ctx,self.engine,
                variant="raw",installation_id=self.installation,items=self.items,languages=self.languages)
            job,response,_=coordinator.execute(dispatch,blobs,cancel=ledger)
        except ContractError as error:
            if error.code in {"NO_PROGRESS","PARENT_ATTEMPTS_EXHAUSTED","PARENT_DEADLINE_EXPIRED","OCR_WORKER_TIMED_OUT",
                              "OCR_WORKER_CANCELLED","RESOURCE_BUSY","DEADLINE_EXCEEDED",
                              "OCR_PERMIT_NOT_CURRENT","OCR_PERMIT_SCOPE","OCR_INFERENCE_AUTHORIZATION_DENIED",
                              "OCR_WORKER_RUNTIME_CODE_PIN_MISMATCH"}:
                if error.code in {"OCR_WORKER_TIMED_OUT","PARENT_DEADLINE_EXPIRED","DEADLINE_EXCEEDED"}:
                    ledger.trace.append(dict(event="OCR_RECOVERY_DECISION",issue="runtime_timeout",
                        action=ocr_recovery_action("runtime_timeout"),reason=error.code))
                return RecoveryResult("UNRESOLVED",error.code)
            if ledger.is_set():
                raise ContractError("RUN_CANCELLED_OR_TERMINAL") from error
            raise
        ledger.check()
        saved_dispatch,saved_response=coordinator.read_checkpoint(ctx,job.job_id)
        if saved_dispatch!=dispatch or saved_response!=response:
            raise ContractError("OCR_RECOVERY_CHECKPOINT_MISMATCH")
        self.require_current(ctx)
        if not self.permit_covers(child,ledger.now()):
            return RecoveryResult("UNRESOLVED","OCR_RECOVERY_PERMIT_NOT_CURRENT")
        if not saved_response.inference_executed or saved_response.result is None:
            return RecoveryResult("UNRESOLVED","OCR_UNAVAILABLE",job.job_id)
        # Exact crop readings still need financial binding and independent support.
        return RecoveryResult("OBSERVED","OCR_CONTEXT_UNRESOLVED",job.job_id,len(saved_response.result.observations))


DUAL_ADMISSION_MS=6000
DUAL_CHILD_MS={"paddle-mobile":15_000,"tesseract-vie-eng":8_000}
DUAL_ENGINES=tuple(DUAL_CHILD_MS)


class ScopedDualOcrRecovery(ScopedOcrRecovery):
    """Existing recovery port with a host-supplied, claimed one-cycle authority."""
    def __init__(self,store,release,parent,requirement,authority):
        coordinator=store.coordinator
        if (coordinator is None or store.grade_b is not None or not store.p0_hybrid
                or parent.source!=release.snapshot.source or requirement.source!=parent.source
                or requirement.attempt!=parent.attempt or parent.source.sha256!=SOURCE or parent.source.revision_id.root!=REVISION
                or requirement.budget.ram_bytes!=384_000_000 or requirement.budget.max_attempts!=2
                or coordinator.resources.capacity.ram_bytes!=512_000_000
                or coordinator.resources.coordinator_ram_reserve!=128_000_000
                or coordinator.worker.aggregate_ram_bytes!=512_000_000
                or store.installations!={v[0]:v[1] for v in INSTALLATIONS.values()}):
            raise ContractError("RECOVERY_SCOPE")
        self.store,self.release,self.snapshot=store,release,release.snapshot
        self.parent,self.requirement,self.authority=parent,requirement,authority
        self.items=()
        self.used=False

    def execute(self,ctx,ledger,manifest,index):
        self.require_current(ctx)
        if self.used:
            return RecoveryResult("UNRESOLVED","NO_PROGRESS"),None
        ledger.check()
        result=self.store.native.read_result(ctx,self.parent.job_id)
        slots=resolve_hybrid_slots(result,self.store.profile)
        periods={binding.period for binding,_ in slots.values()}
        requested={(r.concept,r.period) for r,_ in manifest.unresolved}
        if (len(periods)!=2 or len(manifest.selected)!=1 or manifest.scope!="separate" or manifest.entity!="Example"
                or requested!={(concept,period) for period in periods for concept in ("Gross","Revenue")}):
            return RecoveryResult("UNRESOLVED","OCR_RECOVERY_TARGET_MISMATCH"),None
        items=[]
        crop_pins={}
        for (page,box),(binding,_) in slots.items():
            region=self.requirement.region.model_copy(update={"region_id":RegionId("gross-"+binding.column_id.lower()),"bbox":box})
            expected=SLOTS[binding.column_id]
            if (region.page!=page or (fingerprint(region.model_dump(mode="json")),fingerprint(binding.model_dump(mode="json")))
                    !=expected[:2]):
                return RecoveryResult("UNRESOLVED","OCR_RECOVERY_TARGET_MISMATCH"),None
            items.append(OcrItem(item_id=region.region_id.root,region=region,printed_code=None,role="amount",
                                 locale=LocaleProfile(locale="vi-VN")))
            crop_pins[region.region_id.root]=expected[2]
        self.items=tuple(items)
        stop=min(ledger.deadline,ctx.deadline.monotonic_ms,self.requirement.execution.deadline.monotonic_ms,
                 self.authority.expires_ms)-ledger.profile["reserve_ms"]
        remaining=sum(DUAL_CHILD_MS.values())+DUAL_ADMISSION_MS
        if stop-ledger.now()<remaining:
            return RecoveryResult("UNRESOLVED","OCR_SHARED_DEADLINE_INSUFFICIENT"),None
        self.used=True
        coordinator=self.store.coordinator
        jobs=[]
        observations=0
        for engine,child_ms in DUAL_CHILD_MS.items():
            ledger.check()
            self.require_current(ctx)
            started=ledger.now()
            if started+remaining>stop:
                return RecoveryResult("UNRESOLVED","OCR_SHARED_DEADLINE_INSUFFICIENT"),None
            self.authority.require_until(started+remaining)
            deadline=started+child_ms
            child=ctx.model_copy(update={"deadline":Deadline(clock_id=ctx.deadline.clock_id,monotonic_ms=deadline)})
            remaining-=child_ms
            installation,_,languages=INSTALLATIONS[engine]
            ledger.debit("physical")
            ledger.debit("total")
            began=ledger.now()
            dispatch,blobs=coordinator.prepare(self.parent.job_id,self.requirement,child,engine,items=self.items,
                                               installation_id=installation,languages=languages)
            try:
                if {item.item_id.root:item.input_raster.sha256 for item in dispatch.task.items}!=crop_pins:
                    raise ContractError("OCR_RECOVERY_CROP_MISMATCH")
                self.authority.permit(ctx,dispatch)
                ledger.check()
                job,response,metrics=coordinator.execute(dispatch,blobs,cancel=ledger)
            finally:
                coordinator.resources.finish_unstarted(dispatch.lease)
            ledger.trace.append(dict(event="OCR_CHILD",engine=engine,status=response.status,
                                     child_wall_ms=ledger.now()-began,metrics=metrics))
            if type(metrics.get("active_processes")) is not int or metrics["active_processes"]!=0:
                raise ContractError("OS_RECLAIM_NOT_CONFIRMED")
            if not response.inference_executed or response.status!="OK" or response.result is None:
                return RecoveryResult("UNRESOLVED",response.error_code or "OCR_UNAVAILABLE"),None
            self.authority.require_until(ledger.now()+remaining)
            ledger.debit("physical")
            ledger.debit("total")
            if coordinator.read_checkpoint(ctx,job.job_id,fresh=True)!=(dispatch,response):
                raise ContractError("OCR_RECOVERY_CHECKPOINT_MISMATCH")
            jobs.append(job.job_id)
            observations+=len(response.result.observations)

        self.require_current(ctx)
        ledger.check()
        began=ledger.now()
        admission_deadline=began+DUAL_ADMISSION_MS
        if admission_deadline>stop:
            return RecoveryResult("UNRESOLVED","OCR_SHARED_DEADLINE_INSUFFICIENT"),None

        def check_admission():
            ledger.check()
            if ledger.now()>=admission_deadline:
                raise ContractError("OCR_ADMISSION_DEADLINE")
            self.authority.require_until(admission_deadline)

        check_admission()
        ledger.debit("physical")
        ledger.debit("total")
        self.store.grade_b=self.authority.grade_b(ctx,self.parent,tuple(sorted(jobs)))
        ref=self.store.publish(ctx,self.parent.job_id,self.snapshot.revision,
                               "ocr-recovery-"+self.authority.decision,ocr_jobs=tuple(jobs),
                               commit_guard=check_admission,complete_ocr=True)
        ledger.trace.append(dict(event="OCR_ADMISSION",snapshot=ref.sha256,wall_ms=ledger.now()-began))
        ledger.check()
        self.authority.require_until()
        ledger.debit("physical")
        ledger.debit("total")
        began=ledger.now()
        index.apply(ctx,ref)
        ledger.trace.append(dict(event="OCR_INDEX",snapshot=ref.sha256,wall_ms=ledger.now()-began))
        ledger.check()
        self.authority.require_until()
        return RecoveryResult("ADMITTED","F6_PUBLICATION",observations=observations),self.release.model_copy(update={"snapshot":ref})
