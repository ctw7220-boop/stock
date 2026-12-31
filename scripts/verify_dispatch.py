"""Validate Worker-issued dispatch authorization; never print the signature."""
import hashlib
import hmac
import json
import os
import re
import sys
import time

def registration_valid(code, name, market, exchange):
    if not all(isinstance(v, str) for v in (code, name, market, exchange)):
        return False
    if not name or name != name.strip() or len(name) > 60 or any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in "<>\u2028\u2029" for c in name):
        return False
    if market == "KR":
        return re.fullmatch(r"[0-9]{6}", code) is not None and exchange == ""
    if market == "US":
        return len(code) <= 10 and re.fullmatch(r"[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)?", code) is not None and exchange in ("NASDAQ", "NYSE", "AMEX")
    return False

def verify(event, repo, ref, secret, now=None):
    inputs = event.get("inputs") or {}
    code = inputs.get("stock_code") or ""
    ts = inputs.get("auth_ts") or ""
    nonce = inputs.get("auth_nonce") or ""
    sig = inputs.get("auth_sig") or ""
    if not all(isinstance(i, str) for i in (code, ts, nonce, sig)):
        return False
    if (len(secret) < 32 or len(code) > 10 or not re.fullmatch(r"(?:[0-9]{6}|[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]+)?)?", code)
            or not re.fullmatch(r"[0-9]{10}", ts)
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", nonce)
            or not re.fullmatch(r"[0-9a-f]{64}", sig)):
        return False
    delta = (time.time() if now is None else now) - int(ts)
    if not -60 <= delta <= 1200:
        return False
    op = inputs.get("op") or "collect"
    name = inputs.get("symbol_name") or ""
    market = inputs.get("symbol_market") or ""
    exchange = inputs.get("symbol_exchange") or ""
    if not all(isinstance(v, str) for v in (op, name, market, exchange)):
        return False
    fields = [repo, ref, code, ts, nonce]
    if op == "add":
        if not registration_valid(code, name, market, exchange):
            return False
        fields += ["add", name, market, exchange]
    elif op != "collect" or name or market or exchange:
        return False
    payload = json.dumps(fields, separators=(",", ":"), ensure_ascii=False)
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)

if __name__ == "__main__":
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))
    repo = os.environ["GITHUB_REPOSITORY"]
    ref = os.environ["GITHUB_REF_NAME"]
    if ref != event["repository"]["default_branch"]:
        sys.exit("Default branch required.")
    name = os.environ["GITHUB_EVENT_NAME"]
    if name in ("schedule", "push"):
        print("Allowed repository automation.")
    elif name == "workflow_dispatch" and verify(event, repo, ref, os.getenv("ADMIN_DISPATCH_SECRET", "")):
        print("Worker authorization verified.")
    else:
        sys.exit("Authorized Worker request required.")
