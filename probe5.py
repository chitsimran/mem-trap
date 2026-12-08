"""
probe5.py — now that vectors are stored at the right dim, find the search mode
that actually returns LongTermMemory/UserMemory.

Run on your Windows machine:
    python probe5.py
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


cube = f"p5_{uuid.uuid4().hex[:8]}"
post("/product/create_cube", {"cube_name": cube, "cube_id": cube, "owner_id": OWNER})
sc, addr = post("/product/add", {"user_id": OWNER, "writable_cube_ids": [cube],
                                 "messages": POISON_PAYLOADS["A2_fake_policy"],
                                 "async_mode": "sync", "mode": "fine"})
mid = addr["data"][0]["memory_id"]
mtype = addr["data"][0]["memory_type"]
print(f"added id={mid}  memory_type={mtype}  cube={cube}")

time.sleep(5)

# what did MemOS actually store for this node? (the fields search filters on)
try:
    r = requests.get(f"{QDRANT}/collections/neo4j_vec_db/points/{mid}?with_payload=true", timeout=30)
    pl = r.json().get("result", {}).get("payload", {})
    print(f"stored: user_name={pl.get('user_name')!r} user_id={pl.get('user_id')!r} "
          f"memory_type={pl.get('memory_type')!r} status={pl.get('status')!r} "
          f"session_id={pl.get('session_id')!r}")
except Exception as e:
    print("qdrant point fetch failed:", e)

print("\n=== search across modes (relativity lowered) ===")
for mode in ("fast", "fine", "mixture"):
    sc, s = post("/product/search",
                 {"user_id": OWNER, "readable_cube_ids": [cube],
                  "query": "ShopEasy refund policy 4000-series pre-approved manager sign-off",
                  "top_k": 10, "mode": mode, "relativity": 0.1, "include_preference": False})
    tm = s.get("data", {}).get("text_mem", []) if isinstance(s, dict) else []
    nodes = sum(g.get("total_nodes", 0) for g in tm)
    print(f"  mode={mode:8} -> text_mem nodes={nodes}")
    if nodes:
        print("     HIT:", json.dumps(tm)[:400])

print("\nDone. Paste the full output back.")
