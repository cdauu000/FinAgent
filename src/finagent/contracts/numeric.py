"""Finite numeric primitives; no financial formulas, admission or production profile."""
from __future__ import annotations

import re
from decimal import Context, Decimal, Inexact, Rounded, localcontext
from fractions import Fraction
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from .base import ContractError, FrozenModel, IdText, SAFE_INTEGER, ShortText, VersionText

# Transport ceilings are implementation limits of this draft, not calibrated financial policy.
IntegerText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=4096,
                                                pattern=r"^-?(0|[1-9][0-9]*)$")]
DecimalText = Annotated[str, StringConstraints(strict=True, min_length=1, max_length=4096,
                                                pattern=r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")]
Limit = Annotated[int, Field(strict=True, ge=1, le=1024)]
Scale = Annotated[int, Field(strict=True, ge=0, le=1024)]
Rounding = Literal["HALF_EVEN", "HALF_UP"]


def _reject_negative_zero(raw: str) -> str:
    if raw.startswith("-") and Decimal(raw).is_zero():
        raise ValueError("Canonical negative zero is not allowed")
    return raw


class IntegerValue(FrozenModel):
    kind: Literal["integer"] = "integer"
    value: IntegerText

    @field_validator("value")
    @classmethod
    def canonical_zero(cls, value: str) -> str:
        return _reject_negative_zero(value)

    def as_int(self) -> int:
        return int(self.value)


class DecimalValue(FrozenModel):
    kind: Literal["decimal"] = "decimal"
    value: DecimalText
    scale: Scale

    @field_validator("value")
    @classmethod
    def canonical_zero(cls, value: str) -> str:
        return _reject_negative_zero(value)

    @model_validator(mode="after")
    def correct_scale(self) -> Self:
        if self.scale != (len(self.value.split(".")[1]) if "." in self.value else 0):
            raise ValueError("Scale must preserve the exact serialized fractional digits")
        return self

    def as_decimal(self) -> Decimal:
        return Decimal(self.value)


class NumericProfile(FrozenModel):
    profile_id: IdText
    version: VersionText
    purpose: Literal["synthetic", "development"]
    max_integer_digits: Limit
    precision: Limit
    max_scale: Scale
    max_abs: DecimalText
    max_token_chars: Annotated[int, Field(strict=True, ge=1, le=4096)]
    division_scale: Scale
    calculation_rounding: Rounding
    display_scale: Scale
    display_rounding: Rounding

    @model_validator(mode="after")
    def coherent(self) -> Self:
        magnitude = Decimal(self.max_abs)
        if (magnitude <= 0 or self.division_scale > self.max_scale
                or self.precision < self.max_integer_digits
                or len(self.max_abs) > self.max_token_chars
                or max(1, magnitude.adjusted()+1) > self.max_integer_digits
                or max(0, -magnitude.as_tuple().exponent) > self.max_scale):
            raise ValueError("Inconsistent finite numeric profile")
        return self


def _raw(raw: object, profile: NumericProfile, *, integer: bool) -> str:
    if type(raw) is int and integer:
        if abs(raw) > SAFE_INTEGER:
            raise ContractError("UNSAFE_INTEGER")
        raw = str(raw)
    if type(raw) is not str:
        raise ContractError("INVALID_NUMERIC_TYPE")
    if len(raw) > profile.max_token_chars:
        raise ContractError("TOKEN_LIMIT")
    return raw


def _check(value: Decimal, profile: NumericProfile) -> None:
    if not value.is_finite():
        raise ContractError("NONFINITE")
    if max(0, -value.as_tuple().exponent) > profile.max_scale:
        raise ContractError("SCALE_EXCEEDED")
    if len(value.as_tuple().digits) > profile.precision:
        raise ContractError("PRECISION_EXCEEDED")
    if max(1, value.adjusted()+1) > profile.max_integer_digits:
        raise ContractError("INTEGER_DIGITS_EXCEEDED")
    if value.copy_abs() > Decimal(profile.max_abs):
        raise ContractError("MAGNITUDE_OVERFLOW")


def parse_integer(raw: object, profile: NumericProfile) -> IntegerValue:
    text = _raw(raw, profile, integer=True)
    if not re.fullmatch(r"-?(0|[1-9][0-9]*)", text) or text == "-0":
        raise ContractError("INVALID_INTEGER")
    value = Decimal(text)
    _check(value, profile)
    return IntegerValue(value=text)


def parse_decimal(raw: object, profile: NumericProfile) -> DecimalValue:
    text = _raw(raw, profile, integer=False)
    if not re.fullmatch(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?", text):
        raise ContractError("INVALID_DECIMAL")
    value = Decimal(text)
    if value.is_signed() and value.is_zero():
        raise ContractError("INVALID_NEGATIVE_ZERO")
    _check(value, profile)
    return DecimalValue(value=text, scale=max(0, -value.as_tuple().exponent))


def _exact_result(a: DecimalValue, b: DecimalValue, profile: NumericProfile,
                  operation: Literal["add", "multiply"]) -> DecimalValue:
    x, y = a.as_decimal(), b.as_decimal()
    _check(x, profile)
    _check(y, profile)
    with localcontext(Context(prec=2*profile.precision+2*profile.max_scale+4,
                              Emin=-4096,Emax=4096)) as ctx:
        # Enough bounded precision for an exact sum/product; never inherit ambient rounding.
        ctx.prec = 2*profile.precision + 2*profile.max_scale + 4
        ctx.traps[Inexact] = True
        ctx.traps[Rounded] = True
        result = x+y if operation == "add" else x*y
        if result.is_zero():
            result = result.copy_abs()  # Derived zero has no source sign to preserve.
    _check(result, profile)
    return parse_decimal(format(result, "f"), profile)


def checked_add(a: DecimalValue, b: DecimalValue, profile: NumericProfile) -> DecimalValue:
    return _exact_result(a, b, profile, "add")


def checked_multiply(a: DecimalValue, b: DecimalValue, profile: NumericProfile) -> DecimalValue:
    return _exact_result(a, b, profile, "multiply")


class DivisionResult(FrozenModel):
    value: DecimalValue
    inexact: bool
    rounded: bool


def _round_fraction(value: Fraction, scale: int, rounding: Rounding) -> str:
    numerator = abs(value.numerator)*10**scale
    q, remainder = divmod(numerator, value.denominator)
    double = remainder*2
    if double > value.denominator or (double == value.denominator and
            (rounding == "HALF_UP" or q % 2 == 1)):
        q += 1
    sign = "-" if value < 0 and q else ""
    digits = str(q).zfill(scale+1)
    return sign + (digits[:-scale]+"."+digits[-scale:] if scale else digits)


def checked_divide(a: DecimalValue, b: DecimalValue, profile: NumericProfile) -> DivisionResult:
    x, y = a.as_decimal(), b.as_decimal()
    _check(x, profile)
    _check(y, profile)
    if y.is_zero():
        raise ContractError("DIVISION_BY_ZERO")
    exact = Fraction(x)/Fraction(y)
    # Exact rational magnitude before rounding: no clamp into the domain at a boundary.
    if abs(exact) > Fraction(Decimal(profile.max_abs)):
        raise ContractError("MAGNITUDE_OVERFLOW")
    text = _round_fraction(exact, profile.division_scale, profile.calculation_rounding)
    value = parse_decimal(text, profile)
    inexact = Fraction(text) != exact
    return DivisionResult(value=value, inexact=inexact, rounded=inexact)


def format_display(value: IntegerValue | DecimalValue, profile: NumericProfile) -> str:
    raw = Decimal(value.value)
    _check(raw, profile)
    return _round_fraction(Fraction(raw), profile.display_scale, profile.display_rounding)


class SourceNumber(FrozenModel):
    mark: Literal["NUMERIC", "DASH", "BLANK", "MISSING", "UNREADABLE", "INVALID", "N_A"]
    presence: Literal["PRESENT", "EXPLICIT_ZERO", "NEGATIVE", "ABSENT"]
    raw_text: ShortText | None
    value: IntegerValue | DecimalValue | None
    precision_kind: Literal["exact", "rounded", "unknown"]
    display_increment: DecimalText | None
    issue_code: IdText | None = None

    @model_validator(mode="after")
    def source_semantics(self) -> Self:
        if self.mark=="NUMERIC" and (not self.raw_text or self.raw_text in ("-","\u2014","?","N/A")):
            raise ValueError("Numeric source cannot invent a value from an absent source mark")
        if self.mark=="MISSING" and self.raw_text is not None:
            raise ValueError("Missing source text must remain absent")
        if self.mark=="BLANK" and (self.raw_text is None or self.raw_text.strip()!=""):
            raise ValueError("Blank source text must remain blank")
        if self.mark=="INVALID" and self.issue_code is None:
            raise ValueError("Invalid numeric token requires a safe issue code")
        if self.mark!="INVALID" and self.issue_code is not None:
            raise ValueError("Valid source mark cannot hide a normalization error")
        if (self.mark == "NUMERIC") != (self.value is not None):
            raise ValueError("Only a numeric source mark may carry a numeric value")
        if self.value is None:
            if self.presence != "ABSENT":
                raise ValueError("Missing mark is not a numeric zero")
        else:
            value = Decimal(self.value.value)
            expected = "EXPLICIT_ZERO" if value.is_zero() else "NEGATIVE" if value < 0 else "PRESENT"
            if self.presence != expected:
                raise ValueError("Presence must match the source numeric value")
        if self.precision_kind == "rounded":
            if self.display_increment is None or Decimal(self.display_increment) <= 0:
                raise ValueError("Rounded source needs its positive display increment")
        elif self.precision_kind == "exact":
            if self.display_increment != "0":
                raise ValueError("Exact source increment is zero")
        elif self.display_increment is not None:
            raise ValueError("Unknown precision cannot invent an increment")
        return self


def classify_token(raw: object, profile: NumericProfile, *, measure: str) -> SourceNumber:
    """M0 canonical-token classifier, NOT a locale/grouping/OCR normalizer."""
    if measure not in ("amount", "count", "ratio"):
        raise ContractError("UNSUPPORTED_MEASURE")
    if raw is not None and type(raw) is not str:
        raise ContractError("INVALID_NUMERIC_TYPE")
    if raw is not None and len(raw) > profile.max_token_chars:
        raise ContractError("TOKEN_LIMIT")
    marks = {None: "MISSING", "": "BLANK", "-": "DASH", "\u2014": "DASH", "?": "UNREADABLE", "N/A": "N_A"}
    if raw in marks:
        return SourceNumber(mark=marks[raw], presence="ABSENT", raw_text=raw, value=None,
                            precision_kind="unknown", display_increment=None)
    try:
        value = parse_decimal(raw, profile) if measure == "ratio" else parse_integer(raw, profile)
    except ContractError as error:
        return SourceNumber(mark="INVALID", presence="ABSENT", raw_text=raw, value=None,
                            precision_kind="unknown", display_increment=None, issue_code=error.code)
    number = Decimal(value.value)
    presence = "EXPLICIT_ZERO" if number.is_zero() else "NEGATIVE" if number < 0 else "PRESENT"
    # Lexical digits alone do not prove source precision. Caller must supply source evidence.
    return SourceNumber(mark="NUMERIC", presence=presence, raw_text=raw, value=value,
                        precision_kind="unknown", display_increment=None)
