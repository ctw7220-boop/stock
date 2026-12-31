import os
import json
import time as pytime
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
import requests
import re
import stock_us

# ==========================================
# 1. 환경 설정 (발급받은 모의투자 키 입력)
# ==========================================
APP_KEY = os.getenv("KIWOOM_APP_KEY", "")
SECRET_KEY = os.getenv("KIWOOM_SECRET_KEY", "")

# 관리할 종목 목록 (코드: 종목명)
# 통합/NXT 시세 조회 시 키움 규격에 맞춰 종목코드 접미사(예: 005930_AL 등) 적용 가능
SYMBOLS = {
    "005930": "삼성전자",
    "000660": "SK하이닉스"
}

DEFAULT_DAILY_START = "2020-01-01"  # 신규 종목 일봉 최초 수집 시작일
DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_DIR.mkdir(exist_ok=True)
KST = timezone(timedelta(hours=9))


def _to_float_abs(val) -> float:
    if val is None:
        return 0.0
    s = str(val).replace(",", "").strip()
    return abs(float(s)) if s else 0.0


def _to_int_abs(val) -> int:
    if val is None:
        return 0
    s = str(val).replace(",", "").strip()
    return int(abs(float(s))) if s else 0


def _pick(row: dict, keys: list[str], default=None):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return default


class KiwoomApiError(RuntimeError):
    def __init__(self, api_id, code, return_msg=""):
        # Never log the raw server message, which may contain personal info.
        safe_code = str(code)
        if not re.fullmatch(r"-?[0-9]{1,10}", safe_code):
            safe_code = "UNKNOWN"
        msg = str(return_msg or "")[:4096]
        detail = re.search(r"\[\s*(\d{3,5})\s*:|\bCODE\s*=\s*(\d{3,5})\b|\bRC(\d{3,5})\b|\[(\d{3,5})\]", msg, re.I)
        embedded = next((part for part in detail.groups() if part), "") if detail else ""
        self.api_id = api_id
        self.code = safe_code
        self.detail_code = embedded or safe_code
        hints = {
            "1901": "종목/시장 정보 확인", "1902": "종목/시장 정보 확인", "1903": "종목/시장 정보 확인",
            "1504": "API ID/요청 주소 확인", "8104": "모의투자 미지원 API",
            "8030": "실전/모의 키 불일치", "8031": "실전/모의 토큰 불일치",
            "8005": "토큰 유효성 확인", "8010": "API 요청 IP 확인",
            "1700": "요청 한도 확인", "1701": "요청 한도 확인", "1702": "요청 한도 확인",
        }
        hint = hints.get(self.detail_code)
        if not hint:
            for needle, label in (
                ("모의투자", "모의투자 관련"), ("권한", "조회 권한 관련"),
                ("거래소", "거래소 관련"), ("종목", "종목 관련"),
                ("파라미터", "요청 파라미터 관련"), ("토큰", "토큰 관련"),
                ("조회 내역", "조회 데이터 없음"), ("서비스", "서비스 처리 관련"),
            ):
                if needle in msg:
                    hint = label
                    break
        super().__init__(f"Kiwoom API {api_id} return_code={safe_code} detail_code={self.detail_code}"
                         + (f" ({hint})" if hint else " (상세 분류 없음)"))


def diagnostic_error(exc):
    if isinstance(exc, stock_us.DailyRowError):
        return str(exc)
    if isinstance(exc, KiwoomApiError):
        return str(exc)
    if isinstance(exc, requests.HTTPError):
        response = exc.response
        return "HTTP " + str(response.status_code) if response is not None else "HTTP error"
    if isinstance(exc, RuntimeError) and str(exc) == "신규 데이터가 없습니다. API 이용 권한·종목·거래소 확인":
        return "조회 응답에 저장할 신규 봉 없음 (거래소/날짜/데이터 범위 확인)"
    return type(exc).__name__

class KiwoomMockClient:
    def __init__(self, app_key: str, secret_key: str, mode: str = "mock"):
        self.app_key = app_key
        self.secret_key = secret_key
        if mode not in ("mock", "live"):
            raise ValueError("KIWOOM mode: mock 또는 live")
        self.base_url = "https://api.kiwoom.com" if mode == "live" else "https://mockapi.kiwoom.com"
        self.last_request = 0.0
        self.mode = mode
        self.token: str | None = None

    def issue_token(self) -> str:
        url = f"{self.base_url}/oauth2/token"
        headers = {"Content-Type": "application/json;charset=UTF-8"}
        payload = {
            "grant_type": "client_credentials",
            "appkey": self.app_key,
            "secretkey": self.secret_key,
        }
        res = requests.post(url, headers=headers, json=payload, timeout=10)
        res.raise_for_status()
        data = res.json()
        self.token = data.get("token") or data.get("access_token")
        if not self.token:
            raise RuntimeError("토큰 발급 실패: API 설정 확인")
        return self.token

    def _headers(self, api_id: str, cont_yn: str = "N", next_key: str = "") -> dict:
        if not self.token:
            self.issue_token()
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {self.token}",
            "api-id": api_id,
        }
        if cont_yn == "Y" and next_key:
            headers["cont-yn"] = "Y"
            headers["next-key"] = next_key
        return headers

    def _post_paged(
        self,
        api_id: str,
        body: dict,
        list_key: str,
        max_pages: int = 5,
        delay: float = 1.0,
        max_retries: int = 3,
        path: str = "/api/dostk/chart",
    ) -> list[dict]:
        url = f"{self.base_url}{path}"
        cont_yn = "N"
        next_key = ""
        rows: list[dict] = []

        for _ in range(max_pages):
            headers = self._headers(api_id=api_id, cont_yn=cont_yn, next_key=next_key)

            res = None
            for attempt in range(max_retries):
                if path == "/api/us/chart":
                    pytime.sleep(max(0, 1.05 - (pytime.monotonic() - self.last_request)))
                self.last_request = pytime.monotonic()
                res = requests.post(url, headers=headers, json=body, timeout=15)
                if res.status_code == 429:
                    wait_sec = 2.0 * (attempt + 1)
                    print(f"[429 제한] {wait_sec:.1f}초 대기 후 재시도 ({attempt + 1}/{max_retries})")
                    pytime.sleep(wait_sec)
                    continue
                break

            if res is None:
                break
            res.raise_for_status()
            data = res.json()

            if str(data.get("return_code", 0)) != "0":
                raise KiwoomApiError(api_id, data.get("return_code"), data.get("return_msg"))
            chunk = data.get(list_key)
            if not isinstance(chunk, list) or not chunk:
                if path == "/api/us/chart":
                    print(f"[US API {api_id}] return_code=0, result_list=" + ("empty" if isinstance(chunk, list) else "missing or invalid"))
                break
            rows.extend(chunk)

            resp_cont = res.headers.get("cont-yn", "N").strip().upper()
            resp_next = res.headers.get("next-key", "").strip()
            if resp_cont == "Y" and resp_next:
                cont_yn = "Y"
                next_key = resp_next
                pytime.sleep(delay)
            else:
                break
        return rows

    def fetch_daily(self, stk_cd: str, start_date: str, end_date: str) -> list[dict]:
        """일봉(ka10081) 조회"""
        body = {
            "stk_cd": stk_cd,
            "base_dt": end_date.replace("-", ""),
            "upd_stkpc_tp": "1",
        }
        raw_rows = self._post_paged("ka10081", body, "stk_dt_pole_chart_qry")
        candles = []
        for r in raw_rows:
            raw_dt = str(_pick(r, ["dt", "stck_bsop_date", "trd_dt"], "")).replace("-", "").strip()
            if len(raw_dt) != 8:
                continue
            iso_dt = f"{raw_dt[:4]}-{raw_dt[4:6]}-{raw_dt[6:8]}"
            if iso_dt < start_date or iso_dt > end_date:
                continue
            candles.append({
                "time": iso_dt,
                "open": _to_float_abs(_pick(r, ["open_pric", "stck_oprc", "open"])),
                "high": _to_float_abs(_pick(r, ["high_pric", "stck_hgpr", "high"])),
                "low": _to_float_abs(_pick(r, ["low_pric", "stck_lwpr", "low"])),
                "close": _to_float_abs(_pick(r, ["cur_prc", "stck_clpr", "close"])),
                "volume": _to_int_abs(_pick(r, ["trde_qty", "acml_vol", "volume"])),
            })
        return candles

    def fetch_minute(self, stk_cd: str, tic_scope: int, min_ts: int, max_ts: int) -> list[dict]:
        """분봉(ka10080) 조회 (min_ts < time <= max_ts 구간만 반환)"""
        body = {
            "stk_cd": stk_cd,
            "tic_scope": str(tic_scope),
            "upd_stkpc_tp": "1",
        }
        raw_rows = self._post_paged("ka10080", body, "stk_min_pole_chart_qry", max_pages=20)
        candles = []
        for r in raw_rows:
            dt_raw = str(_pick(r, ["cntr_tm", "tm", "dt", "stck_cntg_hour"], "")).replace("-", "").replace(":", "").strip()
            if len(dt_raw) == 12:
                dt_raw += "00"
            if len(dt_raw) < 14:
                continue
            dt_kst = datetime.strptime(dt_raw[:14], "%Y%m%d%H%M%S").replace(tzinfo=KST)
            ts = int(dt_kst.timestamp())
            if ts <= min_ts or ts > max_ts:
                continue
            candles.append({
                "time": ts,
                "open": _to_float_abs(_pick(r, ["open_pric", "stck_oprc", "open"])),
                "high": _to_float_abs(_pick(r, ["high_pric", "stck_hgpr", "high"])),
                "low": _to_float_abs(_pick(r, ["low_pric", "stck_lwpr", "low"])),
                "close": _to_float_abs(_pick(r, ["cur_prc", "stck_clpr", "close"])),
                "volume": _to_int_abs(_pick(r, ["trde_qty", "cntg_vol", "volume"])),
            })
        return candles


def _load_json(path: Path) -> list[dict]:
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _save_json(path: Path, data: list[dict]) -> None:
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
    temp.replace(path)


def build_weekly_monthly_from_daily(stk_cd: str, daily_candles: list[dict]) -> None:
    """일봉 데이터를 집계해 주봉(1w), 월봉(1M) JSON 생성"""
    if not daily_candles:
        return
    df = pd.DataFrame(daily_candles)
    df["dt"] = pd.to_datetime(df["time"])
    df = df.set_index("dt").sort_index()

    agg_rule = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}

    # 주봉 (월요일 기준 라벨링)
    w_df = df.resample("W-MON", label="left", closed="left").agg(agg_rule).dropna()
    weekly = [
        {
            "time": idx.strftime("%Y-%m-%d"),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
            "volume": int(r["volume"]),
        }
        for idx, r in w_df.iterrows()
    ]
    _save_json(DATA_DIR / f"{stk_cd}_1w.json", weekly)

    # 월봉 (월초 1일 기준 라벨링)
    m_df = df.resample("MS").agg(agg_rule).dropna()
    monthly = [
        {
            "time": idx.strftime("%Y-%m-%d"),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
            "volume": int(r["volume"]),
        }
        for idx, r in m_df.iterrows()
    ]
    _save_json(DATA_DIR / f"{stk_cd}_1M.json", monthly)


def build_4h_from_60m(stk_cd: str, candles_60m: list[dict], market_tz=KST) -> None:
    """60분봉을 국내장 08:00~20:00 기준 4시간 단위(08:00, 12:00, 16:00)로 집계"""
    if not candles_60m:
        return
    df = pd.DataFrame(candles_60m)
    df["dt"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_convert(market_tz)
    df = df.set_index("dt").sort_index()

    # 08:00 시작 기준 4시간 단위(offset='8h')로 구간 분할
    h4_df = df.resample("4h", offset="8h").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna()

    candles_4h = [
        {
            "time": int(idx.timestamp()),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"]),
            "volume": int(r["volume"]),
        }
        for idx, r in h4_df.iterrows()
    ]
    _save_json(DATA_DIR / f"{stk_cd}_4h.json", candles_4h)


def sync_all_for_symbol(client: KiwoomMockClient, stk_cd: str) -> None:
    now_kst = datetime.now(KST)
    yesterday_dt = now_kst - timedelta(days=1)
    yesterday_str = yesterday_dt.strftime("%Y-%m-%d")
    # 어제 23:59:59 KST 까지를 분봉 상한선으로 설정 (금일 전일까지 보관)
    yesterday_end_ts = int(yesterday_dt.replace(hour=23, minute=59, second=59, microsecond=0).timestamp())

    # 1) 일봉 증분 수집
    daily_path = DATA_DIR / f"{stk_cd}_1d.json"
    daily_existing = _load_json(daily_path)
    if daily_existing:
        fetch_start = (datetime.strptime(daily_existing[-1]["time"], "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        fetch_start = DEFAULT_DAILY_START

    if fetch_start <= yesterday_str:
        new_daily = client.fetch_daily(stk_cd, fetch_start, yesterday_str)
        if new_daily:
            merged = {r["time"]: r for r in daily_existing}
            for r in new_daily:
                merged[r["time"]] = r
            daily_existing = sorted(merged.values(), key=lambda x: x["time"])
            _save_json(daily_path, daily_existing)
            print(f"[{stk_cd} 1d] +{len(new_daily)}건 추가 (총 {len(daily_existing)}건)")
        else:
            print(f"[{stk_cd} 1d] 신규 거래일 없음")
    else:
        print(f"[{stk_cd} 1d] 최신 상태 ({yesterday_str})")

    build_weekly_monthly_from_daily(stk_cd, daily_existing)

    # 2) 분봉 증분 수집 (5분, 15분, 60분)
    for scope in (5, 15, 60):
        tf_key = f"{scope}m"
        min_path = DATA_DIR / f"{stk_cd}_{tf_key}.json"
        min_existing = _load_json(min_path)
        last_ts = min_existing[-1]["time"] if min_existing else 0

        if last_ts < yesterday_end_ts:
            new_min = client.fetch_minute(stk_cd, tic_scope=scope, min_ts=last_ts, max_ts=yesterday_end_ts)
            if new_min:
                merged = {r["time"]: r for r in min_existing}
                for r in new_min:
                    merged[r["time"]] = r
                min_existing = sorted(merged.values(), key=lambda x: x["time"])
                _save_json(min_path, min_existing)
                print(f"[{stk_cd} {tf_key}] +{len(new_min)}건 추가 (총 {len(min_existing)}건)")
            else:
                print(f"[{stk_cd} {tf_key}] 추가 분봉 없음")

        if scope == 60:
            build_4h_from_60m(stk_cd, min_existing)


def sync_us_for_symbol(client, code, exchange):
    print(f"[US {code}] mode={client.mode}, exchange={stock_us.exchange_code(exchange)}")
    yesterday = datetime.now(stock_us.ET).date() - timedelta(days=1)
    end = yesterday.isoformat()
    end_ts = int(datetime.combine(yesterday, datetime.max.time(), stock_us.ET).timestamp())
    pending = {}
    requests_ok = 0
    errors = []
    # SOXL NY mapping was confirmed by the saved minute-data run.
    resolved_exchange = "NYSE" if code == "SOXL" and stock_us.exchange_code(exchange) == "NA" else exchange
    if resolved_exchange != exchange:
        print(f"[US {code}] 확인된 거래소 NY 사용 (symbols.json exchange=NYSE 권장)")
    exchange_confirmed = False
    def fetch_with_market_retry(fetcher, *args):
        nonlocal resolved_exchange, exchange_confirmed
        try:
            result = fetcher(client, code, resolved_exchange, *args)
        except KiwoomApiError as exc:
            current = stock_us.exchange_code(resolved_exchange)
            if code != "SOXL" or exchange_confirmed or current not in ("NA", "NY") or exc.detail_code not in ("1901", "1902", "1903"):
                raise
            alternate = "NYSE" if current == "NA" else "AMEX"
            print(f"[US {code}] {diagnostic_error(exc)}; 거래소 후보 {stock_us.exchange_code(alternate)} 재조회")
            result = fetcher(client, code, alternate, *args)
            if result:
                resolved_exchange = alternate
                print(f"[US {code}] 조회 성공 exchange={stock_us.exchange_code(alternate)}")
        if result:
            exchange_confirmed = True
        return result
    for tf in ("1d", "5m", "15m", "60m"):
        path = DATA_DIR / f"{code}_{tf}.json"
        existing = _load_json(path)
        try:
            if tf == "1d":
                # Refresh the available US daily history to recover previously rejected
                # rows and reflect adjusted prices. Preserve existing dates not returned.
                start = DEFAULT_DAILY_START
                new = fetch_with_market_retry(stock_us.fetch_daily,start,end) if start <= end else []
            else:
                start = existing[-1]["time"] if existing else 0
                new = fetch_with_market_retry(stock_us.fetch_minute,int(tf[:-1]),start,end_ts) if start < end_ts else []
            if not existing and not new:
                raise RuntimeError("신규 데이터가 없습니다. API 이용 권한·종목·거래소 확인")
            merged = {r["time"]:r for r in existing}
            merged.update({r["time"]:r for r in new})
            pending[tf] = sorted(merged.values(),key=lambda r:r["time"])
            print(f"[{code} {tf}] +{len(new)}개 / {len(merged)}개")
            requests_ok += 1
        except Exception as exc:
            errors.append(tf)
            print(f"::warning::{code} {tf} 수집 실패: {diagnostic_error(exc)} (API 권한/응답 확인)")
    for tf, rows in pending.items():
        _save_json(DATA_DIR / f"{code}_{tf}.json",rows)
    if "1d" in pending:
        build_weekly_monthly_from_daily(code,pending["1d"])
    if "60m" in pending:
        build_4h_from_60m(code,pending["60m"],stock_us.ET)
    if not requests_ok or errors:
        raise RuntimeError("일부 미국 데이터 수집 실패: " + ", ".join(errors))


def main():
    symbol_list = json.loads((DATA_DIR / "symbols.json").read_text(encoding="utf-8"))
    if not isinstance(symbol_list,list) or not symbol_list:
        raise ValueError("symbols.json: 종목 배열 필요")
    symbols = {}
    for item in symbol_list:
        code = str(item["code"])
        market = str(item.get("market","KR")).upper()
        if market == "KR":
            if not (len(code)==6 and code.isascii() and code.isdigit()):
                raise ValueError("국내 종목은 6자리 숫자")
        elif market == "US":
            if not stock_us.valid_us_code(code):
                raise ValueError("미국 종목은 영문 티커")
            stock_us.exchange_code(item.get("exchange"))
        else:
            raise ValueError("market은 KR 또는 US")
        if code in symbols:
            raise ValueError("중복 종목 코드")
        symbols[code] = (market, item)
    selected = os.getenv("STOCK_CODE","").strip().upper()
    market_filter = os.getenv("STOCK_MARKET","").strip().upper()
    if selected and selected not in symbols:
        raise ValueError("등록되지 않은 종목")
    if market_filter not in ("","KR","US"):
        raise ValueError("STOCK_MARKET은 KR 또는 US")
    clients = {}
    attempted = failed = 0
    for code, (market, item) in symbols.items():
        if (selected and code != selected) or (market_filter and market != market_filter):
            continue
        attempted += 1
        try:
            if market not in clients:
                key, secret = APP_KEY, SECRET_KEY
                mode = os.getenv("KIWOOM_MODE","mock")
                if market == "US":
                    us_key, us_secret = os.getenv("KIWOOM_US_APP_KEY",""), os.getenv("KIWOOM_US_SECRET_KEY","")
                    if bool(us_key) != bool(us_secret):
                        raise ValueError("미국 전용 키는 두 개 모두 설정")
                    key, secret = (us_key, us_secret) if us_key else (key,secret)
                    mode = os.getenv("KIWOOM_US_MODE") or mode
                if not key or not secret:
                    raise ValueError("API 키 미설정")
                client = KiwoomMockClient(key,secret,mode)
                client.issue_token()
                clients[market] = client
            if market == "US":
                sync_us_for_symbol(clients[market], code, item["exchange"])
            else:
                sync_all_for_symbol(clients[market], code)
        except Exception as exc:
            failed += 1
            print(f"::warning::{code} 수집 실패: {diagnostic_error(exc)} (기존 저장 데이터 유지, 성공한 봉만 갱신)")
        pytime.sleep(1.1)
    if not attempted:
        print("대상 종목 없음")
    if failed:
        raise SystemExit(f"{attempted}개 중 {failed}개 종목 일부 또는 전체 수집 실패")

if __name__ == "__main__":
    main()
