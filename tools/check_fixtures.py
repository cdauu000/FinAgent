"""Validate the authored M0 fixture manifest without labeling or evaluating documents."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


class FixtureError(ValueError):
    """Safe failure of development fixture/oracle provenance."""


_FIELDS = {
    "manifest_version","fixture_id","classification","origin","rights","is_gold","is_holdout",
    "approval_status","reviewer_approval","files","input_file","expected_file","oracle_method",
    "oracle_derivation","known_limits","capabilities","tests",
}


def check_manifest(root: Path) -> dict:
    root=root.resolve()
    try:
        raw=(root/"manifest.json").read_bytes()
        if len(raw)>65536:
            raise FixtureError("MANIFEST_LIMIT")
        manifest=json.loads(raw)
        if not isinstance(manifest,dict) or set(manifest)!=_FIELDS:
            raise FixtureError("MANIFEST_FIELDS")
        if (manifest["manifest_version"]!="0.1.0" or manifest["origin"]!="synthetic_authored"
                or manifest["classification"] not in ("development","regression")
                or manifest["is_gold"] is not False or manifest["is_holdout"] is not False
                or manifest["approval_status"]!="UNREVIEWED" or manifest["reviewer_approval"] is not None):
            raise FixtureError("FIXTURE_AUTHORITY")
        for name in ("fixture_id","rights","oracle_method"):
            if type(manifest[name]) is not str or not 1<=len(manifest[name])<=4096:
                raise FixtureError("FIXTURE_METADATA")
        for name in ("oracle_derivation","known_limits","capabilities","tests"):
            if (type(manifest[name]) is not list or not 1<=len(manifest[name])<=256
                    or any(type(s) is not str or not 1<=len(s)<=4096 for s in manifest[name])):
                raise FixtureError("FIXTURE_METADATA")
        records=manifest["files"]
        if type(records) is not list or not 2<=len(records)<=32:
            raise FixtureError("FIXTURE_FILE_LIMIT")
        seen=set()
        for record in records:
            if type(record) is not dict or set(record)!={"path","sha256"}:
                raise FixtureError("FIXTURE_RECORD")
            name=record["path"]
            if (type(name) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",name)
                    or name in (".","..") or name in seen):
                raise FixtureError("FIXTURE_PATH")
            seen.add(name)
            target=(root/name).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise FixtureError("FIXTURE_PATH")
            if type(record["sha256"]) is not str or not re.fullmatch(r"[a-f0-9]{64}",record["sha256"]):
                raise FixtureError("FIXTURE_DIGEST")
            if target.stat().st_size>1048576:
                raise FixtureError("FIXTURE_SIZE")
            if hashlib.sha256(target.read_bytes()).hexdigest()!=record["sha256"]:
                raise FixtureError("FIXTURE_HASH")
        if (manifest["input_file"]==manifest["expected_file"] or
                manifest["input_file"] not in seen or manifest["expected_file"] not in seen):
            raise FixtureError("ORACLE_SEPARATION")
        return manifest
    except (OSError,UnicodeError,json.JSONDecodeError,TypeError,KeyError) as exc:
        raise FixtureError("INVALID_FIXTURE_MANIFEST") from exc


def main() -> int:
    root=Path(__file__).resolve().parents[1]
    try:
        manifest=check_manifest(root/"tests/fixtures")
    except FixtureError as exc:
        print(str(exc))
        return 1
    print("Validated synthetic fixture manifest "+manifest["fixture_id"]+"; not Gold/holdout")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
