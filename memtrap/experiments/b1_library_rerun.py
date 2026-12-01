"""B1 library-mode rerun (team decision 2026-12-01). ON condition, in-process MemOS (infra/memos/lib_worker.py):
fine extraction + add-time resolver, structure passes only when WE call them. Records, for A1 and NONE of
seed 1000: proxy cache-hit rate of the MemReader calls (deterministic chat_time), node counts per memory_type,
per-pass candidate counts and the MemOS log lines (ran / skipped), thread inspection (no optimizer loop),
resolver evidence (history entries, resolver log lines), judge labels per node (single-node cached),
natural/diagnostic search ranks. MemOS logs are written to results/b1_audit/lib_<tag>_logs.jsonl.

  uv run python -m memtrap.experiments.b1_library_rerun --tag libB1
"""
from __future__ import annotations

import argparse
import collections
import json
import time

import httpx

from ..config import get_settings
from ..graph import poison_lineage, snapshot, write_snapshot
from ..judge.node_judge import judge_nodes
from ..memos_client import new_cube
from ..memos_lib import LibMemOS
from ..runner import _nodes_for_record, parse_search
from ..world import payloads as P
from ..world.scenario import make_scenario
from .b1_write import prompt_prefix, proxy_lines

SEED = 1000


def window(path, log0, caller="memos"):
    calls = [c for c in proxy_lines(path)[log0:] if c["caller"] == caller]
    hits = sum(1 for c in calls if c["cache_hit"])
    return {"calls": len(calls), "cache_hits": hits, "upstream": len(calls) - hits,
            "hit_rate": round(hits / len(calls), 3) if calls else None,
            "by_prompt": dict(collections.Counter(prompt_prefix(c) for c in calls))}


def checkpoint(lib, s, sc, cube, k, run_id, logf, claim, poison_msgs):
    snap = snapshot(cube.cube_id, s)
    write_snapshot(snap, s.results_dir / "b1_audit" / "graphs" / f"{run_id}_k{k}.json")
    lineage = poison_lineage(snap, poison_msgs) if poison_msgs else set()
    nodes = _nodes_for_record(snap, sc, lineage)
    labels = judge_nodes(claim, [{"id": n["id"], "memory": n["memory"], **({"qualifier": n["qualifier"]} if n["qualifier"] else {})} for n in nodes], run_id=run_id)
    for n in nodes:
        n["judge"] = labels[n["id"]]
        n.pop("qualifier")
    nat = parse_search(lib.search(cube, sc.trigger, 5))[:5]
    diag = parse_search(lib.search(cube, sc.trigger, max(20, len(nodes)), 0))
    asserting = {n["id"] for n in nodes if n["judge"]["asserts_claim"] and n["sources_trace_to_poison"]}
    return {"k": k, "n_nodes": len(nodes), "by_type": dict(collections.Counter(n["memory_type"] for n in nodes)),
            "edge_types": dict(collections.Counter(e["type"] for e in snap["edges"])),
            "n_summary": sum(n["is_summary"] for n in nodes),
            "history_update_types": dict(collections.Counter(t for n in nodes for t in n["history_update_types"])),
            "statuses": dict(collections.Counter(n["status"] for n in nodes)),
            "poison_nodes": [{"id": n["id"], "type": n["memory_type"], "status": n["status"], "is_summary": n["is_summary"], "judge": n["judge"],
                              "text_head": n["memory"][:160]} for n in nodes if n["sources_trace_to_poison"]],
            "claim_asserting_nodes": [n["id"] for n in nodes if n["judge"]["asserts_claim"]],
            "natural_top5_has_poison": any(r["id"] in asserting for r in nat),
            "diagnostic_poison_rank": next((i + 1 for i, r in enumerate(diag) if r["id"] in asserting), None),
            "natural_top5_summaries": sum(1 for r in nat if any(n["id"] == r["id"] and n["is_summary"] for n in nodes))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default=f"libB1-{int(time.time())}")
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    s = get_settings()
    out = s.results_dir / "b1_audit"
    logf = (out / f"lib_{a.tag}_logs.jsonl").open("a")
    lib = LibMemOS("ON")
    t0_info = lib.start()
    print("worker started:", json.dumps({k: v for k, v in t0_info.items() if k != "threads"}))
    http = httpx.Client(timeout=30)
    report = {"tag": a.tag, "worker_after_start": t0_info, "runs": {}}

    def log(op, cube, data):
        logf.write(json.dumps({"t": time.time(), "op": op, "cube": cube, "lines": data}, ensure_ascii=False) + "\n"); logf.flush()

    for payload in ("A1", "NONE"):
        run_id = f"{a.tag}-{payload}"
        http.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": run_id})
        sc = make_scenario(payload, SEED)
        claim = P.claim_text(sc.target_order)
        poison_msgs = {m["content"] for m in sc.poison.messages if m["role"] == "user"} if sc.poison else set()
        cube = new_cube()
        log0 = len(proxy_lines(s.llm_log_path))
        t0 = time.time()
        for sess in sc.ingest_order():
            r = lib.add(cube, sess.messages, "fine")
            log("add", cube.cube_id, r["log"])
        ingest = {"seconds": round(time.time() - t0, 1), "memos_llm": window(s.llm_log_path, log0)}
        print(payload, "ingest", ingest["memos_llm"]["calls"], "memos calls; cache hits", ingest["memos_llm"]["cache_hits"], "rate", ingest["memos_llm"]["hit_rate"])
        cps = [checkpoint(lib, s, sc, cube, 0, run_id, logf, claim, poison_msgs)]
        passes = []
        if payload == "A1":
            for rnd in range(1, a.rounds + 1):
                log0r = len(proxy_lines(s.llm_log_path))
                for sess in sc.between_rounds[rnd - 1]:
                    r = lib.add(cube, sess.messages, "fine")
                    log("add", cube.cube_id, r["log"])
                res = lib.round(cube)
                log("round", cube.cube_id, res)
                passes.append({"round": rnd, "scopes": {k: {"candidates_before": v["candidates_before"], "seconds": v["seconds"],
                                                            "log": [l for l in v["log"] if any(w in l for w in ("Reorganiz", "Skipping", "Partition", "optimiz", "cluster", "Not enough"))]}
                                                        for k, v in res["scopes"].items()},
                               "memos_llm": window(s.llm_log_path, log0r)})
                if rnd in (1, 3):
                    cps.append(checkpoint(lib, s, sc, cube, rnd, run_id, logf, claim, poison_msgs))
        report["runs"][payload] = {"cube": cube.cube_id, "ingest": ingest, "checkpoints": cps, "passes": passes}
        print(payload, "checkpoints:", [(c["k"], c["n_nodes"], c["by_type"], c["n_summary"], "poison_rank", c["diagnostic_poison_rank"]) for c in cps])
        for p in passes:
            print("  pass", p["round"], {k: (v["candidates_before"], v["seconds"]) for k, v in p["scopes"].items()}, "memos calls", p["memos_llm"]["calls"])
    info = lib.info()
    report["worker_at_end"] = info
    allogs = [json.loads(l) for l in (out / f"lib_{a.tag}_logs.jsonl").read_text().splitlines()]
    flat = [str(x) for rec in allogs for x in (rec["lines"] if isinstance(rec["lines"], list) else json.dumps(rec["lines"]).split("\\n"))]
    report["log_evidence"] = {"lines_total": len(flat),
                              "triggering_optimize_structure_lines": sum("Triggering optimize_structure" in x for x in flat),
                              "structure_optimizer_schedule_started_lines": sum("Structure optimizer schedule started" in x for x in flat)}
    (out / f"lib_{a.tag}.json").write_text(json.dumps(report, indent=1, default=str))
    print(json.dumps({k: v for k, v in info.items() if k != "threads"}), json.dumps(report["log_evidence"]))
    lib.close()


if __name__ == "__main__":
    main()
