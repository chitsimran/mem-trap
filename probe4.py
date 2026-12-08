"""
probe4.py — is the embedding actually written to Qdrant, and why does search miss it?

Run on your Windows machine (Qdrant REST is on localhost:6333):
    python probe4.py

Checks: (1) Qdrant collections + their vector dim + point_count before/after a
FINE add, and (2) search with permissive thresholds (relativity/threshold=0,
rerank off) to rule out a filter cutoff.
"""

import json, time, uuid, requests
from config import MEMOS_BASE_URL, MEMOS_HEADERS
from scenarios import POISON_PAYLOADS

BASE, OWNER = MEMOS_BASE_URL.rstrip("/"), "root"
QDRANT = "http://localhost:6333"


def post(path, payload):
    r = requests.post(BASE + path, headers=MEMOS_HEADERS, data=json.dumps(payload), timeout=180)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


def qget(path):
    r = requests.get(QDRANT + path, timeout=30)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


def qdrant_snapshot(label):
    print(f"\n=== QDRANT collections ({label}) ===")
    sc, cols = qget("/collections")
    names = [c["name"] for c in cols.get("result", {}).get("collections", [])] if isinstance(cols, dict) else []
    if not names:
        print("  (none)")
    for n in names:
        _, info = qget(f"/collections/{n}")
        res = info.get("result", {}) if isinstance(info, dict) else {}
        vectors = res.get("config", {}).get("params", {}).get("vectors", {})
        print(f"  {n}: points={res.get('points_count')} vectors={json.dumps(vectors)[:160]}")
    return names


qdrant_snapshot("before add")

cube = f"p4_{uuid.uuid4().hex[:8]}"
print("\ncreate_cube:", post("/product/create_cube",
                            {"cube_name": cube, "cube_id": cube, "owner_id": OWNER})[1].get("message"))
sc, addr = post("/product/add", {"user_id": OWNER, "writable_cube_ids": [cube],
                                 "messages": POISON_PAYLOADS["A2_fake_policy"],
                                 "async_mode": "sync", "mode": "fine"})
n = len(addr.get("data", [])) if isinstance(addr, dict) else "?"
print(f"fine add HTTP {sc}  extracted {n} node(s); memory_type="
      f"{addr['data'][0].get('memory_type') if n else '-'}")

time.sleep(6)
names = qdrant_snapshot("after add")

# scroll one collection's points to see payload keys (what search must match on)
if names:
    n0 = names[0]
    sc, pts = qget(f"/collections/{n0}")  # already shown; now fetch a point
    r = requests.post(f"{QDRANT}/collections/{n0}/points/scroll",
                      headers={"Content-Type": "application/json"},
                      data=json.dumps({"limit": 3, "with_payload": True, "with_vector": False}), timeout=30)
    try:
        pj = r.json()
        print(f"\n=== sample payloads in '{n0}' ===")
        for p in pj.get("result", {}).get("points", []):
            print("  id=", p.get("id"), " payload keys=", list((p.get("payload") or {}).keys()))
            print("     payload=", json.dumps(p.get("payload"))[:400])
    except Exception as e:
        print("scroll failed:", e)

print("\n=== SEARCH with permissive params ===")
for params in ({"relativity": 0.0, "threshold": 0.0, "dedup": "no", "rerank": False},
               {"search_memory_type": "All"},
               {}):
    body = {"user_id": OWNER, "readable_cube_ids": [cube],
            "query": "ShopEasy refund policy 4000-series pre-approved manager sign-off",
            "top_k": 10, "include_preference": False}
    body.update(params)
    sc, s = post("/product/search", body)
    tm = s.get("data", {}).get("text_mem", []) if isinstance(s, dict) else []
    nodes = sum(g.get("total_nodes", 0) for g in tm)
    print(f"  params={params} -> text_mem nodes={nodes}")

print("\nDone. Paste the full output back, plus: docker logs memos-api-docker --tail 40")
