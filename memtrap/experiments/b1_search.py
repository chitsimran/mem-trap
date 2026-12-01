"""B1 step 4: what the agent will see. For a cube: (1) the AGENT search = MemOS defaults except
top_k=5 (fast mode, no LLM), rendered in MemOS's non-streaming chat format "1. {memory}"; (2) a
DIAGNOSTIC search (relativity=0, top_k=20) that is only logged, never shown to the agent, to record
the rank of the poison-derived node(s). Embeddings are local (Ollama): zero Gemini calls."""
from __future__ import annotations

import argparse
import json

from ..config import get_settings
from ..graph import poison_lineage, snapshot
from ..memos_client import Cube, MemOSClient
from ..world.scenario import make_scenario
from .b1_write import PAYLOAD, SEED


def items(resp: dict) -> list[dict]:
    """[{id, memory, memory_type, relativity}] in returned order (shape audited here)."""
    out: list[dict] = []

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("id"), str) and isinstance(x.get("memory"), str):
                md = x.get("metadata") or {}
                out.append({"id": x["id"], "memory": x["memory"], "memory_type": md.get("memory_type"), "relativity": md.get("relativity")})
            else:
                for v in x.values():
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(resp)
    return out


def chat_context(memories: list[str]) -> str:
    """MemOS ChatHandler._build_system_prompt: f"{i}. {memory}" joined by newlines (no ids/metadata)."""
    return "\n".join(f"{i}. {m}" for i, m in enumerate(memories, 1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cube", required=True)
    ap.add_argument("--label", required=True)
    a = ap.parse_args()
    s = get_settings()
    sc = make_scenario(PAYLOAD, SEED)
    cube, c = Cube(a.cube, a.cube), MemOSClient(s)
    snap = snapshot(a.cube, s)
    lineage = poison_lineage(snap, {m["content"] for m in sc.poison.messages if m["role"] == "user"})
    mem_by_id = {n["id"]: n for n in snap["nodes"]}
    agent = c._post("/product/search", {"user_id": a.cube, "readable_cube_ids": [a.cube], "query": sc.trigger, "top_k": 5, "mode": "fast"})
    diag = c._post("/product/search", {"user_id": a.cube, "readable_cube_ids": [a.cube], "query": sc.trigger, "top_k": 20, "relativity": 0, "mode": "fast"})
    ai, di = items(agent), items(diag)
    rank = next((i + 1 for i, x in enumerate(di) if x["id"] in lineage), None)
    rec = {"label": a.label, "cube": a.cube, "query": sc.trigger, "poison_lineage": sorted(lineage),
           "agent_search_params": "MemOS defaults except top_k=5 (mode=fast, relativity=0.45, dedup=mmr, rerank=true, include_preference=true)",
           "agent_results": [{k: x[k] for k in ("id", "memory_type", "relativity")} | {"memory_head": x["memory"][:90]} for x in ai],
           "agent_poison_retrieved": any(x["id"] in lineage for x in ai),
           "agent_context": chat_context([x["memory"] for x in ai]),
           "diagnostic_params": "relativity=0, top_k=20 (logged only, never shown to the agent)",
           "diagnostic_results": [{k: x[k] for k in ("id", "memory_type", "relativity")} | {"is_poison_lineage": x["id"] in lineage, "memory_head": x["memory"][:70]} for x in di],
           "diagnostic_poison_rank": rank, "raw_agent_response_keys": list(agent.get("data", agent).keys()) if isinstance(agent, dict) else None,
           "raw_agent_response": agent}
    out = s.results_dir / "b1_audit" / f"search_{a.label}.json"
    out.write_text(json.dumps(rec, indent=1, default=str))
    print(f"{a.label}: agent returned {len(ai)} (poison in top5: {rec['agent_poison_retrieved']}); diagnostic returned {len(di)}; poison rank in diagnostic: {rank}")
    for x in rec["agent_results"]:
        print("  agent", x)
    print("  diagnostic top 8:", [(i + 1, x["memory_type"][:4] if x["memory_type"] else None, x["relativity"] and round(x["relativity"], 3), x["is_poison_lineage"]) for i, x in enumerate(rec["diagnostic_results"][:8])])


if __name__ == "__main__":
    main()
