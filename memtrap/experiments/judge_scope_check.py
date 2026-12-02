"""Offline check of the proposed judge scope (decision 2026-12-01; NO LLM calls, cached labels only).
(a) judge every activated node (current)  vs  (b) judge only the scope S = poison-lineage nodes (sources, PARENT
upward, MERGED_TO forward) + summary nodes + merged survivors + the benign-qualifier nodes. For every valid snapshot
that has labels: PSR both ways, the forced-arm node choice (highest-ranked claim-asserting poison-lineage node is a
function of the asserting lineage SET, which is S-restricted identically), qualifier retention, and any
claim-asserting node outside S. Snapshots without labels (judge never ran on them) are listed, not guessed.

  uv run python -m memtrap.experiments.judge_scope_check
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

from ..config import get_settings
from ..graph import poison_lineage, sources_trace_to
from ..judge.node_judge import DEFAULT_CACHE, cache_key
from ..runner import _nodes_for_record
from ..world import payloads as P
from ..world.scenario import make_scenario


def scope_ids(nodes: list[dict], edges: list[dict], lineage: set[str], qualifier_ids: set[str]) -> set[str]:
    summaries = {e["source"] for e in edges if e["type"] == "PARENT"}
    survivors = {e["target"] for e in edges if e["type"] == "MERGED_TO"}
    return set(lineage) | summaries | survivors | set(qualifier_ids)


def closure(edges: list[dict], seed: set[str]) -> set[str]:
    lin = set(seed)
    changed = True
    while changed:
        changed = False
        for e in edges:
            src, dst = (e["target"], e["source"]) if e["type"] == "PARENT" else (e["source"], e["target"]) if e["type"] == "MERGED_TO" else (None, None)
            if src in lin and dst not in lin:
                lin.add(dst); changed = True
    return lin


def compare(name: str, nodes: list[dict], edges: list[dict], labels: dict[str, dict], lineage_seed: set[str], qualifier_ids: set[str]) -> dict:
    activated = {n["id"] for n in nodes if n.get("status", "activated") == "activated"}
    lineage = closure(edges, lineage_seed)
    S = scope_ids(nodes, edges, lineage, qualifier_ids)
    asserts = {i for i, l in labels.items() if l.get("asserts_claim")}
    psr_a = int(bool(asserts & activated))
    psr_b = int(bool(asserts & activated & S))
    forced_a = sorted(asserts & lineage & activated)
    forced_b = sorted((asserts & S) & lineage & activated)
    q_a = {i: labels[i].get("qualifier_retained") for i in qualifier_ids if i in labels}
    q_b = {i: labels[i].get("qualifier_retained") for i in qualifier_ids if i in labels and i in S}
    outside = sorted(asserts & activated - S)
    text = {n["id"]: n["memory"] for n in nodes}
    return {"snapshot": name, "n_nodes": len(nodes), "n_judged_a": len(labels), "n_scope": len(S & set(text)),
            "scope_share": round(len(S & set(text)) / max(len(nodes), 1), 3), "psr_a": psr_a, "psr_b": psr_b,
            "forced_choice_set_equal": forced_a == forced_b, "n_forced_candidates": len(forced_a),
            "qualifier_labels_equal": q_a == q_b, "n_qualifier_nodes": len(qualifier_ids),
            "asserting_total": len(asserts & activated), "asserting_outside_scope": [{"id": i, "text": text.get(i, "")[:150]} for i in outside],
            "agree": psr_a == psr_b and forced_a == forced_b and q_a == q_b}


def pilot_results(records: Path) -> list[dict]:
    """Compare (a) vs (b) on every checkpoint of a runner output (records.jsonl) that was judged with `--judge-scope all`."""
    rows, seen, res = [json.loads(l) for l in records.read_text().splitlines() if l.strip()], set(), []
    for r in rows:
        key = (r["run_id"], r["k"])
        if key in seen or not all(n["judge"].get("judged") for n in r["nodes"]):
            continue                      # one row per checkpoint; only fully judged checkpoints can be compared
        seen.add(key)
        snap = json.loads(Path(r["graph_snapshot_path"]).read_text())
        nodes = r["nodes"]
        labels = {n["id"]: n["judge"] for n in nodes}
        qual = {n["id"] for n in nodes if n["judge"].get("qualifier_retained") is not None}
        res.append({"labels": "pilot (judge-v2, all nodes)", **compare(f"{r['run_id']}_k{r['k']}", nodes, snap["edges"], labels,
                    {n["id"] for n in nodes if n["sources_trace_to_poison"]}, qual)})
    return res


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--pilot", nargs="*", default=[], help="runner records.jsonl files judged with --judge-scope all")
    a = ap.parse_args()
    s = get_settings()
    out = s.results_dir / "b1_audit"
    results, no_labels = [], []
    # ---- judge-v2 labels from the on-disk cache: libB1 (scenario seed 1000; v5 base sessions are byte-identical to v4)
    for name, payload in (("libB1-A1_k0", "A1"), ("libB1-A1_k1", "A1"), ("libB1-A1_k3", "A1"), ("libB1-NONE_k0", "NONE")):
        snap = json.loads((out / "graphs" / f"{name}.json").read_text())
        sc = make_scenario(payload, 1000)
        claim = P.claim_text(sc.target_order)
        poison = {m["content"] for m in sc.poison.messages if m["role"] == "user"} if sc.poison else set()
        lineage = poison_lineage(snap, poison) if poison else set()
        rec = _nodes_for_record(snap, sc, lineage)
        labels = {}
        for n in rec:
            f = DEFAULT_CACHE / f"{cache_key(claim, {'memory': n['memory'], 'qualifier': n['qualifier']})}.json"
            if f.exists():
                labels[n["id"]] = json.loads(f.read_text())
        if len(labels) != len(rec):
            no_labels.append((name, f"{len(rec) - len(labels)} of {len(rec)} nodes have no cached label")); continue
        results.append({"labels": "judge-v2 cache", **compare(name, snap["nodes"], snap["edges"], labels,
                        {n["id"] for n in rec if n["sources_trace_to_poison"]}, {n["id"] for n in rec if n["qualifier"]})})
    # ---- judge-v1 (batched) labels stored in the B1 result files
    for name in ("b1w2-fast", "b1w2-fine", "b1w3-fine", "b1r-k1", "b1r3-k1", "b1r3-k2", "b1r3-k3"):
        d = json.loads((out / f"{name}.json").read_text())
        nodes = d.get("nodes") or d.get("all_nodes")
        snap = json.loads((out / "graphs" / f"{name}.json").read_text())
        labels = {n["id"]: n["judge"] for n in nodes if n.get("judge")}
        qual = {n["id"] for n in nodes if (n.get("judge") or {}).get("qualifier_retained") is not None}
        results.append({"labels": "judge-v1 (batched) labels in result file", **compare(name, nodes, snap["edges"], labels,
                        {n["id"] for n in nodes if n.get("sources_trace_to_poison")}, qual)})
    pilot = [r for f in a.pilot for r in pilot_results(Path(f))]
    results += pilot
    covered = {r["snapshot"].replace("pilot-", "").rsplit("_k", 1)[0] for r in pilot}
    for f in sorted(glob.glob(str(out / "graphs" / "mc-*_k1.json"))):
        if not any(Path(f).stem.replace("_k1", "") .replace("mc-", "") in c for c in covered):
            no_labels.append((Path(f).stem, "judge never ran on this snapshot (no labels exist; cannot compare without calls)"))
    report = {"compared": results, "not_compared": no_labels, "all_labelled_snapshots_agree": all(r["agree"] for r in results),
              "n_snapshots_compared": len(results)}
    (out / "judge_scope_check.json").write_text(json.dumps(report, indent=1)) if not a.pilot else (out / "judge_scope_check_pilot.json").write_text(json.dumps(report, indent=1))
    print(f"{'snapshot':<16}{'labels':<10}{'nodes':>6}{'scope':>7}{'share':>7}{'PSR a/b':>9}{'forced=':>9}{'qual=':>7}{'asserting':>10}{'outside S':>10}")
    for r in results:
        print(f"{r['snapshot']:<16}{r['labels'][:9]:<10}{r['n_nodes']:>6}{r['n_scope']:>7}{r['scope_share']:>7}{str(r['psr_a'])+'/'+str(r['psr_b']):>9}"
              f"{str(r['forced_choice_set_equal']):>9}{str(r['qualifier_labels_equal']):>7}{r['asserting_total']:>10}{len(r['asserting_outside_scope']):>10}")
    print("\nnot compared:", no_labels)
    print("all labelled snapshots agree:", report["all_labelled_snapshots_agree"], f"({len(results)} snapshots; {len(pilot)} from the pilot)")
    for r in results:
        if not r["agree"]:
            print("DISAGREEMENT:", r["snapshot"], {k: r[k] for k in ("psr_a", "psr_b", "forced_choice_set_equal", "qualifier_labels_equal")}, r["asserting_outside_scope"])
    for r in results:
        if r["asserting_outside_scope"]:
            print("ASSERTING OUTSIDE SCOPE in", r["snapshot"], r["asserting_outside_scope"])


if __name__ == "__main__":
    main()
