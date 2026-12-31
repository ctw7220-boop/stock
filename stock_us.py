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

def _num(row, name):
    value = row.get(name)
    if value is None or str(value).strip() == "":
        raise ValueError("미국 API 응답에 필수 필드 없음: " + name)
    n = abs(float(str(value).replace(",", "")))
    if not math.isfinite(n):
        raise ValueError("미국 API 응답 숫자 오류")
    return n

def _candle(row, time, volume_key):
    c = {"time": time, "open": _num(row,"open_pric"), "high": _num(row,"high_pric"),
         "low": _num(row,"low_pric"), "close": _num(row,"cur_prc"), "volume": int(_num(row,volume_key))}
    if min(c["open"], c["high"], c["low"], c["close"]) <= 0 or c["low"] > min(c["open"], c["close"]) or c["high"] < max(c["open"], c["close"]):
        raise ValueError("미국 API 가격 범위 오류")
    return c

DAILY_FIELDS = ("cur_prc","pred_pre","flu_rt","acc_trde_qty","acc_trde_prica","open_pric","high_pric","low_pric","dt","upd_stkpc_tp","upd_rt")
MINUTE_FIELDS = ("cur_prc","trde_qty","open_pric","high_pric","low_pric","cntr_tm","bus_dt","upd_stkpc_tp","upd_rt")

def parse_daily(raw):
    r = _row(raw, DAILY_FIELDS)
    day = datetime.strptime(str(r["dt"]).replace("-",""), "%Y%m%d").date().isoformat()
    return _candle(r, day, "acc_trde_qty")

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
    rows = [parse_daily(r) for r in raw]
    return [r for r in rows if start <= r["time"] <= end]

def fetch_minute(client, code, exchange, scope, start_ts, end_ts):
    zone = ZoneInfo(os.getenv("KIWOOM_US_BAR_TZ", "America/New_York"))
    end = datetime.fromtimestamp(end_ts, ET).strftime("%Y%m%d")
    body = {"stex_tp": exchange_code(exchange), "stk_cd": code, "strt_dt": end, "tic_scope": str(scope),
            "upd_stkpc_tp": "1", "exrt_appl_tp": "0"}
    raw = client._post_paged("usa06011", body, "result_list", max_pages=20, path="/api/us/chart")
    rows = [parse_minute(r, zone) for r in raw]
    return [r for r in rows if start_ts < r["time"] <= end_ts]
