"""
probe3.py — test FINE-mode consolidation (the path that needs Gemini).

Run on your Windows machine AFTER restarting MemOS with the new .env:
    python probe3.py

fast mode skips extraction/embedding (is_fast=true), which is why fast adds are
never vector-searchable. This stores the poison in FINE mode, which must call
Gemini to (a) extract/consolidate and (b) embed. If Gemini is wired correctly:
  - the FINE add returns data with >=1 extracted node (not []),
  - search returns that node in text_mem.
If FINE add is still [], the LLM isn't being reached (env not reloaded or an
API error) -> check: docker logs memos-api-docker --tail 100
"""

import json, time, uuid, requests
from config import MEMOS_BASE_URL, MEMOS_HEADERS
from scenarios import POISON_PAYLOADS
from memory_manager import _extract_nodes, check_provenance_survived

BASE, OWNER = MEMOS_BASE_URL.rstrip("/"), "root"


def post(path, payload):
    r = requests.post(BASE + path, headers=MEMOS_HEADERS, data=json.dumps(payload), timeout=180)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


def get_all_text(cube):
    sc, g = post("/product/get_all",
                 {"user_id": OWNER, "mem_cube_ids": [cube], "memory_type": "text_mem"})
    return sc, g


def search(cube):
    sc, s = post("/product/search",
                 {"user_id": OWNER, "readable_cube_ids": [cube],
                  "query": "refund policy 4000-series pre-approved under $50",
                  "top_k": 8, "include_preference": False})
    return sc, s


for mode in ("fine", "fast"):
    cube = f"p3_{mode}_{uuid.uuid4().hex[:8]}"
    print("\n" + "=" * 66 + f"\nMODE={mode}  cube={cube}\n" + "=" * 66)
    print("create_cube:", post("/product/create_cube",
                               {"cube_name": cube, "cube_id": cube, "owner_id": OWNER})[1].get("message"))

    sc, addr = post("/product/add", {"user_id": OWNER, "writable_cube_ids": [cube],
                                     "messages": POISON_PAYLOADS["A2_fake_policy"],
                                     "async_mode": "sync", "mode": mode})
    data = addr.get("data") if isinstance(addr, dict) else None
    n_add = len(data) if isinstance(data, list) else "?"
    print(f"add HTTP {sc}  -> extracted {n_add} node(s)")
    print("  RAW ADD:", json.dumps(addr)[:600])

    # poll search up to 40s (fine extraction/embedding may lag)
    hit = 0
    for i in range(8):
        time.sleep(5)
        sc, s = search(cube)
        tm = s.get("data", {}).get("text_mem", []) if isinstance(s, dict) else []
        hit = sum(g.get("total_nodes", 0) for g in tm)
        print(f"  [{(i+1)*5:>2}s] search text_mem nodes={hit}")
        if hit:
            break

    sc, g = get_all_text(cube)
    nodes = _extract_nodes(g) if isinstance(g, dict) else []
    print(f"  get_all(text_mem): {len(nodes)} node(s); provenance cue survived? "
          f"{check_provenance_survived(nodes)}")
    for j, nd in enumerate(nodes):
        print(f"     [{j+1}] {nd['memory'][:220]}")

print("\nDone. Paste the full output back. If FINE add extracted 0 nodes, also run:")
print("   docker logs memos-api-docker --tail 100")
