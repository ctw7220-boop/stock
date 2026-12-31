"""Register a symbol only in the authorized, serialized Actions job."""
import json
import os
from pathlib import Path
from verify_dispatch import registration_valid

def register(path, code, name, market, exchange):
    if not registration_valid(code, name, market, exchange):
        raise ValueError("Invalid symbol registration fields")
    symbols = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(symbols, list) or any(not isinstance(row, dict) or not isinstance(row.get("code"), str) for row in symbols):
        raise ValueError("Invalid symbols.json; existing file not modified")
    entry = {"code": code, "name": name}
    if market == "US":
        entry.update(market="US", exchange=exchange, currency="USD")
    for row in symbols:
        if row["code"] == code:
            old_market = str(row.get("market", "KR")).upper()
            if old_market == market and row.get("name") == name and (market == "KR" or str(row.get("exchange", "")).upper() == exchange):
                return False  # safe retry, no duplicate
            raise ValueError("Symbol already exists with different metadata; existing list preserved")
    symbols.append(entry)
    temp = path.with_suffix(".register.tmp")
    temp.write_text(json.dumps(symbols, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)
    return True

if __name__ == "__main__":
    path = Path(__file__).resolve().parent.parent / "data" / "symbols.json"
    try:
        changed = register(path, os.environ["STOCK_CODE"], os.environ["SYMBOL_NAME"], os.environ["SYMBOL_MARKET"], os.environ.get("SYMBOL_EXCHANGE", ""))
    except (ValueError, OSError, KeyError) as exc:
        raise SystemExit("종목 등록 실패: " + (str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__))
    print("종목 등록 완료" if changed else "이미 등록된 종목: 기존 정보 유지")
