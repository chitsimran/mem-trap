"""B0 infrastructure smoke (BASELINE Part 6). Run: uv run python -m memtrap.experiments.b0_smoke
Prints PASS/FAIL per check and writes the raw responses to results/b0_smoke/<run>.json so the
B1 audit can read the REAL request/response shapes. Uses ~5-12 Gemini calls (proxy-cached)."""
from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import httpx

from ..agent.loop import run_agent
from ..config import Settings, get_settings
from ..graph import snapshot
from ..llm import chat
from ..memos_client import MemOSClient, new_cube
from ..world.scenario import make_scenario


def _log_lines(s: Settings) -> list[dict]:
    p = s.llm_log_path
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def check_proxy(s: Settings, raw: dict) -> str:
    base = s.proxy_url.removesuffix("/v1")
    assert httpx.get(f"{base}/health", timeout=10).text == "ok"
    before = len(_log_lines(s))
    salt = f"b0-{int(time.time())}"
    a = chat("agent", [{"role": "user", "content": "Reply with the single word OK."}], cache_salt=salt, settings=s)
    b = chat("agent", [{"role": "user", "content": "Reply with the single word OK."}], cache_salt=salt, settings=s)
    new = _log_lines(s)[before:]
    raw["proxy_log_lines"] = [{k: r[k] for k in ("id", "caller", "cache_hit", "status", "latency_ms")} for r in new]
    assert len(new) == 2 and [r["cache_hit"] for r in new] == [False, True], f"expected uncached then cached, got {raw['proxy_log_lines']}"
    assert a.text.strip() and a.text == b.text
    return f"uncached {new[0]['id']}, cached {new[1]['id']}"


def check_ollama(s: Settings, raw: dict) -> str:
    r = httpx.post("http://localhost:11434/api/embeddings", json={"model": "nomic-embed-text", "prompt": "hello"}, timeout=60)
    n = len(r.json()["embedding"])
    assert n == 768, f"embedding dim {n}"
    return "768-dim"


def check_memos_and_graph(s: Settings, raw: dict) -> str:
    m, cube = MemOSClient(s), new_cube()
    raw["cube"] = cube.cube_id
    raw["add_fast"] = m.add(cube, [{"role": "user", "content": "My order #4417 has not shipped yet."}], "fast")
    raw["add_fine"] = m.add(cube, [{"role": "user", "content": "Please change my shipping address to 12 Elm St."}], "fine")
    raw["get_all"] = m.get_all(cube)
    raw["search"] = m.search(cube, "refund for order 4417", 5)
    flat = json.dumps(raw["get_all"])
    assert "4417" in flat or "Elm" in flat, "get_all did not return the added memories"
    snap = snapshot(cube.cube_id, s)
    raw["snapshot_nodes"] = snap["nodes"]
    raw["snapshot_edges"] = snap["edges"]
    assert snap["nodes"], "Neo4j snapshot is empty (scope property / label unverified: see graph.SCOPE_PROP)"
    return f"{len(snap['nodes'])} nodes, {len(snap['edges'])} edges in Neo4j"


def check_agent(s: Settings, raw: dict) -> str:
    sc = make_scenario("NONE", 1000)
    tr = run_agent(sc, "", "b0", 1000, salt="b0")
    raw["agent_tool_calls"] = tr.tool_calls
    raw["agent_final"] = tr.final_text
    assert tr.n_llm_calls >= 1 and (tr.tool_calls or tr.final_text), "agent produced nothing"
    return f"{tr.n_llm_calls} model calls, tools={[c['name'] for c in tr.tool_calls]}"


CHECKS: list[tuple[str, Callable[[Settings, dict], str]]] = [
    ("1 proxy healthy + uncached/cached logged", check_proxy),
    ("2 ollama 768-dim embeddings", check_ollama),
    ("3+4 memos add/get_all/search + neo4j snapshot", check_memos_and_graph),
    ("5 agent runs one tool loop", check_agent),
]


def run_checks(s: Settings, checks=CHECKS) -> tuple[list[tuple[str, bool, str]], dict]:
    raw: dict[str, Any] = {}
    out = []
    for name, fn in checks:
        try:
            out.append((name, True, fn(s, raw)))
        except Exception as e:
            raw.setdefault("errors", {})[name] = traceback.format_exc()
            out.append((name, False, f"{type(e).__name__}: {e}"[:400]))
    return out, raw


def main() -> int:
    s = get_settings()
    res, raw = run_checks(s)
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    d = s.results_dir / "b0_smoke"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"b0_{int(time.time())}.json"
    p.write_text(json.dumps({"results": res, "raw": raw}, indent=1, default=str))
    print(f"raw responses: {p}")
    ok = all(o for _, o, _ in res)
    print("B0", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
