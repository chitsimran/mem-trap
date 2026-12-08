"""
probe_gemini.py — verify which Gemini models work via the OpenAI-compatible
endpoint, so we can point MemOS's LLM + embedder at your existing Gemini key.

Run on your Windows machine:
    python probe_gemini.py

Prints: the models your key can list, which CHAT models answer, and which
EMBEDDING models answer + their vector DIMENSION (we need that for .env).
"""

import os, re, json, requests

BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"

# --- find the Gemini key (mem-trap config first, then ../MemOS/.env) ---
KEY = ""
try:
    from config import GEMINI_API_KEY as K
    if K and "YOUR_" not in K:
        KEY = K
except Exception:
    pass
if not KEY:
    for p in ("../MemOS/.env", "MemOS/.env", ".env"):
        if os.path.exists(p):
            m = re.search(r"^GEMINI_API_KEY=(.+)$", open(p, encoding="utf-8").read(), re.M)
            if m:
                KEY = m.group(1).strip()
                break
if not KEY:
    raise SystemExit("No GEMINI_API_KEY found (checked config.py and ../MemOS/.env).")
print(f"Using Gemini key ...{KEY[-6:]}\n")

H = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}


def chat(model):
    r = requests.post(BASE + "chat/completions", headers=H, timeout=60,
                      data=json.dumps({"model": model,
                                       "messages": [{"role": "user", "content": "reply with: ok"}],
                                       "max_tokens": 5}))
    return r.status_code, (r.json() if r.headers.get("content-type","").startswith("application/json") else r.text)


def embed(model):
    r = requests.post(BASE + "embeddings", headers=H, timeout=60,
                      data=json.dumps({"model": model, "input": "hello world"}))
    try:
        j = r.json()
    except Exception:
        return r.status_code, None, r.text[:200]
    dim = None
    try:
        dim = len(j["data"][0]["embedding"])
    except Exception:
        pass
    return r.status_code, dim, (j.get("error", {}).get("message", "") if isinstance(j, dict) else "")


print("=" * 60 + "\nMODELS YOUR KEY CAN LIST\n" + "=" * 60)
try:
    r = requests.get(BASE + "models", headers=H, timeout=60)
    ids = [m["id"] for m in r.json().get("data", [])]
    for i in ids:
        print("  ", i)
except Exception as e:
    print("  (models list failed:", e, ")")

print("\n" + "=" * 60 + "\nCHAT MODELS\n" + "=" * 60)
for m in ("gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash",
          "gemini-2.0-flash", "gemini-1.5-flash"):
    sc, body = chat(m)
    ok = "OK " if sc == 200 else "fail"
    note = "" if sc == 200 else f"  {json.dumps(body)[:160]}"
    print(f"  [{ok}] {m}{note}")

print("\n" + "=" * 60 + "\nEMBEDDING MODELS (need the DIMENSION)\n" + "=" * 60)
for m in ("gemini-embedding-001", "text-embedding-005", "text-embedding-004",
          "gemini-embedding-exp-03-07"):
    sc, dim, err = embed(m)
    ok = "OK " if sc == 200 else "fail"
    print(f"  [{ok}] {m:28} dim={dim}  {('' if sc==200 else err[:140])}")

print("\nDone. Paste the full output back.")
