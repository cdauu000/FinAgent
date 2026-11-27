import hashlib
import json
from pathlib import Path

import pytest

from finagent.contracts.geometry import Affine
from finagent.contracts.numeric import parse_integer,parse_decimal,checked_add,checked_multiply,checked_divide
from finagent.registry import load_registry_json
from tools.check_fixtures import check_manifest, FixtureError

ROOT=Path(__file__).resolve().parents[1]

def test_manifest_and_independent_oracles():
    manifest=check_manifest(ROOT/"tests/fixtures")
    assert not manifest["is_gold"] and not manifest["is_holdout"]
    inputs=json.loads((ROOT/"tests/fixtures/inputs.json").read_text())
    expected=json.loads((ROOT/"tests/fixtures/expected.json").read_text())
    registry=load_registry_json((ROOT/"config/foundation.synthetic.json").read_bytes())
    profile=registry.bundle.numeric_profile("synthetic-numeric-v1")
    assert {c["id"] for c in inputs["numeric_cases"]}==set(expected["numeric_cases"])
    for case in inputs["numeric_cases"]:
        target=expected["numeric_cases"][case["id"]]
        if case["operation"]=="integer":
            assert parse_integer(case["raw"],profile).value==target["value"]
        else:
            a,b=parse_decimal(case["a"],profile),parse_decimal(case["b"],profile)
            if case["operation"]=="add":value=checked_add(a,b,profile).value
            elif case["operation"]=="multiply":value=checked_multiply(a,b,profile).value
            else:
                result=checked_divide(a,b,profile)
                value=result.value.value
                assert result.inexact==target["inexact"]
            assert value==target["value"]
    for case in inputs["geometry_cases"]:
        t=Affine.rotation(case["rotation"],width=case["width"],height=case["height"])
        assert t.apply(*case["point"])==tuple(expected["geometry_cases"][case["id"]])

@pytest.mark.security
@pytest.mark.parametrize("mutation",["outside","absolute","hash","same-oracle","fake-gold","extra","duplicate","bad-json"])
def test_fixture_manifest_rejects_unsafe_or_forged_metadata(tmp_path,mutation):
    source=ROOT/"tests/fixtures"
    for name in ("manifest.json","inputs.json","expected.json"):
        (tmp_path/name).write_bytes((source/name).read_bytes())
    data=json.loads((tmp_path/"manifest.json").read_text())
    if mutation=="outside":data["files"][0]["path"]="../outside"
    elif mutation=="absolute":data["files"][0]["path"]="C:/private-file"
    elif mutation=="hash":data["files"][0]["sha256"]="0"*64
    elif mutation=="same-oracle":data["expected_file"]=data["input_file"]
    elif mutation=="fake-gold":data["is_gold"]=True
    elif mutation=="extra":data["execute"]="os.system"
    elif mutation=="duplicate":data["files"].append(data["files"][0])
    else:
        (tmp_path/"manifest.json").write_text("{}")
        with pytest.raises(FixtureError):check_manifest(tmp_path)
        return
    (tmp_path/"manifest.json").write_text(json.dumps(data))
    with pytest.raises(FixtureError):check_manifest(tmp_path)
