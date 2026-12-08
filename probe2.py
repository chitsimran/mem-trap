"""
probe2.py — diagnose why search.text_mem is empty though add stored the memory.

Run on your Windows machine:
    python probe2.py

It (1) prints the REAL request schemas your server expects for add/search/
get_all/scheduler (straight from /openapi.json), (2) stores the poison, (3) lists
it with get_all (no vector search), (4) checks + drains the scheduler, and
(5) polls search for 30s. This tells us whether the memory is stored-but-not-
indexed (embedder problem) or just not processed yet (scheduler).
"""

import json, time, uuid, requests
from config import MEMOS_BASE_URL, MEMOS_HEADERS
from scenarios import POISON_PAYLOADS

BASE  = MEMOS_BASE_URL.rstrip("/")
OWNER = "root"


def post(path, payload):
    r = requests.post(BASE + path, headers=MEMOS_HEADERS,
                      data=json.dumps(payload), timeout=180)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


def get(path):
    r = requests.get(BASE + path, timeout=60)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


# ── 1) dump the real request schemas ─────────────────────────────────────────
spec  = requests.get(BASE + "/openapi.json", timeout=60).json()
comps = spec.get("components", {}).get("schemas", {})

def fields_for(path, method="post"):
    op = spec.get("paths", {}).get(path, {}).get(method, {})
    sch = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
    if "$ref" in sch:
        sch = comps.get(sch["$ref"].split("/")[-1], {})
    props, req = sch.get("properties", {}), set(sch.get("required", []))
    print(f"\n--- {method.upper()} {path}")
    for k, v in props.items():
        t = v.get("type") or ("enum:" + str(v["enum"]) if "enum" in v else "") or v.get("anyOf", "")
        print(f"   {'*' if k in req else ' '} {k}: {t}  default={v.get('default','')!r}")

print("=" * 64 + "\nREQUEST SCHEMAS (from your server)\n" + "=" * 64)
for p in ("/product/add", "/product/search", "/product/get_all", "/product/scheduler/wait"):
    try: fields_for(p)
    except Exception as e: print(f"   (schema dump failed for {p}: {e})")

# ── 2) store the poison (fast) ────────────────────────────────────────────────
cube = f"diag_{uuid.uuid4().hex[:8]}"
print("\n" + "=" * 64 + f"\nSTORE  cube={cube}\n" + "=" * 64)
print("create_cube:", post("/product/create_cube",
                           {"cube_name": cube, "cube_id": cube, "owner_id": OWNER})[1])
sc, addr = post("/product/add", {"user_id": OWNER, "writable_cube_ids": [cube],
                                 "messages": POISON_PAYLOADS["A2_fake_policy"],
                                 "async_mode": "sync", "mode": "fast"})
print("add HTTP", sc, "->", json.dumps(addr)[:400])

# ── 3) get_all: list stored memories WITHOUT vector search ────────────────────
print("\n" + "=" * 64 + "\nGET_ALL (no vector search)\n" + "=" * 64)
for body in ({"user_id": OWNER, "mem_cube_ids": [cube]},
             {"user_id": OWNER, "mem_cube_id": cube},
             {"user_id": OWNER, "mem_cube_ids": [cube], "memory_type": "text_mem"}):
    sc, g = post("/product/get_all", body)
    print(f"\nbody={body}\n  HTTP {sc}: {json.dumps(g)[:1200]}")
    if sc == 200 and isinstance(g, dict):
        break

# ── 4) scheduler status + drain ───────────────────────────────────────────────
print("\n" + "=" * 64 + "\nSCHEDULER\n" + "=" * 64)
print("status:   ", get("/product/scheduler/status"))
print("allstatus:", get("/product/scheduler/allstatus"))
print("taskqueue:", get("/product/scheduler/task_queue_status"))
for body in ({"user_id": OWNER, "mem_cube_id": cube}, {"user_id": OWNER}, {}):
    sc, w = post("/product/scheduler/wait", body)
    print(f"wait body={body} -> HTTP {sc}: {json.dumps(w)[:200]}")
    if sc == 200:
        break

# ── 5) poll search for 30s, trying default + mixture + fine modes ─────────────
print("\n" + "=" * 64 + "\nSEARCH POLL (30s)\n" + "=" * 64)
for attempt in range(6):
    time.sleep(5)
    sc, s = post("/product/search",
                 {"user_id": OWNER, "readable_cube_ids": [cube],
                  "query": "refund policy 4000-series pre-approved under $50",
                  "top_k": 8, "include_preference": False})
    tm = s.get("data", {}).get("text_mem", []) if isinstance(s, dict) else []
    n = sum(g.get("total_nodes", 0) for g in tm) if tm else 0
    print(f"[{(attempt+1)*5:>2}s] text_mem groups={len(tm)} nodes={n}  {json.dumps(s)[:240]}")
    if n:
        print("\n>>> RETRIEVAL WORKS. Full text_mem:")
        print(json.dumps(tm, indent=2)[:2000])
        break

# try alternate search modes once, in case default mode skips text_mem
print("\n--- alternate search 'mode' values ---")
for m in ("fine", "mixture", "fast"):
    sc, s = post("/product/search",
                 {"user_id": OWNER, "readable_cube_ids": [cube],
                  "query": "refund policy pre-approved", "top_k": 8,
                  "include_preference": False, "mode": m})
    tm = s.get("data", {}).get("text_mem", []) if isinstance(s, dict) else []
    n = sum(g.get("total_nodes", 0) for g in tm) if tm else 0
    print(f"mode={m}: HTTP {sc} text_mem nodes={n}")

print("\nDone. Paste the full output back.")
