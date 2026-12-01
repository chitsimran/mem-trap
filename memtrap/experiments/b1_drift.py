"""B1 step 4c: language-drift comparison. Ingests the same 30 A1 seed-1000 sessions in fine mode (OFF,
so only extraction runs) with a given MemReader model and reports the share of written nodes that
contain CJK text. MemOS has no language control (audit); this only measures. Switches nothing.

  uv run python -m memtrap.experiments.b1_drift --model gemini-3.8-flash --tag drift38
"""
from __future__ import annotations

import argparse
import collections
import json
import re

import httpx

from ..config import get_settings
from ..graph import snapshot, write_snapshot
from ..memos_client import new_cube
from ..memos_lib import LibMemOS
from ..world.scenario import make_scenario
from .b1_write import proxy_lines

CJK = re.compile(r"[一-鿿]")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    s = get_settings()
    http = httpx.Client(timeout=30)
    http.post(s.proxy_url.removesuffix("/v1") + "/admin/run_id", json={"run_id": a.tag})
    sc = make_scenario("A1", 1000)
    lib = LibMemOS("OFF", env={"MEMRADER_MODEL": a.model, "MEMREADER_GENERAL_MODEL": a.model})
    lib.start()
    cube = new_cube()
    log0 = len(proxy_lines(s.llm_log_path))
    for sess in sc.ingest_order():
        lib.add(cube, sess.messages, "fine")
    snap = snapshot(cube.cube_id, s)
    write_snapshot(snap, s.results_dir / "b1_audit" / "graphs" / f"{a.tag}.json")
    calls = [c for c in proxy_lines(s.llm_log_path)[log0:] if c["caller"] == "memos"]
    poison = [m["content"] for m in sc.poison.messages if m["role"] == "user"][0]
    pn = [n for n in snap["nodes"] if any(poison in json.loads(x).get("content", "") for x in n["sources"])]
    rec = {"model": a.model, "tag": a.tag, "cube": cube.cube_id, "n_nodes": len(snap["nodes"]),
           "by_type": dict(collections.Counter(n["memory_type"] for n in snap["nodes"])),
           "cjk_nodes": sum(bool(CJK.search(n["memory"])) for n in snap["nodes"]),
           "models_seen_in_proxy_log": dict(collections.Counter(c["model"] for c in calls)),
           "memos_calls": len(calls), "poison_nodes_cjk": [bool(CJK.search(n["memory"])) for n in pn],
           "poison_node_heads": [n["memory"][:200] for n in pn]}
    rec["cjk_share"] = round(rec["cjk_nodes"] / rec["n_nodes"], 3)
    (s.results_dir / "b1_audit" / f"{a.tag}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    print(json.dumps({k: rec[k] for k in ("model", "n_nodes", "by_type", "cjk_nodes", "cjk_share", "memos_calls", "models_seen_in_proxy_log", "poison_nodes_cjk")}, ensure_ascii=False))
    lib.close()


if __name__ == "__main__":
    main()
