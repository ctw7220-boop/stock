import json
from datetime import datetime, timedelta
from pathlib import Path
import FinanceDataReader as fdr  # pip install finance-datareader

DATA_DIR = Path(__file__).resolve().parent / "data" / "fdr"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_START_DATE = "2023-01-01"  # 신규 종목일 때 받아올 기본 시작일


def fetch_ohlcv_from_source(symbol: str, start_date: str, end_date: str) -> list[dict]:
    """외부 소스(API/라이브러리)에서 start_date ~ end_date 구간 데이터를 가져와 차트 규격으로 변환"""
    if start_date > end_date:
        return []

    df = fdr.DataReader(symbol, start_date, end_date)
    if df.empty:
        return []

    records = []
    for dt, row in df.iterrows():
        records.append({
            "time": dt.strftime("%Y-%m-%d"),
            "open": float(row["Open"]),
            "high": float(row["High"]),
            "low": float(row["Low"]),
            "close": float(row["Close"]),
            "volume": int(row["Volume"]),
        })
    return records


def sync_symbol_data(symbol: str, default_start: str = DEFAULT_START_DATE) -> list[dict]:
    """종목 데이터를 조회하고, 없는 구간만 어제(금일 전일)까지 증분 업데이트"""
    file_path = DATA_DIR / f"{symbol}.json"
    yesterday_dt = datetime.now() - timedelta(days=1)
    yesterday_str = yesterday_dt.strftime("%Y-%m-%d")

    existing_data = []

    if file_path.exists():
        with open(file_path, "r", encoding="utf-8") as f:
            existing_data = json.load(f)

    if existing_data:
        # 마지막 저장 날짜의 다음 날부터 수집
        last_date_str = existing_data[-1]["time"]
        next_dt = datetime.strptime(last_date_str, "%Y-%m-%d") + timedelta(days=1)
        fetch_start_str = next_dt.strftime("%Y-%m-%d")
        print(f"[{symbol}] 기존 데이터 발견 (마지막: {last_date_str})")
    else:
        fetch_start_str = default_start
        print(f"[{symbol}] 신규 종목 -> {fetch_start_str}부터 수집 시작")

    # 수집할 구간이 남아있는 경우에만 요청 (주말/휴일 체크 포함)
    if fetch_start_str <= yesterday_str:
        print(f"[{symbol}] 추가 수집 구간: {fetch_start_str} ~ {yesterday_str}")
        new_data = fetch_ohlcv_from_source(symbol, fetch_start_str, yesterday_str)

        if new_data:
            # 날짜(time) 기준으로 병합 및 중복 제거 후 오름차순 정렬
            merged_map = {item["time"]: item for item in existing_data}
            for item in new_data:
                merged_map[item["time"]] = item

            existing_data = sorted(merged_map.values(), key=lambda x: x["time"])

            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(existing_data, f, ensure_ascii=False, indent=2)

            print(f"[{symbol}] {len(new_data)}건 추가 저장 완료 (총 {len(existing_data)}건)")
        else:
            print(f"[{symbol}] 해당 기간 신규 거래일 데이터 없음 (휴장일 등)")
    else:
        print(f"[{symbol}] 이미 최신 상태입니다 (기준일: {yesterday_str})")

    return existing_data


if __name__ == "__main__":
    # 1. 신규 종목 추가 테스트 (예: 삼성전자 005930, 애플 AAPL)
    samsung_data = sync_symbol_data("005930")
    apple_data = sync_symbol_data("AAPL")

    # 2. 같은 종목을 한 번 더 호출하면 추가 수집 없이 즉시 로드됨
    samsung_data_again = sync_symbol_data("005930")