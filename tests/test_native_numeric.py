"""Locale and roles are explicit; source tokens remain unchanged."""
import pytest
from finagent.native_numbers import normalize, role_candidates
from finagent.contracts.native import LocaleProfile
from test_numeric import profile


@pytest.mark.parametrize("raw,role,expected",[("1.234.567","amount","1234567"),("(1.234)","amount","-1234"),
    ("-250","amount","-250"),("+0","amount","0"),("12,50","ratio","12.50"),("12,5%","ratio","0.125"),
    ("001","statement_code",None),("01.2","note_reference",None),("01/02/2026","date",None)])
def test_locale_exactness_and_roles(raw,role,expected,profile):
    result=normalize(raw,role=role,locale=LocaleProfile(locale="vi-VN"),profile=profile)
    assert result.raw_text==raw
    assert (result.number.value.value if result.number and result.number.value else None)==expected
    if role=="statement_code":assert result.status=="METADATA"


@pytest.mark.parametrize("raw,status",[("-","DASH"),("\u2014","DASH"),("","BLANK"),("  ","BLANK"),
                                      (None,"MISSING"),("?","UNREADABLE"),("0","NUMERIC")])
def test_marks_never_invent_zero(raw,status,profile):
    r=normalize(raw,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
    assert r.raw_text==raw and r.number.mark==status
    assert (r.number.value is not None)==(status=="NUMERIC")


@pytest.mark.parametrize("raw",["1,234.56","1.23","1e5","NaN","-0","9999999999999999999999999999999999999999"])
def test_unsupported_and_overflow(raw,profile):
    r=normalize(raw,role="amount",locale=LocaleProfile(locale="vi-VN"),profile=profile)
    assert r.status in ("INVALID","AMBIGUOUS") and r.number.value is None and r.raw_text==raw


def test_role_candidates_do_not_assume_money():
    assert "statement_code" in role_candidates("001")
    assert "date" in role_candidates("01/02/2026")
    assert "note_reference" in role_candidates("01.2")
    assert "duration" in role_candidates("3 months")
