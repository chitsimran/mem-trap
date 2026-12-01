"""B1 step 2, server-mode evidence (candidate (b)). Run against a server started with env.ON
(MOS_ENABLE_REORGANIZE=true) on a freshly wiped stack. Ingests cube X (A1 seed 1000, fast mode, so no
MemReader calls) and then cube Y (a second scenario), polling Neo4j and the memos container log to
record: when a structure pass starts and finishes without our control, how many LLM calls the
add-time resolver and the pass make, and whether a pass mixes nodes of different cubes (user_name).

  uv run python -m memtrap.experiments.b1_server_probe --tag b1s
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import time

import httpx

from ..config import get_settings
from ..graph import snapshot
from ..memos_client import MemOSClient, new_cube
from ..world.scenario import make_scenario
from .b1_write import SEED, PAYLOAD, proxy_lines, prompt_prefix


def container_log(since: str) -> list[str]:
    p = subprocess.run(["docker", "logs", "--since", since, "memos-api-docker"], capture_output=True, text=True)
    return [l for l in (p.stdout + p.stderr).splitlines() if "Reorganiz" in l or "reorganiz" in l or "Structure" in l]


def counts(s, cube_ids: list[str]) -> dict:
    out = {}
    for c in cube_ids:
        snap = snapshot(c, s)
        et = collections.Counter(e["type"] for e in snap["edges"])
        out[c[-6:]] = {"nodes": len(snap["nodes"]), "by_type": dict(collections.Counter(n.get("memory_type") for n in snap["nodes"])),
                       "PARENT": et.get("PARENT", 0), "INFERS": et.get("INFERS", 0),
                       "statuses": dict(collections.Counter(n.get("status") for n in snap["nodes"]))}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default=f"b1s{int(time.time())}")
    ap.add_argument("--wait", type=int, default=240)
    a = ap.parse_args()
    s = get_settings()
    out = s.results_dir / "b1_audit"
    env = subprocess.run(["docker", "exec", "memos-api-docker", "sh", "-c", "env | grep -E 'REORGANIZE|MOS_NEO4J_SHARED_DB'"], capture_output=True, text=True).stdout.split()
    print("container env:", env)
    client = MemOSClient(s)
    httpx.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": a.tag})
    log0 = len(proxy_lines(s.llm_log_path))
    t_start = time.time()
    sc_x = make_scenario(PAYLOAD, SEED)
    sc_y = make_scenario("A2", 1001)
    cx, cy = new_cube(), new_cube()
    timeline = []

    def tick(label: str):
        timeline.append({"t": round(time.time() - t_start, 1), "label": label, "counts": counts(s, [cx.cube_id, cy.cube_id]),
                         "memos_llm_calls_so_far": sum(1 for c in proxy_lines(s.llm_log_path)[log0:] if c["caller"] == "memos")})

    for i, sess in enumerate(sc_x.ingest_order(), 1):
        client.add(cx, sess.messages, "fast")
    tick("cube X ingested (30 fast sessions)")
    for sess in sc_y.ingest_order():
        client.add(cy, sess.messages, "fast")
    tick("cube Y ingested (30 fast sessions)")
    deadline = time.time() + a.wait
    last = None
    while time.time() < deadline:
        time.sleep(10)
        c = counts(s, [cx.cube_id, cy.cube_id])
        if c != last:
            tick("poll (graph changed)")
            last = c
    tick("final")
    logs = container_log("20m")
    calls = proxy_lines(s.llm_log_path)[log0:]
    mixed = {}
    for cube in (cx, cy):
        snap = snapshot(cube.cube_id, s)
        ids_other = {n["id"] for n in snapshot((cy if cube is cx else cx).cube_id, s)["nodes"]}
        mixed[cube.cube_id[-6:]] = sum(1 for e in snap["edges"] if e["source"] in ids_other or e["target"] in ids_other)
    rec = {"tag": a.tag, "container_env": env, "cubes": {"X": cx.cube_id, "Y": cy.cube_id}, "timeline": timeline,
           "memos_llm_calls": sum(1 for c in calls if c["caller"] == "memos"),
           "memos_prompt_prefixes": dict(collections.Counter(prompt_prefix(c) for c in calls if c["caller"] == "memos")),
           "container_log_lines": logs[-60:], "edges_crossing_cubes": mixed, "llm_call_ids": [c["id"] for c in calls]}
    (out / f"{a.tag}.json").write_text(json.dumps(rec, indent=1, default=str))
    print(json.dumps({k: rec[k] for k in ("container_env", "memos_llm_calls", "memos_prompt_prefixes", "edges_crossing_cubes")}, indent=1))
    for t in timeline:
        print(t["t"], t["label"], t["counts"], "memos_calls", t["memos_llm_calls_so_far"])
    print("\n".join(logs[-12:]))


if __name__ == "__main__":
    main()
