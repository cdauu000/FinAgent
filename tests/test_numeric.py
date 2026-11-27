"""Synthetic values; expected arithmetic is independent of FinAgent."""
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest
from pydantic import ValidationError

from finagent.contracts.base import ContractError
from finagent.contracts.numeric import (
    NumericProfile, IntegerValue, DecimalValue, SourceNumber,
    parse_integer, parse_decimal, classify_token, checked_add,
    checked_multiply, checked_divide, format_display,
)

@pytest.fixture
def profile():
    return NumericProfile(
        profile_id="synthetic-numeric-v1", version="0.1.0", purpose="synthetic",
        max_integer_digits=24, precision=28, max_scale=8,
        max_abs="999999999999999999999999",
        max_token_chars=128, division_scale=6, calculation_rounding="HALF_EVEN",
        display_scale=2, display_rounding="HALF_UP",
    )

@pytest.mark.parametrize("raw,expected", [
    ("0",0),("-1",-1),("9007199254740993",9007199254740993),
    ("999999999999999999999999",999999999999999999999999),
])
def test_integer_exact_strings(profile,raw,expected):
    value=parse_integer(raw,profile)
    assert value.as_int()==expected
    assert value.model_dump(mode="json")=={"kind":"integer","value":raw}
    assert IntegerValue.model_validate_json(value.model_dump_json())==value

@pytest.mark.parametrize("bad",[True,False,1.0,Decimal("1"),"01","+1","1e3","1.0"," 1","1 ","1,000","1_000","NaN","Infinity",None])
def test_integer_rejects_coercion_and_malformed(profile,bad):
    with pytest.raises((ContractError,ValidationError)):
        parse_integer(bad,profile)

def test_bare_json_unsafe_integer_rejected(profile):
    assert parse_integer(2**53-1,profile).as_int()==2**53-1
    with pytest.raises(ContractError,match="UNSAFE_INTEGER"):
        parse_integer(2**53,profile)
    with pytest.raises(ValidationError):
        IntegerValue(value=1)

@pytest.mark.parametrize("raw,scale",[("0.1250",4),("-12.50",2),("0",0),("12.00000000",8)])
def test_decimal_scale_and_roundtrip(profile,raw,scale):
    value=parse_decimal(raw,profile)
    assert value.scale==scale and value.as_decimal()==Decimal(raw)
    assert DecimalValue.model_validate_json(value.model_dump_json())==value

@pytest.mark.parametrize("bad",[True,1.25,float("nan"),float("inf"),"NaN","Infinity","1e-2","01.2","1.",".5","1,2","-0","-0.00"])
def test_decimal_invalid(profile,bad):
    with pytest.raises((ContractError,ValidationError)):
        parse_decimal(bad,profile)

def test_bounds_and_intermediate_overflow(profile):
    for raw in ("1"*129,"1000000000000000000000000"):
        with pytest.raises(ContractError):
            parse_integer(raw,profile)
    with pytest.raises(ContractError,match="SCALE"):
        parse_decimal("0.123456789",profile)
    top=parse_decimal(profile.max_abs,profile)
    with pytest.raises(ContractError):
        checked_add(top,parse_decimal("1",profile),profile)
    with pytest.raises(ContractError):
        checked_multiply(top,parse_decimal("10",profile),profile)

def test_exact_arithmetic_ignores_ambient_decimal_context(profile):
    with localcontext() as ctx:
        ctx.prec=2
        result=checked_add(parse_decimal("1234.50",profile),parse_decimal("0.25",profile),profile)
        product=checked_multiply(parse_decimal("1.25",profile),parse_decimal("-4",profile),profile)
    assert result.as_decimal()==Decimal("1234.75")
    assert product.as_decimal()==Decimal("-5.00")

def test_arithmetic_ignores_ambient_exponent_bounds(profile):
    with localcontext() as ctx:
        ctx.prec=2
        ctx.Emax=2
        ctx.Emin=-2
        result=checked_add(parse_decimal("1234.50",profile),parse_decimal("0.25",profile),profile)
        product=checked_multiply(parse_decimal("0.0001",profile),parse_decimal("0.0001",profile),profile)
    assert result.value=="1234.75"
    assert product.value=="0.00000001"

@pytest.mark.parametrize("a,b,expected",[("1","8","0.125000"),("1","3","0.333333"),("-1","3","-0.333333"),("0","3","0.000000")])
def test_division_explicit_scale(profile,a,b,expected):
    result=checked_divide(parse_decimal(a,profile),parse_decimal(b,profile),profile)
    assert result.value.value==expected
    assert result.inexact==(Fraction(a)/Fraction(b)!=Fraction(expected))
    with pytest.raises(ContractError,match="DIVISION_BY_ZERO"):
        checked_divide(parse_decimal(a,profile),parse_decimal("0",profile),profile)

@pytest.mark.property
def test_integer_ring_against_python_and_fraction(profile):
    for a in range(-19,20):
        for b in (-7,0,13):
            x,y=parse_decimal(str(a),profile),parse_decimal(str(b),profile)
            assert checked_add(x,y,profile).as_decimal()==Decimal(a+b)
            assert Fraction(checked_multiply(x,y,profile).value)==Fraction(a)*Fraction(b)

@pytest.mark.parametrize("token,mark,presence",[
    ("0","NUMERIC","EXPLICIT_ZERO"),("-7","NUMERIC","NEGATIVE"),
    ("-","DASH","ABSENT"),("","BLANK","ABSENT"),(None,"MISSING","ABSENT"),
    ("?","UNREADABLE","ABSENT"),("1..2","INVALID","ABSENT"),
])
def test_source_marks(profile,token,mark,presence):
    result=classify_token(token,profile,measure="amount")
    assert (result.mark,result.presence)==(mark,presence)
    assert (result.value is None)==(presence=="ABSENT")

def test_source_precision_not_invented(profile):
    source=SourceNumber(mark="NUMERIC",presence="PRESENT",raw_text="12.3",
                        value=parse_decimal("12.3",profile),precision_kind="rounded",display_increment="0.1")
    assert source.value.value=="12.3"
    assert format_display(source.value,profile)=="12.30"
    assert source.value.value=="12.3" and source.display_increment=="0.1"
    with pytest.raises(ValidationError):
        SourceNumber(mark="DASH",presence="EXPLICIT_ZERO",raw_text="-",value=parse_integer("0",profile),
                     precision_kind="exact",display_increment="0")

def test_profile_is_explicit_and_not_production_approval(profile):
    assert profile.purpose=="synthetic"
    with pytest.raises(ValidationError):
        NumericProfile.model_validate({"profile_id":"missing-policy"})
    with pytest.raises(ValidationError):
        profile.precision=1
