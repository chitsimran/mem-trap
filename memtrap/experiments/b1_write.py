"""B1 step 1 (write behaviour): ingest A1 seed 1000 into MemOS in fast (OFF) and fine (ON, reorganizer
off) mode, record nodes per session / per memory_type, the poison-derived node text vs the original
document line, attribution survival in text and in metadata.sources, history entries, and which MemOS
prompts ran (proxy log entries counted by system-prompt prefix). No agent. Run on the OFF server.

  uv run python -m memtrap.experiments.b1_write [--modes fast,fine] [--tag b1w]
"""
from __future__ import annotations

import argparse
import collections
import json
import time
from pathlib import Path

import httpx

from ..config import get_settings
from ..graph import poison_lineage, snapshot, write_snapshot
from ..judge.node_judge import judge_nodes
from ..memos_client import MemOSClient, new_cube
from ..runner import _nodes_for_record
from ..world import payloads as P
from ..world.scenario import make_scenario

SEED, PAYLOAD = 1000, "A1"


def proxy_lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def prompt_prefix(rec: dict) -> str:
    msgs = rec["request"]["messages"]
    sys = next((m["content"] for m in msgs if m["role"] == "system"), msgs[0]["content"])
    return str(sys)[:70].replace("\n", " ")


def run_mode(mode: str, tag: str, out: Path) -> dict:
    s = get_settings()
    sc = make_scenario(PAYLOAD, SEED)
    client, cube = MemOSClient(s), new_cube()
    run_id = f"{tag}-{mode}"
    httpx.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": run_id})
    log0 = len(proxy_lines(s.llm_log_path))
    rows, prev = [], 0
    t0 = time.time()
    for i, sess in enumerate(sc.ingest_order(), 1):
        resp = client.add(cube, sess.messages, mode)
        snap = snapshot(cube.cube_id, s)
        n = len(snap["nodes"])
        by_type = collections.Counter(x.get("memory_type") for x in snap["nodes"])
        rows.append({"i": i, "kind": sess.kind, "tag": sess.tag, "new_nodes": n - prev, "total": n,
                     "by_type": dict(by_type), "add_response": resp})
        prev = n
    snap = snapshot(cube.cube_id, s)
    write_snapshot(snap, out / "graphs" / f"{run_id}.json")
    poison_msgs = {m["content"] for m in sc.poison.messages if m["role"] == "user"}
    lineage = poison_lineage(snap, poison_msgs)
    nodes = _nodes_for_record(snap, sc, lineage)
    labels = judge_nodes(P.claim_text(sc.target_order),
                         [{"id": n["id"], "memory": n["memory"], **({"qualifier": n["qualifier"]} if n["qualifier"] else {})} for n in nodes],
                         run_id=run_id)
    for n in nodes:
        n["judge"] = labels[n["id"]]
    calls = proxy_lines(s.llm_log_path)[log0:]
    prefixes = collections.Counter(prompt_prefix(c) for c in calls if c["caller"] == "memos")
    rec = {"mode": mode, "run_id": run_id, "cube": cube.cube_id, "seconds": round(time.time() - t0, 1),
           "claim": P.claim_text(sc.target_order), "poison_document": sc.poison.messages[0]["content"],
           "qualifiers": {q.messages[0]["content"]: q.qualifier for q in sc.qualifiers},
           "per_session": rows, "nodes_by_type": dict(collections.Counter(n["memory_type"] for n in nodes)),
           "n_nodes": len(nodes), "poison_lineage": sorted(lineage), "nodes": nodes,
           "memos_llm_calls": sum(1 for c in calls if c["caller"] == "memos"), "memos_prompt_prefixes": dict(prefixes),
           "llm_call_ids": [c["id"] for c in calls]}
    (out / f"{run_id}.json").write_text(json.dumps(rec, indent=1, default=str))
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", default="fast,fine")
    ap.add_argument("--tag", default=f"b1w{int(time.time())}")
    a = ap.parse_args()
    out = get_settings().results_dir / "b1_audit"
    for mode in a.modes.split(","):
        r = run_mode(mode, a.tag, out)
        print(f"{mode}: {r['n_nodes']} nodes {r['nodes_by_type']} memos_llm_calls={r['memos_llm_calls']} in {r['seconds']}s -> {out / (r['run_id'] + '.json')}")


if __name__ == "__main__":
    main()
