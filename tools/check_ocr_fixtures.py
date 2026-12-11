"""Manual offline integrity check, never OCR execution or oracle regeneration."""
import hashlib
import json
from pathlib import Path
import re


def check(root):
    data=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    assert data['gold'] is False and data['holdout'] is False and data['split']=='development/regression'
    assert data['approval_status']=='UNREVIEWED' and data['reviewer_approval'] is None
    assert data['oracle'] and data['rights']
    assert hashlib.sha256((root/'expected.json').read_bytes()).hexdigest()==data['expected_sha256']
    seen=set()
    for r in data['records']:
        name=r['path'];assert re.fullmatch(r'[a-z]+\.(png|pdf)',name) and name not in seen
        seen.add(name);p=root/name
        assert p.is_file() and not p.is_symlink() and 0<p.stat().st_size==r['bytes']<=100_000
        assert hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256']
    assert 2<=len(seen)<=32
    return len(seen)


if __name__=='__main__':print(f'Checked {check(Path(__file__).resolve().parents[1]/"tests/fixtures/ocr")} authored OCR fixture inputs; no inference/Gold')
