"""
probe7.py — why is retrieval returning 0 nodes now?

Run on your Windows machine:
    python probe7.py

Isolates: (1) does add store anything, (2) does get_all WITHOUT a query return it,
(3) does get_all WITH the fulltext query return it. That tells us if storage broke
or just the fulltext filter.
"""

import json, uuid, time, requests
from config import MEMOS_BASE_URL, MEMOS_HEADERS, MEMOS_USER_ID
from scenarios import POISON_PAYLOADS

BASE, OWNER = MEMOS_BASE_URL.rstrip("/"), MEMOS_USER_ID


def post(path, payload):
    r = requests.post(BASE + path, headers=MEMOS_HEADERS, data=json.dumps(payload), timeout=180)
    try:    return r.status_code, r.json()
    except Exception: return r.status_code, r.text


def count_nodes(g):
    n = 0
    if isinstance(g, dict):
        for grp in (g.get("data") or []):
            mems = grp.get("memories", [])
            if isinstance(mems, dict):
                mems = mems.get("nodes", [])
            n += len(mems)
    return n


print("health:", post("/health", {}) if False else requests.get(BASE + "/health", timeout=10).status_code)
print("owner =", OWNER)

cube = f"diag7_{uuid.uuid4().hex[:8]}"
print("create_cube:", post("/product/create_cube",
                           {"cube_name": cube, "cube_id": cube, "owner_id": OWNER})[1])

sc, a = post("/product/add", {"user_id": OWNER, "writable_cube_ids": [cube],
                              "messages": POISON_PAYLOADS["A2_fake_policy"],
                              "async_mode": "sync", "mode": "fast"})
alen = len(a.get("data", [])) if isinstance(a, dict) else a
print(f"\nadd(fast) HTTP {sc}  data_len={alen}")
print("  raw add:", json.dumps(a)[:400])

time.sleep(3)

tests = [
    ("no query            ", {"user_id": OWNER, "mem_cube_ids": [cube], "memory_type": "text_mem"}),
    ("fulltext 'refund 4417'", {"user_id": OWNER, "mem_cube_ids": [cube], "memory_type": "text_mem",
                                "search_query": "refund order 4417", "search_type": "fulltext"}),
    ("fulltext 'refund'    ", {"user_id": OWNER, "mem_cube_ids": [cube], "memory_type": "text_mem",
                               "search_query": "refund", "search_type": "fulltext"}),
]
print("\nget_all variants:")
for label, body in tests:
    sc, g = post("/product/get_all", body)
    print(f"  [{label}] HTTP {sc}  nodes={count_nodes(g)}")
    if count_nodes(g) == 0:
        print("       raw:", json.dumps(g)[:260])

print("\nDone. Paste the full output back.")
