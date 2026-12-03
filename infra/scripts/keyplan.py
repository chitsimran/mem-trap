#!/usr/bin/env python3
"""Key bookkeeping for multi-key runs (CLAUDE.md §7, team decision Dec 2). Never prints a key value, only fingerprints
(first 8 hex of the sha256).

  keyplan.py status                 remaining calls today for every key line in .env (active and commented), JSON
  keyplan.py use <fingerprint> [--seed N --trajectory "ON A1" --reason ...]
                                    comment out the active key line, activate the line with that fingerprint, restart the
                                    proxy, verify with ONE uncached call, append to logs/key_switches.jsonl (for Key custody)
Quota day = Pacific calendar day (Google's reset). Remaining = 480 - counted upstream HTTP responses (the proxy's counter,
or its restored per-key record in logs/daily_counter_history.jsonl)."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / ".env"
LIMIT = 480
MODEL = "gemini-3.5-flash-lite"
KEYLINE = re.compile(r"^(\s*#\s*)?(GEMINI_API_KEY\s*=\s*)(.*)$")


def fp_of(value: str) -> str:
    return hashlib.sha256(value.strip().strip("\"'").encode()).hexdigest()[:8]


def key_lines() -> list[dict]:
    out = []
    for i, line in enumerate(ENV.read_text().splitlines()):
        m = KEYLINE.match(line)
        if m:
            out.append({"line": i, "active": not m.group(1), "fp": fp_of(m.group(3))})
    return out


def today() -> str:
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def counts_for(fp: str) -> int:
    """Calls counted today (Pacific) for this key: the live counter if it is this key's, else its latest history record."""
    logs = ROOT / "logs"
    best = None
    try:
        cur = json.loads((logs / "daily_counter.json").read_text())
    except (OSError, ValueError):
        cur = {}
    if cur.get("date") == today() and cur.get("scope") == fp:
        return int(cur["counts"].get(MODEL, 0))
    try:
        for line in (logs / "daily_counter_history.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r.get("date") == today() and r.get("scope") == fp and r.get("counts"):
                best = r
    except (OSError, ValueError):
        pass
    if best:
        return int((best.get("corrected_to") or best["counts"]).get(MODEL, 0))
    return 0


def blocked_today() -> dict[str, str]:
    """Keys taken out of rotation for the current Pacific day (e.g. after an HTTP 403): logs/key_blocked.json {fp: {"day":..., "reason":...}}."""
    p = ROOT / "logs" / "key_blocked.json"
    if not p.exists():
        return {}
    return {fp: v["reason"] for fp, v in json.loads(p.read_text()).items() if v.get("day") in ("permanent", today())}


def block_key(fp: str, reason: str, permanent: bool = False) -> None:
    p = ROOT / "logs" / "key_blocked.json"
    d = json.loads(p.read_text()) if p.exists() else {}
    d[fp] = {"day": "permanent" if permanent else today(), "reason": reason}
    p.write_text(json.dumps(d, indent=1))


def status() -> dict:
    """Remaining calls per key line; a key blocked for today reports remaining 0 and blocked=true (never chosen by best fit)."""
    bl = blocked_today()
    return {k["fp"]: {"active": k["active"], "used_today": counts_for(k["fp"]),
                      "remaining": 0 if k["fp"] in bl else LIMIT - counts_for(k["fp"]), **({"blocked": bl[k["fp"]]} if k["fp"] in bl else {})}
            for k in key_lines()}


def stats() -> dict:
    return json.loads(urllib.request.urlopen("http://localhost:8787/admin/stats", timeout=10).read())


def verify_call() -> int:
    body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": f"Say OK. nonce {time.time_ns()}"}], "max_tokens": 8}).encode()
    req = urllib.request.Request("http://localhost:8787/v1/chat/completions", data=body,
                                 headers={"Authorization": "Bearer calibration", "Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=180).status
    except urllib.error.HTTPError as e:
        return e.code


def restart_proxy() -> None:
    subprocess.run(["pkill", "-f", "infra.llm_proxy"], check=False)
    time.sleep(1)
    subprocess.Popen("nohup uv run python -m infra.llm_proxy > logs/proxy.out 2>&1 &", shell=True, cwd=ROOT)
    for _ in range(30):
        try:
            if urllib.request.urlopen("http://localhost:8787/health", timeout=2).status == 200:
                return
        except Exception:
            time.sleep(1)
    raise SystemExit("proxy did not restart")


def use(fp: str, meta: dict) -> None:
    lines = ENV.read_text().splitlines()
    ks = key_lines()
    if fp not in {k["fp"] for k in ks}:
        raise SystemExit(f"no key line with fingerprint {fp}")
    old = next((k["fp"] for k in ks if k["active"]), None)
    for k in ks:
        m = KEYLINE.match(lines[k["line"]])
        body = m.group(2) + m.group(3)
        lines[k["line"]] = body if k["fp"] == fp else "# " + body
    ENV.write_text("\n".join(lines) + "\n")
    restart_proxy()
    code = verify_call()
    rec = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "from": old, "to": fp, "verify_http": code,
           "counter_after_verify": stats()["upstream_calls_today"], **meta}
    with (ROOT / "logs" / "key_switches.jsonl").open("a") as f:
        f.write(json.dumps(rec) + "\n")
    print(json.dumps(rec))
    if code != 200:
        raise SystemExit(f"verification call failed with HTTP {code}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["status"]:
        print(json.dumps(status()))
    elif a[:1] == ["use"] and len(a) >= 2:
        meta = {}
        for flag, key in (("--seed", "seed"), ("--trajectory", "trajectory"), ("--reason", "reason")):
            if flag in a:
                meta[key] = a[a.index(flag) + 1]
        use(a[1], meta)
    else:
        raise SystemExit(__doc__)
