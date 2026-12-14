"""Retain a canonical decision and its readback inputs outside a disposable broker."""
from contextlib import closing, contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import time

from finagent.agent_output import OutputVerifier, VERIFIER, selection_hash
from finagent.contracts.base import ContractError
from finagent.contracts.execution import AuthorizationDecision, require_current_authorization
from finagent.contracts.native import NativeWindowResult
from finagent.contracts.ocr import OcrAdmissionDispatch, OcrInstallation
from finagent.evidence_retrieval import evidence_documents
from finagent.financial_store import FinancialStore
from finagent.local_store import BlobStore, ControlledAuthorizer, JobStore, SyntheticCatalog, atomic_write, digest, read_bounded, safe_path
from finagent.native_service import NativeService
from finagent.ocr_coordinator import OcrCoordinator
from finagent.ocr_permit import permit_time
from finagent.public_development import JointReportedRead, ReportedFlowApproval
from finagent.registry import RegistryBundle, bundle_digest
from finagent.statements import fingerprint


MAX_RETENTION_SECONDS = 7 * 24 * 60 * 60
VNM_B02_ROOT = Path(r"D:\FinAgentRuntime\RealDev\Public\Retained\VNM-B02")
VNM_B02_SOURCES = frozenset({"a70f448abc8aa61f0b6d25a281a1af4bf0d46d7309083d18556129cc53620450",
                            "ee996ffcb87f0699a59c20b102082666f6716fcf9be8ee314ad2de055f79c940"})
MAX_BYTES = 384_000_000
MARKER = "retention.json"
DATABASE = "canonical.sqlite3"


def now_utc():
    return time.time_ns()//1_000_000


def file_pin(path, limit):
    with path.open("rb") as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:
            raise ContractError("RETENTION_FILE_SCOPE")
        pin=file_digest(handle,"sha256").hexdigest()
        if os.fstat(handle.fileno()).st_mtime_ns!=info.st_mtime_ns:
            raise ContractError("RETENTION_DEPENDENCY_PIN")
        return pin


def root_for(base, ref):
    path = Path(base)
    if path!=path.resolve(strict=True) or not path.is_dir():
        raise ContractError("RETENTION_STORAGE_SCOPE")
    # Keep nested broker paths within the Windows path limit. The full pin is
    # checked against the seal and mkdir rejects collisions without replacing data.
    return safe_path(path,ref.sha256[:16])


def authorize_root(base,ref,ctx,authorizer,operation):
    if ref.source.tenant_id.root=="synthetic":
        return
    path=Path(base)
    repository=Path(__file__).resolve().parents[1]
    if (ref.source.tenant_id.root!="public-dev-vn" or ref.source.sha256 not in VNM_B02_SOURCES or path!=VNM_B02_ROOT
            or isinstance(authorizer,ControlledAuthorizer)
            or ctx.source_tier!="public" or ctx.tenant_id!=ref.source.tenant_id
            or not path.is_absolute() or path.is_relative_to(repository)
            or any("onedrive" in part.casefold() for part in path.parts)):
        raise ContractError("RETENTION_OWNER_AUTHORITY_REQUIRED")
    require_current_authorization(ctx,"retention-root-"+digest(str(path).encode()),operation,authorizer)
    for ancestor in (path,*path.parents):
        info=ancestor.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise ContractError("RETENTION_STORAGE_SCOPE")


def capture(store, ctx, ref, base, *, expires_utc_ms, historical, before_seal=None, retention_authorizer=None):
    """Copy only committed dependencies, while the publishing grant is still live."""
    auth=retention_authorizer or store.native.blobs.authorizer
    source = ref.source
    approval = store.as_reported
    issued = now_utc()
    limit=MAX_RETENTION_SECONDS if source.tenant_id.root=="synthetic" else 86400
    if not issued<expires_utc_ms<=issued+limit*1000:
        raise ContractError("RETENTION_WINDOW")
    if (ctx.source_tier!="public" or store.grade_b is not None or store.checkpoint_fixture is not None
            or store.public_development is not None or source.tenant_id.root!="synthetic" and (
                not isinstance(approval,ReportedFlowApproval) or isinstance(auth,ControlledAuthorizer))):
        raise ContractError("RETENTION_CAPTURE_SCOPE")
    authorize_root(base,ref,ctx,auth,"retain-write")
    root = root_for(base,ref)
    broker = store.native.jobs.root
    if root.is_relative_to(broker) or broker.is_relative_to(root):
        raise ContractError("RETENTION_STORAGE_SCOPE")
    resource = "retained-"+ref.sha256
    require_current_authorization(ctx,resource,"retain-write",auth)
    root.mkdir()
    entries = {}
    total = 0

    def preserve(relative, raw, pin=None):
        nonlocal total
        actual = digest(raw)
        if pin is not None and actual!=pin:
            raise ContractError("RETENTION_DEPENDENCY_PIN")
        if relative in entries or total+len(raw)>MAX_BYTES or len(entries)>=256:
            raise ContractError("RETENTION_DEPENDENCY_LIMIT")
        if not atomic_write(safe_path(root,relative),raw):
            raise ContractError("RETENTION_DEPENDENCY_PIN")
        total+=len(raw)
        entries[relative]=actual

    def copy(relative,limit,pin=None):
        path=safe_path(broker,relative,must_exist=True)
        preserve(relative,read_bounded(path,limit,expected_root=broker),pin)

    try:
        verifier=OutputVerifier(store,initialize=False)
        with store.transaction() as db:
            verifier.check_sources(db,ctx,(ref,))
            body,regions,notes=store.projection(db,ctx,ref)
            if approval and approval.symbol_item is None:
                store.verify_reported_publication(db,ctx,ref,body)
            if not body["facts"]:
                raise ContractError("RETENTION_EMPTY_PUBLICATION")
            row=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()
            evidence=json.loads(row["evidence"])
            parent=store.native.jobs.get(ctx,evidence["native_job"])
            result,pixels=store.native.read_rasters(ctx,parent)
            original_read=store.native.blobs.read(source,ctx)
            preserve(f"blobs/{source.tenant_id.root}/{source.sha256}.pdf",original_read,source.sha256)
            tenant=source.tenant_id.root
            copy(f"jobs/{tenant}/{parent.job_id}.json",64_000)
            native_path=f"results/{tenant}/{parent.job_id}/{parent.attempt.attempt_id.root}"
            copy(native_path+"/result.json",12_000_000,parent.result_sha256)
            for offset,(page,raster) in enumerate(zip(result.pages,pixels,strict=True),result.first_page_index):
                preserve(native_path+f"/page-{offset}.png",raster,page.raster.sha256)
            catalog=store.native.blobs.catalog
            # Preserve the exact public-development catalog bytes that bound the worker permit.
            preserve("catalog/manifest.json",read_bounded(catalog.root/"manifest.json",64_000,expected_root=catalog.root),
                     catalog.manifest_sha256)
            witness={}
            installs={}
            for record in evidence.get("ocr",()):
                job=store.native.jobs.get(ctx,record["job"])
                dispatch,response=store.coordinator.read_checkpoint(ctx,job.job_id,fresh=True)
                if not isinstance(dispatch,OcrAdmissionDispatch) or not response.inference_executed:
                    raise ContractError("RETENTION_OCR_SCOPE")
                raw,permit_pin=store.coordinator.worker.current_permit(dispatch,completed=True)
                permit=json.loads(raw)
                if (dispatch.execution.request_id!=ctx.request_id or dispatch.execution.principal_id!=ctx.principal_id
                        or store.coordinator.require_permit(dispatch,permit_pin,completed_context=ctx)!=permit_pin):
                    raise ContractError("RETENTION_OCR_SCOPE")
                checkpoint=f"ocr-results/{tenant}/{job.job_id}/{job.attempt.attempt_id.root}.json"
                copy(f"jobs/{tenant}/{job.job_id}.json",64_000)
                copy(checkpoint,2_000_000,record["checkpoint"])
                witness[response.dispatch_sha256]=historical_witness(dispatch,raw,permit_pin,record["checkpoint"])
                install=dispatch.installation_id
                if install not in installs:
                    installs[install]=record["installation_sha256"]
                    directory=f"installations/{install}"
                    copy(directory+"/installation.json",128_000,installs[install])
                    installed=OcrInstallation.model_validate_json((root/directory/"installation.json").read_bytes())
                    for asset in installed.files:
                        if Path(asset.relative_path).suffix.casefold() in {".exe",".dll",".pyd",".whl",".msi"}:
                            raise ContractError("RETENTION_EXECUTABLE_FORBIDDEN")
                        copy(directory+"/"+asset.relative_path,asset.byte_length,asset.sha256)
                if permit["installation_sha256"]!=installs[install]:
                    raise ContractError("RETENTION_OCR_SCOPE")
            if bool(approval)!=bool(witness):
                raise ContractError("RETENTION_CAPTURE_SCOPE")
            projection={r["item"]:json.loads(r["payload"]) for r in db.execute(
                "SELECT item,payload FROM evidence_projection WHERE pin=?",(ref.sha256,))}
            if projection!={d["id"]:d for d in evidence_documents(body,regions,notes,ref)} or not db.execute(
                    "SELECT 1 FROM acknowledgments WHERE pin=? AND consumer='m4-evidence-projection'",(ref.sha256,)).fetchone():
                raise ContractError("RETENTION_PROJECTION_REQUIRED")
            if db.execute("SELECT count(*) FROM revisions").fetchone()[0]!=1:
                raise ContractError("RETENTION_DATABASE_SCOPE")
            # Snapshot the committed SQLite tables without copying journals, WALs, or scratch.
            def backup_progress(_status,_remaining,_total):
                if not ctx.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000,clock_id="host-monotonic"):
                    raise ContractError("RETENTION_BACKUP_DEADLINE")

            with closing(sqlite3.connect(store.path.as_uri()+"?mode=ro",uri=True,timeout=1)) as reader:
                with closing(sqlite3.connect(root/DATABASE)) as out:
                    reader.backup(out,pages=128,progress=backup_progress,sleep=0.05)
                    if out.execute("PRAGMA journal_mode=DELETE").fetchone()[0]!="delete":
                        raise ContractError("RETENTION_DEPENDENCY_STATE")
            db_pin=file_pin(root/DATABASE,MAX_BYTES-total)
            entries[DATABASE]=db_pin
            registry=store.coordinator.registry.model_dump(mode="json") if approval else None
            manifest=dict(format=1,snapshot=ref.model_dump(mode="json"),issued_utc_ms=issued,expires_utc_ms=expires_utc_ms,
                profile=store.profile.model_dump(mode="json"),approval=approval.model_dump(mode="json") if approval else None,
                native_window=result.window.resource(source) if isinstance(result,NativeWindowResult) else None,
                registry=registry,installations=installs,witness=witness,execution=ctx.model_dump(mode="json"),
                historical=historical,inventory=entries)
            if before_seal is not None:
                before_seal()
            if now_utc()>=expires_utc_ms:
                raise ContractError("RETENTION_EXPIRED")
            require_current_authorization(ctx,resource,"retain-write",auth)
            authorize_root(base,ref,ctx,auth,"retain-write")
            verifier.check_sources(db,ctx,(ref,))
            marker=json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()
            if len(marker)>1_000_000 or not atomic_write(root/MARKER,marker):
                raise ContractError("RETENTION_MANIFEST_SCOPE")
            return digest(marker)
    except BaseException:
        # The fresh digest-named root is owned by this attempt.
        shutil.rmtree(root)
        raise


def load_marker(root, ref, pin):
    try:
        raw=read_bounded(safe_path(root,MARKER,must_exist=True),1_000_000,expected_root=root)
    except (OSError,ContractError) as error:
        raise ContractError("RETENTION_MANIFEST_MISSING") from error
    if digest(raw)!=pin:
        raise ContractError("RETENTION_MANIFEST_PIN")
    data=json.loads(raw)
    limit=MAX_RETENTION_SECONDS if ref.source.tenant_id.root=="synthetic" else 86400
    if (data["format"]!=1 or data["snapshot"]!=ref.model_dump(mode="json")
            or not 0<data["expires_utc_ms"]-data["issued_utc_ms"]<=limit*1000):
        raise ContractError("RETENTION_MANIFEST_SCOPE")
    return data


def historical_witness(dispatch, raw, permit_pin, checkpoint_pin):
    receipt=json.loads(raw)
    if digest(raw)!=permit_pin or receipt["dispatch_sha256"]!=digest(dispatch.model_dump_json().encode()):
        raise ContractError("RETENTION_HISTORICAL_PERMIT")
    # The live authority already checked the complete permit and its current grants.
    # Persist its binding and historical time range without the live session fields.
    fields=("registry_sha256","installation_sha256","source_catalog_sha256","runtime_sha256",
        "owner_approval_ref","issued_monotonic_ms","expires_monotonic_ms","issued_utc_ms","expires_utc_ms")
    return {key:receipt[key] for key in fields} | dict(sha256=permit_pin,checkpoint=checkpoint_pin,
        validated_monotonic_ms=time.monotonic_ns()//1_000_000,validated_utc_ms=now_utc())


class RetainedCoordinator(OcrCoordinator):
    """Read-only replay. Historical permits never enter a worker or live permit check."""

    def _committed_permit(self, ctx, dispatch, pin):
        if not isinstance(dispatch,OcrAdmissionDispatch):
            raise ContractError("RETENTION_OCR_SCOPE")
        key=digest(dispatch.model_dump_json().encode())
        witness=self.retention["witness"].get(key)
        if (witness is None or witness["sha256"]!=pin
                or witness["registry_sha256"]!=dispatch.registry_sha256
                or witness["source_catalog_sha256"]!=self.native.blobs.catalog.manifest_sha256
                or witness["installation_sha256"]!=self.retention["installations"][dispatch.installation_id]
                or witness["owner_approval_ref"]!=dispatch.execution.authorizer_ref
                or dispatch.task.deadline.monotonic_ms>witness["expires_monotonic_ms"]
                or not permit_time(witness,witness["validated_monotonic_ms"]+1,
                    now_ms=witness["validated_monotonic_ms"],utc_ms=witness["validated_utc_ms"])):
            raise ContractError("RETENTION_HISTORICAL_PERMIT")


class RetainedReadAuthority:
    def __init__(self,store):
        self.store=store

    def authorize(self,ctx,resource_id,operation):
        store=self.store
        source=store.ref_scope.source
        if not ((resource_id==source.source_id.root and operation in ("read","review")) or
                (resource_id==store.metadata.get("native_window") and operation=="read") or
                (operation=="ocr-consume" and resource_id.startswith("ocr-dispatch-")
                 and resource_id.removeprefix("ocr-dispatch-") in store.metadata["witness"])):
            return AuthorizationDecision(tenant_id=ctx.tenant_id,principal_id=ctx.principal_id,
                resource_id=resource_id,operation=operation,allowed=False,decision_ref="retention-read-only")
        store._access(ctx,source,"read")
        return store.auth.authorize(ctx,resource_id,operation)


class RetainedStore(FinancialStore):
    """Exact canonical revision with an externally pinned seal and current read grants."""

    def __init__(self, base, ref, pin, ctx, authorizer):
        from finagent.contracts.numeric import NumericProfile

        self.ref_scope=ref
        self.resource="retained-"+ref.sha256
        self.auth=authorizer
        self.base=base
        self.seal=pin
        self._access(ctx,ref.source,"read")
        self.directory_root=root_for(base,ref)
        metadata=load_marker(self.directory_root,ref,pin)
        self.metadata=metadata
        self._access(ctx,ref.source,"read")
        inventory=metadata["inventory"]
        if not 1<=len(inventory)<=256 or DATABASE not in inventory:
            raise ContractError("RETENTION_DEPENDENCY_LIMIT")
        remaining=MAX_BYTES
        for relative,expected in inventory.items():
            try:
                path=safe_path(self.directory_root,relative,must_exist=True)
                if file_pin(path,remaining)!=expected:
                    raise ContractError("RETENTION_DEPENDENCY_PIN")
                remaining-=path.stat().st_size
            except FileNotFoundError as error:
                raise ContractError("RETENTION_DEPENDENCY_MISSING") from error
        self.profile=NumericProfile.model_validate(metadata["profile"])
        self.as_reported=(ReportedFlowApproval.model_validate_json(json.dumps(metadata["approval"]))
                          if metadata["approval"] else None)
        self.policy_pin=fingerprint(self.as_reported.model_dump(mode="json")) if self.as_reported else None
        self.checkpoint_fixture=self.public_development=self.grade_b=None
        self.p0_hybrid=False
        catalog=SyntheticCatalog(self.directory_root/"catalog")
        reader=RetainedReadAuthority(self)
        self.native=NativeService(BlobStore(self.directory_root,reader,catalog),
                                  JobStore(self.directory_root,reader),None)
        self.installations=metadata["installations"]
        self.coordinator=None
        self.path=safe_path(self.directory_root,DATABASE,must_exist=True)
        if self.as_reported:
            registry=RegistryBundle.model_validate_json(json.dumps(metadata["registry"]))
            if bundle_digest(registry)!=self.as_reported.registry_sha256 or not self.financial_ready():
                raise ContractError("RETENTION_POLICY_PIN")
            self.coordinator=RetainedCoordinator(self.native,registry,None,None)
            self.coordinator.retention=metadata
        self._access(ctx,ref.source,"read")

    def _access(self,ctx,source,operation):
        if (source!=self.ref_scope.source or ctx.tenant_id!=source.tenant_id or ctx.source_tier!="public"
                or ctx.deadline.remaining_ms(now_ms=time.monotonic_ns()//1_000_000,clock_id="host-monotonic")==0
                or operation not in ("read","consume","verify","deliver")):
            raise ContractError("RETENTION_READ_SCOPE")
        metadata=getattr(self,"metadata",None)
        if metadata and not metadata["issued_utc_ms"]<=now_utc()<metadata["expires_utc_ms"]:
            raise ContractError("RETENTION_EXPIRED")
        if metadata and (ctx.request_id.root==metadata["execution"]["request_id"] or
                         ctx.authorizer_ref==metadata["execution"]["authorizer_ref"] or
                         ctx.semantic_policy.root!=metadata["execution"]["semantic_policy"]):
            raise ContractError("RETENTION_FRESH_GRANT_REQUIRED")
        authorize_root(self.base,self.ref_scope,ctx,self.auth,"retain-read")
        require_current_authorization(ctx,self.resource,"retain-read",self.auth)
        require_current_authorization(ctx,source.source_id.root,"read",self.auth)
        if metadata and metadata["approval"]:
            require_current_authorization(ctx,"retained-ocr-registry-"+metadata["approval"]["registry_sha256"],
                                          "retain-read",self.auth)

    authorize=_access

    def connect(self):
        # Read from exact sealed bytes. No DDL, promotion or publication is allowed.
        if file_pin(self.path,MAX_BYTES)!=self.metadata["inventory"][DATABASE]:
            raise ContractError("RETENTION_DEPENDENCY_PIN")
        db=sqlite3.connect(self.path.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=1)
        db.row_factory=sqlite3.Row
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db:
            yield db

    def pinned(self,db,ctx,ref,operation):
        if self.ref_scope!=ref:
            raise ContractError("RETENTION_STALE_SNAPSHOT")
        self._access(ctx,ref.source,operation)
        head=self.head(db,ref.source)
        if head is None or head["pin"]!=ref.sha256:
            raise ContractError("RETENTION_STALE_SNAPSHOT")
        return super().pinned(db,ctx,ref,operation)

    def verify_retained_receipt(self,ctx,ref,receipt,selection):
        """Audit receipt bytes and source dependencies under a fresh grant."""
        self._access(ctx,ref.source,"verify")
        with self.transaction() as db:
            row=db.execute("SELECT binding,artifact FROM agent_verified_receipts WHERE id=?",(receipt,)).fetchone()
            if row is None:
                raise ContractError("RECEIPT_UNAVAILABLE")
            binding=json.loads(row["binding"])
            if (binding["refs"]!=[ref.model_dump(mode="json")] or binding["selection"]!=selection_hash(selection)
                    or binding["verifier"]!=VERIFIER or digest(row["artifact"])!=binding["artifact_sha256"]
                    or binding.get("public_development")!=self.policy_pin):
                raise ContractError("RECEIPT_INVALID")
            self.verify_publication(db,ctx,ref,policy=binding["policy"] if self.as_reported else None,
                                    flow_policy=binding.get("flow_policy"))
            return dict(receipt=receipt,snapshot=ref.sha256,artifact_sha256=binding["artifact_sha256"],delivery=False)

    def verify_publication(self,db,ctx,ref,*,policy=None,flow_policy=None):
        OutputVerifier(self,initialize=False).check_sources(db,ctx,(ref,),policy=policy,flow_policy=flow_policy)
        body,regions,notes=self.projection(db,ctx,ref)
        if self.as_reported and self.as_reported.symbol_item is None:
            self.verify_reported_publication(db,ctx,ref,body)
        row=db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()
        evidence=json.loads(row["evidence"])
        parent=self.native.jobs.get(ctx,evidence["native_job"])
        result,_=self.native.read_rasters(ctx,parent)
        if parent.result_sha256!=evidence["native_sha256"] or [page.raster.sha256 for page in result.pages]!=evidence["rasters"]:
            raise ContractError("RETENTION_NATIVE_BINDING")
        indexed={doc["item"]:json.loads(doc["payload"]) for doc in db.execute(
            "SELECT item,payload FROM evidence_projection WHERE pin=?",(ref.sha256,))}
        if indexed!={doc["id"]:doc for doc in evidence_documents(body,regions,notes,ref)} or not db.execute(
                "SELECT 1 FROM acknowledgments WHERE pin=? AND consumer='m4-evidence-projection'",(ref.sha256,)).fetchone():
            raise ContractError("RETENTION_PROJECTION_REQUIRED")
        self._access(ctx,ref.source,"read")
        return body,regions


class JointRetainedReader:
    """Receipt workspace over two immutable, independently authorized seals."""

    def __init__(self,left,right,*,reported=None):
        a,b=left.ref_scope,right.ref_scope
        if (b.source.tenant_id!=a.source.tenant_id
                or a.source.sha256==b.source.sha256 or a.source.document_id==b.source.document_id
                or a.revision!=1 or b.revision!=1 or left.auth is not right.auth or left.profile!=right.profile):
            raise ContractError("RETENTION_JOINT_SCOPE")
        if reported is None and a.source.tenant_id.root!="synthetic":
            raise ContractError("RETENTION_JOINT_SCOPE")
        if reported is not None:
            if (not isinstance(reported,JointReportedRead) or a.source.tenant_id.root!="public-dev-vn"
                    or {a.source.sha256,b.source.sha256}!=VNM_B02_SOURCES or (a.source,b.source)!=reported.sources):
                raise ContractError("RETENTION_JOINT_SCOPE")
            for reader,period in zip((left,right),reported.periods,strict=True):
                approval=reader.as_reported
                if (approval is None or approval.source!=reader.ref_scope.source or approval.period!=period
                        or approval.entity!=reported.entity or approval.financial!=reported.financial
                        or approval.policy_sha256!=reported.flow_policy
                        or any(cell.reporting!=reported.reporting or cell.context.period!=period for cell in approval.cells)):
                    raise ContractError("RETENTION_JOINT_POLICY")
        self.stores={a:left,b:right}
        self.joint_reported=reported
        self.resource="retained-joint-"+fingerprint(dict(seals=sorted((ref.sha256,reader.seal) for ref,reader in self.stores.items()),
            policy=reported.model_dump(mode="json") if reported else None))
        self.profile=left.profile
        self.as_reported=self.public_development=self.checkpoint_fixture=None
        self.policy_pin=self.resource.removeprefix("retained-joint-")
        self.receipts=None

    def __enter__(self):
        self.receipts=sqlite3.connect(":memory:")
        self.receipts.row_factory=sqlite3.Row
        return self

    def __exit__(self,*exc):
        self.receipts.close()
        self.receipts=None

    @contextmanager
    def transaction(self):
        if self.receipts is None:
            raise ContractError("RETENTION_RECEIPT_WORKSPACE")
        with self.receipts:
            yield self.receipts

    def authorize_output(self,ctx,operation):
        if operation not in ("execute","verify","deliver"):
            raise ContractError("RETENTION_READ_SCOPE")
        self.authorize(ctx,next(iter(self.stores)).source,"read")

    def authorize(self,ctx,source,operation):
        if operation!="read" or not any(ref.source==source for ref in self.stores):
            raise ContractError("RETENTION_READ_SCOPE")
        reader=next(iter(self.stores.values()))
        require_current_authorization(ctx,self.resource,"retain-read",reader.auth)
        for ref,dependency in self.stores.items():
            dependency.authorize(ctx,ref.source,"read")

    def financial_ready(self):
        return all(reader.financial_ready() for reader in self.stores.values())

    def select(self,ctx,ref):
        if ref not in self.stores:
            raise ContractError("RETENTION_JOINT_SCOPE")
        reader=self.stores[ref]
        self.authorize(ctx,ref.source,"read")
        return reader

    def verify_selected_source(self,ctx,ref):
        reader=self.select(ctx,ref)
        with reader.transaction() as db:
            body,_=reader.verify_publication(db,ctx,ref,policy=reader.as_reported.output_policy if self.joint_reported else None,
                flow_policy=reader.as_reported.flow_policy_evidence() if self.joint_reported else None)
            if self.joint_reported:
                evidence=json.loads(db.execute("SELECT evidence FROM revisions WHERE pin=?",(ref.sha256,)).fetchone()[0])
                if (len(body["facts"])!=5 or {fact["concept"] for fact in body["facts"]}!={"Sales","Returns","Revenue","Cost","Gross"}
                        or len(evidence["rules"])!=2 or {(rule["rule"],rule["outcome"]) for rule in evidence["rules"]}
                            !={("B004.revenue","PASS"),("B004.gross","PASS")}):
                    raise ContractError("RETENTION_JOINT_PUBLICATION")
        return require_current_authorization(ctx,ref.source.source_id.root,"read",reader.auth).decision_ref

    def reported_approval(self,ref):
        if self.joint_reported is None or ref not in self.stores:
            raise ContractError("RETENTION_JOINT_SCOPE")
        return self.stores[ref].as_reported

    def projection(self,_db,ctx,ref):
        reader=self.select(ctx,ref)
        with reader.transaction() as db:
            return reader.projection(db,ctx,ref)

    def analytics_snapshot(self,ctx,ref):
        return self.select(ctx,ref).analytics_snapshot(ctx,ref)

    def read(self,ctx,ref):
        return self.select(ctx,ref).read(ctx,ref)


def purge_expired(base,ref,pin,ctx,authorizer):
    authorize_root(base,ref,ctx,authorizer,"retain-purge")
    require_current_authorization(ctx,"retained-"+ref.sha256,"retain-purge",authorizer)
    root=root_for(base,ref)
    metadata=load_marker(root,ref,pin)
    if now_utc()<metadata["expires_utc_ms"]:
        raise ContractError("RETENTION_NOT_EXPIRED")
    shutil.rmtree(root)
