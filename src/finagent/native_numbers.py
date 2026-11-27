"""Explicit locale normalization; geometry/context must supply roles, never admission."""
import re
from .contracts.base import ContractError
from .contracts.native import LocaleProfile, NormalizedToken, Role
from .contracts.numeric import NumericProfile, SourceNumber, parse_decimal, parse_integer


def role_candidates(raw: str) -> tuple[Role,...]:
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}",raw):return ("date","metadata")
    if re.fullmatch(r"\d+\s+(months?|days?|years?)",raw,re.I):return ("duration","metadata")
    if re.fullmatch(r"0\d+",raw):return ("statement_code","note_reference","count")
    if re.fullmatch(r"\d+\.\d+",raw):return ("note_reference","amount","ratio")
    if raw.endswith("%"):return ("ratio",)
    if re.fullmatch(r"[()\-+\d.,]+",raw):return ("amount","count","statement_code")
    return ("metadata",)


def normalize(raw: str | None, *, role: Role, locale: LocaleProfile, profile: NumericProfile) -> NormalizedToken:
    if raw is not None and type(raw) is not str:raise ContractError("INVALID_NUMERIC_TYPE")
    if raw is not None and len(raw)>min(4096,profile.max_token_chars):raise ContractError("TOKEN_LIMIT")
    def answer(status,number=None,*reasons):
        return NormalizedToken(raw_text=raw,role=role,status=status,number=number,reasons=reasons)
    def mark(kind,code=None):
        return SourceNumber(mark=kind,presence="ABSENT",raw_text=raw,value=None,
                            precision_kind="unknown",display_increment=None,issue_code=code)
    if role not in ("amount","ratio","count"):
        return answer("UNSUPPORTED" if role in ("unknown","per_share") else "METADATA",None,"ROLE_PRESERVED")
    token=raw.strip() if raw is not None else None
    kind="MISSING" if token is None else "BLANK" if token=="" else "DASH" if token in ("-","\u2013","\u2014") else "UNREADABLE" if token=="?" else "N_A" if token=="N/A" else None
    if kind:return answer("MARK",mark(kind))
    assert token is not None
    negative=False
    if token.startswith("(") and token.endswith(")") and locale.parentheses_negative:
        negative=True;token=token[1:-1]
        if token.startswith(("-","+")):return answer("INVALID",mark("INVALID","DOUBLE_SIGN"),"DOUBLE_SIGN")
    elif token.startswith(("-","+")):
        negative=token[0]=="-";token=token[1:]
    percent=token.endswith("%")
    if percent:
        if role!="ratio":return answer("UNSUPPORTED",mark("INVALID","MEASURE_MISMATCH"),"MEASURE_MISMATCH")
        token=token[:-1]
    group,decimal=(".",",") if locale.locale=="vi-VN" else (",",".")
    parts=token.split(decimal)
    if len(parts)>2:return answer("INVALID",mark("INVALID","INVALID_SEPARATOR"),"INVALID_SEPARATOR")
    whole=parts[0];fraction=parts[1] if len(parts)==2 else ""
    if group in whole:
        if not re.fullmatch(r"[1-9][0-9]{0,2}(?:"+re.escape(group)+r"[0-9]{3})+",whole):
            return answer("AMBIGUOUS",mark("INVALID","AMBIGUOUS_GROUPING"),"AMBIGUOUS_GROUPING")
        whole=whole.replace(group,"")
    if (not re.fullmatch(r"0|[1-9][0-9]*",whole) or (len(parts)==2 and not re.fullmatch(r"[0-9]+",fraction))):
        return answer("INVALID",mark("INVALID","INVALID_LOCALE_TOKEN"),"INVALID_LOCALE_TOKEN")
    if role in ("amount","count") and fraction:
        return answer("UNSUPPORTED",mark("INVALID","FRACTIONAL_INTEGER_MEASURE"),"FRACTIONAL_INTEGER_MEASURE")
    if percent:
        digits=whole+fraction;scale=len(fraction)+2;digits=digits.zfill(scale+1)
        whole=str(int(digits[:-scale]));fraction=digits[-scale:]
    canonical=("-" if negative else "")+whole+("."+fraction if fraction else "")
    try:
        value=parse_integer(canonical,profile) if role in ("amount","count") else parse_decimal(canonical,profile)
    except ContractError as error:
        return answer("INVALID",mark("INVALID",str(error)),str(error))
    number=SourceNumber(mark="NUMERIC",presence="EXPLICIT_ZERO" if value.value in ("0","0.0","0.00") or not value.value.strip("0.") else "NEGATIVE" if negative else "PRESENT",
                        raw_text=raw,value=value,precision_kind="unknown",display_increment=None)
    return answer("NUMERIC",number)
