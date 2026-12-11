"""Immutable run outputs and historical baseline checks for manual M5 execution."""
from datetime import datetime,timezone
import hashlib
import json
import uuid

from finagent.local_store import safe_path


def new_run(repo, milestone):
    if milestone not in ("m3","m4","m5","m6","m7"):
        raise ValueError("Unsupported evidence root")
    relative=f"artifacts/{milestone}/runs"
    safe_path(repo,relative).mkdir(parents=True,exist_ok=True)
    name=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex
    path=safe_path(repo,relative+"/"+name)
    path.mkdir()
    return path


def baseline(repo):
    def load(relative):
        return json.loads(safe_path(repo,relative,must_exist=True).read_bytes())
    records={}
    m3=load("artifacts/m3/CHANGED_FILES.json")
    m4=load("artifacts/m4/CHANGED_FILES.json")
    groups=(load("artifacts/ocr/CAPABILITY_HANDOFF_CHECKS.json")["checks"],m3["evidence"],m4["evidence"],
            [r for r in m3["changed_files"]+m4["changed_files"] if r["path"] in
             {"schemas/draft/SnapshotRef.schema.json","schemas/draft/MultiPeriodSnapshotManifest.schema.json"}])
    for group in groups:
        for record in group:
            key=record["path"]
            if key in records and records[key]!=record["sha256"]:
                raise ValueError("Conflicting baseline record: "+key)
            records[key]=record["sha256"]
    return records


def m6_baseline(repo):
    records=baseline(repo)
    m5=json.loads(safe_path(repo,"artifacts/m5/CHANGED_FILES.json",must_exist=True).read_bytes())
    for record in m5["evidence"]+[r for r in m5["changed_files"] if r["path"].startswith("schemas/")]:
        path=record["path"]
        if path in records and records[path]!=record["sha256"]:
            raise ValueError("Conflicting M5 baseline record: "+path)
        records[path]=record["sha256"]
    return records


def m7_baseline(repo):
    records=m6_baseline(repo)
    # The index is versioned forward. Its prior digest remains in M5 evidence;
    # every pre-existing schema snapshot is still checked byte-for-byte.
    records.pop("schemas/manifest.json")
    manifest=json.loads(safe_path(repo,"artifacts/m6/CHANGED_FILES.json",must_exist=True).read_bytes())
    for record in manifest["evidence"]:
        path=record["path"]
        if path in records and records[path]!=record["sha256"]:
            raise ValueError("Conflicting M6 baseline record: "+path)
        records[path]=record["sha256"]
    return records


def check_baseline(repo,records):
    mismatches=[]
    for relative,expected in records.items():
        try:
            # Baseline inventory includes approved M2 artifacts outside the repository.
            path=repo/relative
            with path.open("rb") as handle:
                actual=hashlib.file_digest(handle,"sha256").hexdigest()
            if actual!=expected:
                mismatches.append(relative)
        except OSError:
            mismatches.append(relative)
    return mismatches


def save(run,name,record):
    path=safe_path(run,name)
    with path.open("x",encoding="utf-8") as handle:
        handle.write(json.dumps(record,indent=2,ensure_ascii=True)+"\n")
