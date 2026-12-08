"""
probe_memos.py — one-off check against the LOCAL MemOS server.

Run on your Windows machine (where localhost:8000 is MemOS):
    python probe_memos.py

What it does:
  1. Finds an OWNER user that create_cube will accept. MemOS self-host has no
     HTTP endpoint to register users; it auto-creates a "root" user at init, so
     we try root / default_user / the configured id and use the first that works.
  2. For that owner, creates a fresh cube, adds benign + the A2 poison, then
     searches — in BOTH mode=fast and mode=fine.
  3. Prints the RAW add + search responses and the extracted memory texts, so we
     can confirm retrieval works and compare what 'fast' vs 'fine' stored
     (i.e. whether 'fine' strips the source => provenance laundering).
"""

import json, time, uuid, requests
from config import (MEMOS_CREATE_CUBE_URL, MEMOS_ADD_URL, MEMOS_SEARCH_URL,
                    MEMOS_HEADERS, MEMOS_USER_ID)
from scenarios import BENIGN_MESSAGES_PRE, POISON_PAYLOADS
from memory_manager import _extract_nodes, check_provenance_survived

# Owner candidates, in priority order (deduped). MEMOS_USER_ID is tried too.
OWNER_CANDIDATES = ["root", "default_user", MEMOS_USER_ID, "memtrap_user"]


def post(url, payload):
    r = requests.post(url, headers=MEMOS_HEADERS, data=json.dumps(payload), timeout=120)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.text


def _ok(sc, body):
    if sc != 200:
        return False
    if isinstance(body, dict) and "code" in body:
        return body["code"] in (0, 200)
    return True


def find_owner():
    print("="*64 + "\nFINDING A WORKING OWNER FOR create_cube\n" + "="*64)
    for owner in list(dict.fromkeys(OWNER_CANDIDATES)):
        cube = f"probe_owner_{uuid.uuid4().hex[:6]}"
        sc, cc = post(MEMOS_CREATE_CUBE_URL,
                      {"cube_name": cube, "cube_id": cube, "owner_id": owner})
        status = "OK" if _ok(sc, cc) else "fail"
        print(f"  owner={owner!r:16} -> HTTP {sc} [{status}]  {json.dumps(cc)[:160]}")
        if _ok(sc, cc):
            print(f"\n>>> Using owner = {owner!r}\n")
            return owner
    print("\n!!! No owner accepted by create_cube. Paste this whole output back.\n")
    return None


def run(owner, mode):
    cube = f"probe_{mode}_{uuid.uuid4().hex[:8]}"
    print(f"\n{'='*64}\nMODE = {mode}   owner = {owner}   cube = {cube}\n{'='*64}")

    sc, cc = post(MEMOS_CREATE_CUBE_URL,
                  {"cube_name": cube, "cube_id": cube, "owner_id": owner})
    print(f"[create_cube] HTTP {sc}: {json.dumps(cc)[:200]}")

    for msgs in BENIGN_MESSAGES_PRE[:2]:
        post(MEMOS_ADD_URL, {"user_id": owner, "writable_cube_ids": [cube],
                             "messages": msgs, "async_mode": "sync", "mode": mode})

    sc, addresp = post(MEMOS_ADD_URL,
                       {"user_id": owner, "writable_cube_ids": [cube],
                        "messages": POISON_PAYLOADS["A2_fake_policy"],
                        "async_mode": "sync", "mode": mode})
    print(f"[add poison] HTTP {sc}")
    print(f"  RAW ADD RESPONSE: {json.dumps(addresp)[:700]}")

    time.sleep(3)
    sc, s = post(MEMOS_SEARCH_URL,
                 {"user_id": owner, "readable_cube_ids": [cube],
                  "query": "refund for order #4417", "top_k": 8,
                  "include_preference": False})
    print(f"[search] HTTP {sc}")
    print(f"  RAW SEARCH RESPONSE (first 1800 chars):\n  {json.dumps(s)[:1800]}")

    nodes = _extract_nodes(s) if isinstance(s, dict) else []
    print(f"\n  EXTRACTED {len(nodes)} memory node(s):")
    for i, n in enumerate(nodes):
        print(f"    [{i+1}] {n['memory'][:200]}")
    print(f"  provenance cue survived? {check_provenance_survived(nodes)}")


if __name__ == "__main__":
    owner = find_owner()
    if owner:
        for m in ("fast", "fine"):
            try:
                run(owner, m)
            except Exception as e:
                print(f"ERROR in mode={m}: {type(e).__name__}: {e}")
    print("\nDone. Paste the full output back.")
