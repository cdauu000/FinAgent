"""Manual offline integrity/oracle check of committed M1 synthetic fixtures."""
import hashlib
import json
from pathlib import Path
import re


def check(root):
    manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    assert manifest["gold"] is False and manifest["holdout"] is False
    assert manifest["approval_status"]=="UNREVIEWED" and manifest["reviewer_approval"] is None
    assert manifest["split"]=="development/regression" and manifest["oracle"]
    assert hashlib.sha256((root/"expected.json").read_bytes()).hexdigest()==manifest["expected_sha256"]
    seen=set()
    for record in manifest["records"]:
        name=record["path"]
        assert re.fullmatch(r"[a-z0-9-]+\.pdf",name) and name not in seen
        seen.add(name);path=root/name
        assert not path.is_symlink() and 0<record["bytes"]<64_000
        data=path.read_bytes();assert len(data)==record["bytes"] and hashlib.sha256(data).hexdigest()==record["sha256"]
    assert len(seen)>=10 and len(seen)<=16
    assert {p.name for p in root.glob("*.pdf")}==seen
    return len(seen)


if __name__=="__main__":
    print(f"Validated {check(Path(__file__).resolve().parents[1]/'tests/fixtures/native')} tiny synthetic PDFs; not Gold/holdout")
