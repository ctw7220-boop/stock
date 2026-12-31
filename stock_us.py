"""Read-only US chart API adapter. Prices remain in USD; timestamps are UTC epoch seconds."""
import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import math

ET = ZoneInfo("America/New_York")
EXCHANGES = {"NASDAQ": "ND", "NYSE": "NY", "AMEX": "NA", "ND": "ND", "NY": "NY", "NA": "NA"}
CODE_PATTERN = r"[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]+)?"

def valid_us_code(code):
    return isinstance(code, str) and len(code) <= 10 and re.fullmatch(CODE_PATTERN, code) is not None

def exchange_code(exchange):
    code = EXCHANGES.get(str(exchange).upper())
    if not code:
        raise ValueError("미국 종목 exchange: NASDAQ, NYSE, AMEX 중 선택")
    return code

def _row(raw, fields):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (list, tuple)) and len(raw) >= len(fields):
        return dict(zip(fields, raw))
    raise ValueError("미국 API 응답 행 형식 오류")

class DailyRowError(ValueError):
    """A safe error label; does not include raw response values."""

def _num(row, name):
    value = row.get(name)
    if value is None or str(value).strip() == "":
        raise ValueError("미국 API 응답에 필수 필드 없음: " + name)
    try:
        n = abs(float(str(value).replace(",", "").strip()))
    except (ValueError, TypeError, OverflowError):
        raise ValueError("미국 API 숫자 형식 오류: " + name) from None
    if not math.isfinite(n):
        raise ValueError("미국 API 응답 숫자 오류: " + name)
    return n

def _candle(row, time, volume_key):
    c = {"time": time, "open": _num(row,"open_pric"), "high": _num(row,"high_pric"),
         "low": _num(row,"low_pric"), "close": _num(row,"cur_prc"), "volume": int(_num(row,volume_key))}
    if min(c["open"], c["high"], c["low"], c["close"]) <= 0 or c["low"] > min(c["open"], c["close"]) or c["high"] < max(c["open"], c["close"]):
        raise ValueError("미국 API 가격 범위 오류")
    return c

DAILY_FIELDS = ("cur_prc","pred_pre","flu_rt","acc_trde_qty","acc_trde_prica","open_pric","high_pric","low_pric","dt","upd_stkpc_tp","upd_rt")
MINUTE_FIELDS = ("cur_prc","trde_qty","open_pric","high_pric","low_pric","cntr_tm","bus_dt","upd_stkpc_tp","upd_rt")

def _daily_date(value):
    # Daily date or dated timestamp only. No guessed day, no local timezone conversion.
    text = str(value or "").strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d", "%Y%m%d%H%M%S",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None

def parse_daily(raw):
    try:
        r = _row(raw, DAILY_FIELDS)
    except ValueError:
        raise DailyRowError("행 구조 오류") from None
    # Kiwoom added bus_dt to daily responses in Dec 2026. Prefer valid
    # business date in named responses; fall back to the legacy date.
    day = _daily_date(r.get("bus_dt")) or _daily_date(r.get("dt"))
    # Positional legacy rows use index 8 for dt. With an added date field,
    # keep that layout and accept adjacent date fields if the legacy dt is invalid.
    if not day and isinstance(raw, (list, tuple)) and len(raw) >= 12:
        day = _daily_date(raw[9]) or _daily_date(raw[-1])
    if not day:
        raise DailyRowError("영업일자(bus_dt/dt) 형식 오류")
    try:
        return _candle(r, day, "acc_trde_qty")
    except ValueError as exc:
        # _num/_candle only raise our fixed labels, no data values.
        raise DailyRowError(f"{day}: {exc}") from None


def parse_minute(raw, bar_zone=ET):
    r = _row(raw, MINUTE_FIELDS)
    t = re.sub(r"[-: T]", "", str(r["cntr_tm"]))
    if len(t) in (4,6):
        t = str(r["bus_dt"]).replace("-","") + t
    if len(t) == 12:
        t += "00"
    dt = datetime.strptime(t, "%Y%m%d%H%M%S").replace(tzinfo=bar_zone)
    return _candle(r, int(dt.timestamp()), "trde_qty")

def fetch_daily(client, code, exchange, start, end):
    body = {"stex_tp": exchange_code(exchange), "stk_cd": code, "strt_dt": end.replace("-",""),
            "upd_stkpc_tp": "1", "exrt_appl_tp": "0"}
    raw = client._post_paged("usa06012", body, "result_list", max_pages=30, path="/api/us/chart")
    parsed = {}
    invalid = 0
    samples = []
    for row in raw:
        try:
            candle = parse_daily(row)
        except DailyRowError as exc:
            invalid += 1
            if len(samples) < 5:
                samples.append(str(exc))
            continue
        if start <= candle["time"] <= end:
            parsed[candle["time"]] = candle
    if invalid:
        print(f"::warning::{code} 일봉 응답 {len(raw)}행 중 {invalid}행 제외 (형식/가격 검증 실패)")
        for reason in samples:
            print(f"[US {code} 1d] 제외 사유: {reason}")
    if raw and invalid == len(raw):
        raise DailyRowError("일봉 응답의 모든 행이 검증 실패; 위 제외 사유 확인")
    # Keep only source candles that passed validation. Historical retries
    # in data1.py can restore missing rows; never invent prices/volumes.
    print(f"[US {code} 1d] 받은 일봉 {len(raw)}행 / 적용 가능 {len(parsed)}행")
    return sorted(parsed.values(), key=lambda r:r["time"])


def fetch_minute(client, code, exchange, scope, start_ts, end_ts):
    zone = ZoneInfo(os.getenv("KIWOOM_US_BAR_TZ", "America/New_York"))
    end = datetime.fromtimestamp(end_ts, ET).strftime("%Y%m%d")
    body = {"stex_tp": exchange_code(exchange), "stk_cd": code, "strt_dt": end, "tic_scope": str(scope),
            "upd_stkpc_tp": "1", "exrt_appl_tp": "0"}
    raw = client._post_paged("usa06011", body, "result_list", max_pages=20, path="/api/us/chart")
    rows = [parse_minute(r, zone) for r in raw]
    return [r for r in rows if start_ts < r["time"] <= end_ts]
