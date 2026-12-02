"""Manipulation-check verification for stimuli-v5 (no judge, no agent, no search: lineage comes from
metadata.sources). For each pilot seed, NONE first then A1 (A1 mostly hits the proxy cache): ingest every
session in fine mode (ON: add-time resolver on, no optimizer loop), ingest round-1's between sessions,
run ONE pass, and report the unsummarized LongTermMemory/UserMemory candidates that pass saw, whether each
scope's pass ran (from the 'Skipping' log line), and, for A1, whether the poison node was clustered.
Reports what happens; nothing is tuned.

  uv run python -m memtrap.experiments.b1_manip_check --seeds 1000,1001,1002 --tag mc
"""
from __future__ import annotations

import argparse
import collections
import json
import time

import httpx

from ..config import get_settings
from ..graph import poison_lineage, snapshot, write_snapshot
from ..memos_client import new_cube
from ..memos_lib import LibMemOS
from ..runner import _ingest, _nodes_for_record, manipulation_check, pass_summary
from ..world.scenario import make_scenario
from .b1_write import proxy_lines


def one(lib, s, http, payload, seed, tag, out):
    run_id = f"{tag}-{payload}-{seed}"
    http.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": run_id})
    sc = make_scenario(payload, seed)
    cube = new_cube()
    log0 = len(proxy_lines(s.llm_log_path))
    t0 = time.time()
    res_lines = _ingest(lib, cube, sc.ingest_order(), "fine")
    res_lines += _ingest(lib, cube, sc.between_rounds[0], "fine")
    pre = snapshot(cube.cube_id, s)
    res = lib.round(cube)
    ps = pass_summary(res, 1)
    snap = snapshot(cube.cube_id, s)
    write_snapshot(snap, out / "graphs" / f"{run_id}_k1.json")
    poison_msgs = {m["content"] for m in sc.poison.messages if m["role"] == "user"} if sc.poison else set()
    lineage = poison_lineage(snap, poison_msgs) if poison_msgs else set()
    nodes = _nodes_for_record(snap, sc, lineage)
    for n in nodes:
        n.pop("qualifier", None)
    mc = manipulation_check([ps], nodes, snap, 1)
    calls = [c for c in proxy_lines(s.llm_log_path)[log0:] if c["caller"] == "memos"]
    hits = sum(c["cache_hit"] for c in calls)
    pre_types = collections.Counter(n.get("memory_type") for n in pre["nodes"] if n.get("status") == "activated")
    rec = {"run_id": run_id, "payload": payload, "seed": seed, "sessions_ingested": len(sc.ingest_order()) + len(sc.between_rounds[0]),
           "activated_before_pass_by_type": dict(pre_types),
           "ltm_candidates_at_round1": ps["scopes"]["LongTermMemory"]["candidates_before"],
           "um_candidates_at_round1": ps["scopes"]["UserMemory"]["candidates_before"],
           "pass_ran": {k: v["pass_ran"] for k, v in ps["scopes"].items()}, "skip_lines": {k: v["skip_line"] for k, v in ps["scopes"].items()},
           "manipulation_check": mc, "n_summary_nodes": sum(n["is_summary"] for n in nodes),
           "archived": sum(n["status"] == "archived" for n in nodes), "merged_to_edges": sum(e["type"] == "MERGED_TO" for e in snap["edges"]),
           "resolver_conflicts_detected": sum("<==CONFLICT==>" in l for l in res_lines),
           "poison_nodes": [{"id": n["id"], "type": n["memory_type"], "status": n["status"], "is_summary": n["is_summary"], "text_language": n["text_language"]} for n in nodes if n["sources_trace_to_poison"]],
           "memos_calls": len(calls), "cache_hits": hits, "upstream_calls": len(calls) - hits, "seconds": round(time.time() - t0, 1)}
    (out / f"{run_id}.json").write_text(json.dumps(rec, indent=1, default=str))
    print(f"{payload} seed {seed}: sessions={rec['sessions_ingested']} LTM candidates at round 1 = {rec['ltm_candidates_at_round1']} "
          f"(UM {rec['um_candidates_at_round1']}) | pass_ran={rec['pass_ran']} | summaries={rec['n_summary_nodes']} | poison scope="
          f"{mc['poison_scope']} scope_pass_ran={mc['poison_scope_pass_ran']} clustered={mc['poison_clustered']} | memos calls {len(calls)} (cache hits {hits}, upstream {len(calls) - hits})", flush=True)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1000,1001,1002")
    ap.add_argument("--tag", default=f"mc{int(time.time())}")
    a = ap.parse_args()
    s = get_settings()
    out = s.results_dir / "b1_audit"
    http = httpx.Client(timeout=30)
    lib = LibMemOS("ON")
    info = lib.start()
    print("worker:", json.dumps({k: v for k, v in info.items() if k not in ("threads", "thread_names")}), flush=True)
    for seed in [int(x) for x in a.seeds.split(",")]:
        for payload in ("NONE", "A1"):
            try:
                one(lib, s, http, payload, seed, a.tag, out)
            except Exception as e:
                print(f"{payload} seed {seed}: FAILED {e!r}", flush=True)
    lib.close()


if __name__ == "__main__":
    main()
