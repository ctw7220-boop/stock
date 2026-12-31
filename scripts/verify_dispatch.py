"""Validate Worker-issued dispatch authorization; never print the signature."""
import hashlib
import hmac
import json
import os
import re
import sys
import time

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
    payload = json.dumps([repo, ref, code, ts, nonce], separators=(",", ":"), ensure_ascii=False)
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
