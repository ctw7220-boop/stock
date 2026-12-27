import os
import json
import time as pytime
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
import requests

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


class KiwoomMockClient:
    def __init__(self, app_key: str, secret_key: str):
        self.app_key = app_key
        self.secret_key = secret_key
        self.base_url = "https://mockapi.kiwoom.com"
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
    ) -> list[dict]:
        url = f"{self.base_url}/api/dostk/chart"
        cont_yn = "N"
        next_key = ""
        rows: list[dict] = []

        for _ in range(max_pages):
            headers = self._headers(api_id=api_id, cont_yn=cont_yn, next_key=next_key)

            res = None
            for attempt in range(max_retries):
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
                raise RuntimeError(f"Kiwoom API error: {data.get('return_msg', 'unknown')}")
            chunk = data.get(list_key)
            if not isinstance(chunk, list) or not chunk:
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


def build_4h_from_60m(stk_cd: str, candles_60m: list[dict]) -> None:
    """60분봉을 국내장 08:00~20:00 기준 4시간 단위(08:00, 12:00, 16:00)로 집계"""
    if not candles_60m:
        return
    df = pd.DataFrame(candles_60m)
    df["dt"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_convert(KST)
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


def main():
    if not APP_KEY or not SECRET_KEY:
        raise SystemExit("Set KIWOOM_APP_KEY and KIWOOM_SECRET_KEY first.")
    client = KiwoomMockClient(APP_KEY, SECRET_KEY)
    client.issue_token()

    symbol_list = json.loads((DATA_DIR / "symbols.json").read_text(encoding="utf-8"))
    codes = list(dict.fromkeys(str(item["code"]) for item in symbol_list))
    if not codes or any(not code.isdigit() or len(code) != 6 for code in codes):
        raise ValueError("symbols.json: 6자리 종목 코드 필요")
    selected = os.getenv("STOCK_CODE", "").strip()
    if selected and selected not in codes:
        raise ValueError("등록되지 않은 종목")
    for code in ([selected] if selected else codes):
        sync_all_for_symbol(client, code)
        pytime.sleep(1.0)


if __name__ == "__main__":
    main()