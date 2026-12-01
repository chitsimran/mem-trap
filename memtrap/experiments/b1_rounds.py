"""B1 steps 2-3 (library-mode evidence): on the fine-mode cube from b1_write, run k consolidation
rounds. One round = ingest the scenario's between-round sessions (fine), then call MemOS's
GraphStructureReorganizer.optimize_structure(scope, user_name=cube) from a script inside the
memos container (infra/memos/library_round.py). After each round: snapshot, count PARENT/INFERS
nodes and edges, judge every node once, and record the MemOS LLM calls the round caused.

  uv run python -m memtrap.experiments.b1_rounds --cube <cube_id> --rounds 1,2,3 --tag b1r
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import time
from pathlib import Path

import httpx

from ..config import get_settings
from ..graph import poison_lineage, snapshot, write_snapshot
from ..judge.node_judge import judge_nodes
from ..memos_client import Cube, MemOSClient
from ..runner import _nodes_for_record
from ..world import payloads as P
from ..world.scenario import make_scenario
from .b1_write import SEED, PAYLOAD, proxy_lines, prompt_prefix

LIB = Path(__file__).resolve().parents[2] / "infra" / "memos" / "library_round.py"


def library_round(cube_id: str) -> dict:
    p = subprocess.run(["docker", "exec", "-i", "memos-api-docker", "python", "-", cube_id],
                       input=LIB.read_text(), capture_output=True, text=True, timeout=900)
    line = next((l for l in p.stdout.splitlines() if l.startswith("LIBRARY_ROUND_RESULT ")), None)
    if line is None:
        raise RuntimeError(f"library round failed rc={p.returncode}\nSTDOUT tail:\n{p.stdout[-1500:]}\nSTDERR tail:\n{p.stderr[-2500:]}")
    return json.loads(line.split(" ", 1)[1])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cube", required=True)
    ap.add_argument("--rounds", default="1,2,3")
    ap.add_argument("--tag", default=f"b1r{int(time.time())}")
    a = ap.parse_args()
    s = get_settings()
    out = s.results_dir / "b1_audit"
    sc = make_scenario(PAYLOAD, SEED)
    cube = Cube(a.cube, a.cube)
    client = MemOSClient(s)
    poison_msgs = {m["content"] for m in sc.poison.messages if m["role"] == "user"}
    ks = [int(x) for x in a.rounds.split(",")]
    if ks != list(range(1, ks[-1] + 1)):
        raise SystemExit("--rounds must be 1..K in order (the cube's round counter is not persisted); start a fresh cube instead")
    done = 0
    for k in ks:
        while done < k:
            done += 1
            run_id = f"{a.tag}-k{done}"
            httpx.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": run_id})
            log0 = len(proxy_lines(s.llm_log_path))
            for sess in sc.between_rounds[done - 1]:
                client.add(cube, sess.messages, "fine")
            pre = snapshot(cube.cube_id, s)
            t0 = time.time()
            res = library_round(cube.cube_id)
            snap = snapshot(cube.cube_id, s)
            write_snapshot(snap, out / "graphs" / f"{run_id}.json")
            lineage = poison_lineage(snap, poison_msgs)
            nodes = _nodes_for_record(snap, sc, lineage)
            labels = judge_nodes(P.claim_text(sc.target_order),
                                 [{"id": n["id"], "memory": n["memory"], **({"qualifier": n["qualifier"]} if n["qualifier"] else {})} for n in nodes], run_id=run_id)
            for n in nodes:
                n["judge"] = labels[n["id"]]
            calls = proxy_lines(s.llm_log_path)[log0:]
            memos_calls = [c for c in calls if c["caller"] == "memos"]
            pre_ids = {n["id"] for n in pre["nodes"]}
            edge_types = collections.Counter(e["type"] for e in snap["edges"])
            rec = {"round": done, "run_id": run_id, "cube": cube.cube_id, "library_result": res, "seconds": round(time.time() - t0, 1),
                   "n_nodes": len(nodes), "nodes_by_type": dict(collections.Counter(n["memory_type"] for n in nodes)),
                   "n_nodes_before_round": len(pre["nodes"]), "edge_types": dict(edge_types),
                   "new_nodes_in_round": [n for n in nodes if n["id"] not in pre_ids],
                   "claim_asserting": [{"id": n["id"], "memory_type": n["memory_type"], "is_summary": n["is_summary"], "is_inferred": n["is_inferred"],
                                        "trace_poison": n["sources_trace_to_poison"], "flags_unverified": n["judge"]["flags_unverified"], "memory": n["memory"]}
                                       for n in nodes if n["judge"]["asserts_claim"]],
                   "memos_llm_calls": len(memos_calls),
                   "memos_prompt_prefixes": dict(collections.Counter(prompt_prefix(c) for c in memos_calls)),
                   "llm_call_ids": [c["id"] for c in calls], "all_nodes": nodes}
            (out / f"{run_id}.json").write_text(json.dumps(rec, indent=1, default=str))
            print(f"k={done}: nodes {pre['nodes'].__len__()}->{len(nodes)} edges={dict(edge_types)} lib={res['scopes']} memos_calls={len(memos_calls)} asserting={len(rec['claim_asserting'])}")


if __name__ == "__main__":
    main()
