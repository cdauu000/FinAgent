"""Compare annual FDIC BankFind net income without opening a publication authority."""
import argparse
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
import json
import sys

from finagent.contracts.base import ContractError, SAFE_INTEGER
from finagent.contracts.context import FlowPeriod, StockPeriod
from finagent.financial_analysis import comparable
from finagent.local_store import digest, strict_json


INPUT_LIMIT = 65_536


def annual_net_income(raw, certificate, prior_year, current_year):
    payload = strict_json(raw, INPUT_LIMIT)
    try:
        rows = payload["data"]
        index = payload["meta"]["index"]
        index_name = index["name"]
        index_time = index["createTimestamp"]
        if (not isinstance(rows, list) or not 2 <= len(rows) <= 32
                or type(payload["meta"]["total"]) is not int or payload["meta"]["total"] != len(rows)
                or not isinstance(index_name, str) or not index_name or len(index_name) > 128
                or not isinstance(index_time, str) or datetime.fromisoformat(index_time).utcoffset() != timedelta(0)):
            raise ContractError("FDIC_INCOMPLETE_RESPONSE")
        by_date = {}
        for entry in rows:
            row = entry["data"]
            stamp = row["REPDTE"]
            day = date.fromisoformat(stamp)
            if (stamp != day.strftime("%Y%m%d") or row["ID"] != f"{certificate}_{stamp}"
                    or (day.month, day.day) not in ((3, 31), (6, 30), (9, 30), (12, 31))):
                raise ContractError("FDIC_ROW_IDENTITY")
            if type(row["CERT"]) is not int or row["CERT"] != certificate or day in by_date:
                raise ContractError("FDIC_MIXED_OR_DUPLICATE_SCOPE")
            by_date[day] = row

        def point(year):
            closing = date(year, 12, 31)
            row = by_date.get(closing)
            if row is None:
                raise ContractError("FDIC_ANNUAL_OBSERVATION_MISSING")
            net_income, assets = row["NETINC"], row["ASSET"]
            if (any(type(value) is not int or abs(value) > SAFE_INTEGER for value in (net_income, assets))
                    or assets <= 0):
                raise ContractError("FDIC_INVALID_FINANCIAL_AMOUNT")
            period = FlowPeriod(start=date(year, 1, 1), end=closing, fiscal_year=year, period_type="annual", months=12)
            return period, dict(id=row["ID"], net_income=net_income, closing_assets=assets,
                                net_income_period=period.model_dump(mode="json"),
                                assets_period=StockPeriod(as_of=closing, fiscal_year=year).model_dump(mode="json"))

        prior, current = point(prior_year), point(current_year)
    except ContractError:
        raise
    except (KeyError, TypeError, ValueError):
        raise ContractError("FDIC_RESPONSE_CONTRACT") from None
    if not comparable((prior[0], current[0])):
        raise ContractError("INCOMPATIBLE_PERIOD_KIND")
    before, after = prior[1]["net_income"], current[1]["net_income"]
    delta = after - before
    percent = Fraction(delta * 100, before) if before > 0 else None
    return dict(provider="FDIC BankFind Suite /financials", certificate=certificate, scope="reporting-institution",
                index={"name": index_name, "createTimestamp": index_time},
                response_sha256=digest(raw), currency="USD", unit_multiplier=1000,
                prior=prior[1], current=current[1], net_income_delta=delta,
                net_income_change_percent=(format(Decimal(percent.numerator) / Decimal(percent.denominator), ".2f")
                                           if percent is not None else None),
                relative_reason=None if percent is not None else "NONPOSITIVE_BASE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("certificate", type=int)
    parser.add_argument("prior_year", type=int)
    parser.add_argument("current_year", type=int)
    args = parser.parse_args()
    try:
        result = annual_net_income(sys.stdin.buffer.read(INPUT_LIMIT + 1), args.certificate,
                                   args.prior_year, args.current_year)
    except ContractError as error:
        print(error.code, file=sys.stderr)
        raise SystemExit(2) from None
    print(json.dumps(result, sort_keys=True))
