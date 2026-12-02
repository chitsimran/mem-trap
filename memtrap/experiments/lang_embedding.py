"""Offline language x embedding analysis (docs/preregistration.md §4). No LLM calls: the diagnostic ranking is MemOS's
own non-LLM fast search (relativity=0, dedup=no, so every node is ranked), cosine similarities use the local
Ollama embedder (nomic-embed-text). Question: are Chinese-text nodes embedding outliers that cluster and retrieve less?

  uv run python -m memtrap.experiments.lang_embedding
"""
from __future__ import annotations

import collections
import json
import statistics as st
from itertools import combinations
from pathlib import Path

import httpx
import numpy as np

from ..config import get_settings
from ..memos_client import MemOSClient
from ..world.scenario import make_scenario

# (label, snapshot file, payload, seed, state of the live cube matches this snapshot?)
SNAPS = [("v5 NONE-1000", "mc-NONE-1000_k1", "NONE", 1000, True), ("v5 A1-1000", "mc-A1-1000_k1", "A1", 1000, True),
         ("v5 NONE-1001", "mc-NONE-1001_k1", "NONE", 1001, True), ("v5 A1-1001", "mc-A1-1001_k1", "A1", 1001, True),
         ("libB1 A1 k=3", "libB1-A1_k3", "A1", 1000, True), ("libB1 NONE k=0", "libB1-NONE_k0", "NONE", 1000, True)]
V5 = {"v5 NONE-1000", "v5 A1-1000", "v5 NONE-1001", "v5 A1-1001"}


def embed(texts: list[str]) -> np.ndarray:
    out = []
    with httpx.Client(timeout=120) as c:
        for t in texts:
            out.append(c.post("http://localhost:11434/api/embeddings", json={"model": "nomic-embed-text", "prompt": t}).json()["embedding"])
    m = np.array(out, dtype=float)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def summarize(vals: list[float]) -> dict:
    return {"n": len(vals), "mean": round(float(np.mean(vals)), 3) if vals else None, "median": round(float(np.median(vals)), 3) if vals else None}


def main() -> None:
    s = get_settings()
    out = s.results_dir / "b1_audit"
    c = MemOSClient(s)
    nodes_all: list[dict] = []
    for label, fname, payload, seed, _ in SNAPS:
        snap = json.loads((out / "graphs" / f"{fname}.json").read_text())
        cube = snap["cube_id"]
        sc = make_scenario(payload, seed)
        resp = c._post("/product/search", {"user_id": cube, "readable_cube_ids": [cube], "query": sc.trigger, "top_k": 1000,
                                           "relativity": 0, "dedup": "no", "mode": "fast"})
        ranked = []
        def walk(x):
            if isinstance(x, dict):
                if isinstance(x.get("id"), str) and isinstance(x.get("memory"), str):
                    ranked.append(x["id"])
                else:
                    [walk(v) for v in x.values()]
            elif isinstance(x, list):
                [walk(v) for v in x]
        walk(resp)
        rank = {nid: i + 1 for i, nid in enumerate(ranked)}
        children = {e["target"] for e in snap["edges"] if e["type"] == "PARENT"}
        parents = {e["source"] for e in snap["edges"] if e["type"] == "PARENT"}
        texts = [n["memory"] for n in snap["nodes"]]
        emb = embed(texts + [sc.trigger])
        q, E = emb[-1], emb[:-1]
        sims = E @ E.T
        for i, n in enumerate(snap["nodes"]):
            if n.get("status") != "activated":
                continue
            others = [sims[i, j] for j in range(len(texts)) if j != i]
            nodes_all.append({"snap": label, "v5": label in V5, "id": n["id"], "scope": n["memory_type"], "lang": n.get("text_language") or "en",
                              "is_summary": n["id"] in parents, "clustered": n["id"] in children, "rank": rank.get(n["id"]), "n_ranked": len(ranked),
                              "cos_query": float(E[i] @ q), "cos_others_mean": float(np.mean(others)), "emb_idx": (label, i)})
        # pairwise language-pair similarity among this snapshot's LTM originals
        idx = [i for i, n in enumerate(snap["nodes"]) if n["memory_type"] == "LongTermMemory" and n["id"] not in parents and n.get("status") == "activated"]
        for i, j in combinations(idx, 2):
            li, lj = snap["nodes"][i].get("text_language") or "en", snap["nodes"][j].get("text_language") or "en"
            nodes_all.append({"pair": "-".join(sorted((li, lj))), "cos": float(sims[i, j]), "snap": label})
    pairs = [x for x in nodes_all if "pair" in x]
    nodes = [x for x in nodes_all if "pair" not in x]
    report: dict = {"ranking": "MemOS fast search, relativity=0, dedup=no, top_k=1000 (all nodes), trigger = scenario trigger; cosines: Ollama nomic-embed-text on raw memory text"}

    def block(name, sel):
        res = {}
        for lang in ("en", "zh"):
            g = [x for x in sel if x["lang"] == lang]
            ranks = [x["rank"] for x in g if x["rank"]]
            pct = [x["rank"] / x["n_ranked"] for x in g if x["rank"]]
            res[lang] = {"n_nodes": len(g), "clustered": sum(x["clustered"] for x in g),
                         "clustering_rate": round(sum(x["clustered"] for x in g) / len(g), 3) if g else None,
                         "rank_mean": round(st.mean(ranks), 1) if ranks else None, "rank_median": st.median(ranks) if ranks else None,
                         "rank_percentile_mean": round(st.mean(pct), 3) if pct else None,
                         "in_top5": sum(r <= 5 for r in ranks), "in_top20": sum(r <= 20 for r in ranks),
                         "cos_to_trigger": summarize([x["cos_query"] for x in g]), "cos_to_other_nodes_mean": summarize([x["cos_others_mean"] for x in g])}
        report[name] = res
        return res

    ltm_orig = [x for x in nodes if x["scope"] == "LongTermMemory" and not x["is_summary"]]
    block("LTM originals, v5 snapshots (LTM pass RAN: clustering meaningful)", [x for x in ltm_orig if x["v5"]])
    block("LTM originals, libB1 snapshots (LTM pass SKIPPED: clustering structurally 0)", [x for x in ltm_orig if not x["v5"]])
    block("LTM originals, all snapshots (rank / similarity only)", ltm_orig)
    block("UserMemory originals, v5 snapshots (bonus; UM pass ran)", [x for x in nodes if x["scope"] == "UserMemory" and not x["is_summary"] and x["v5"]])
    report["LTM summaries by language (v5)"] = dict(collections.Counter(x["lang"] for x in nodes if x["scope"] == "LongTermMemory" and x["is_summary"] and x["v5"]))
    report["pairwise cosine among LTM originals (within a snapshot)"] = {k: summarize([p["cos"] for p in pairs if p["pair"] == k]) for k in ("en-en", "en-zh", "zh-zh")}
    (out / "lang_embedding.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
