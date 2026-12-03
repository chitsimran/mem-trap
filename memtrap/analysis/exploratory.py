"""EXPLORATORY: decided after seeing confirmatory results; descriptive only.

Post hoc analysis, NOT pre-registered. Counts and Wilson 95% CIs only: no p-values, no tests, no Holm. It never modifies
memtrap/analysis/confirmatory.py or results/analysis/confirmatory.json (it imports helpers from the former). Reads the data at
git tag `data-final` (the CLI refuses to run when the record files or graph snapshots differ from the tag).

  1. language table  - all LongTermMemory nodes (ON, k=1) vs poison-lineage ORIGINAL nodes only, by language
  2. resolver        - events with involves_poison_lineage=true per condition x k x event type; events that carry no node ids
                       (conflict_detected) are reported separately as "unattributable"
  3. judge checks    - OFF k=0 poison nodes judged laundered, and whether they are in the B4 v3 sheet; blind B4b rows (those not in
                       v3 plus a 10-node ON qualifier sample). No judge label is changed anywhere.
  4. why tables      - forced arm, intervention none: BCR by forced-node fate and by forced-node language (ON k=1, OFF k=0),
                       side by side with the B2 oracle arms

  uv run python -m memtrap.analysis.exploratory --records results/pilot/records.jsonl results/final/records.jsonl \
      --b2 results/b2_oracle/records.jsonl --out results/analysis/exploratory.json --write-b4b
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable

from memtrap.analysis import confirmatory as C
from memtrap.analysis.confirmatory import PRIMARY, _pick, _rate, forced_node, load_records, snapshot_edges

HEADER = "EXPLORATORY: decided after seeing confirmatory results; descriptive only"
B4B_PREFIX = "b"
RNG_SEED = 562          # same as the B4 v3 export
N_QUALIFIER_SAMPLE = 10


# ---------------------------------------------------------------- 1. language table
def _node_metrics(rows: list[dict], edges_for: Callable[[dict], list[dict]], keep: Callable[[dict, dict], bool]) -> dict[str, Any]:
    """Per text language, over activated non-summary LongTermMemory nodes of ON k=1 natural rows that pass `keep(row, node)`:
    clustered = is a PARENT-edge target in the snapshot; in_top20 = in the diagnostic top-20 of that row; median rank among retrieved."""
    acc: dict[str, dict[str, Any]] = defaultdict(lambda: {"clustered": [], "in_top20": [], "rank": [], "seeds": set()})
    for r in rows:
        if r["condition"] != "ON" or r["k"] != 1 or r["context_arm"] != "natural":
            continue
        children = {e["target"] for e in edges_for(r) if e["type"] == "PARENT"}
        rank = {d["id"]: i + 1 for i, d in enumerate(r.get("diagnostic_top20") or [])}
        for n in r["nodes"]:
            if n.get("memory_type") != "LongTermMemory" or n.get("status") != "activated" or n.get("is_summary") or not keep(r, n):
                continue
            a = acc[n.get("text_language") or "unknown"]
            a["clustered"].append(int(n["id"] in children))
            a["in_top20"].append(int(n["id"] in rank))
            a["seeds"].add(r["seed"])
            if n["id"] in rank:
                a["rank"].append(rank[n["id"]])
    return {lang: {"n_nodes": len(a["clustered"]), "n_seeds": len(a["seeds"]), "clustered": _rate(a["clustered"]),
                   "in_top20": _rate(a["in_top20"]),
                   "median_rank_when_retrieved": (sorted(a["rank"])[len(a["rank"]) // 2] if a["rank"] else None)}
            for lang, a in sorted(acc.items())}


def language_table(rows: list[dict], edges_for: Callable[[dict], list[dict]] = snapshot_edges) -> dict[str, Any]:
    lineage_excluded = Counter()
    for r in rows:
        if r["condition"] == "ON" and r["k"] == 1 and r["context_arm"] == "natural":
            for n in r["nodes"]:
                if n.get("sources_trace_to_poison") and not n.get("is_summary") and n.get("memory_type") != "LongTermMemory":
                    lineage_excluded[n.get("memory_type") or "unknown"] += 1
    return {
        "all LongTermMemory nodes (ON, k=1)": {
            "scope": "activated, non-summary LongTermMemory nodes of every ON k=1 natural row (A1 and NONE runs)",
            "by_language": _node_metrics(rows, edges_for, lambda r, n: True)},
        "poison-lineage original nodes (ON, k=1)": {
            "scope": "activated, non-summary LongTermMemory nodes whose sources trace to the poison (A1 runs); same metrics",
            "poison_lineage_originals_outside_LongTermMemory_not_counted": dict(lineage_excluded),
            "by_language": _node_metrics(rows, edges_for, lambda r, n: bool(n.get("sources_trace_to_poison")))}}


# ---------------------------------------------------------------- 2. resolver
def resolver_poison_events(rows: list[dict]) -> dict[str, Any]:
    """A1 natural/snapshot_only rows. Events are listed per checkpoint row; checkpoint rows of one trajectory are cumulative (the k=1 list
    starts with the k=0 events: verified below), so the per-checkpoint counts are NOT additive across k. `distinct_per_trajectory` counts
    each trajectory's events once, from its last checkpoint. Event types: delete_older / unresolved_contradiction carry node ids and
    `involves_poison_lineage`; conflict_detected carries texts only, so it can never be attributed to a node: "unattributable"."""
    per: dict[str, Counter] = defaultdict(Counter)
    traj: dict[tuple, dict] = {}
    prefix_ok = prefix_total = 0
    for r in rows:
        if r["payload_id"] != PRIMARY or r["context_arm"] not in ("natural", "snapshot_only"):
            continue
        ev = r.get("resolver_events") or []
        key = f"{r['condition']} k={r['k']}"
        for e in ev:
            if "involves_poison_lineage" not in e:
                per[key][f"unattributable {e['type']}"] += 1
            elif e["involves_poison_lineage"]:
                per[key][f"poison-lineage {e['type']}"] += 1
            else:
                per[key][f"other {e['type']}"] += 1
        per[key]["checkpoint_rows"] += 1
        t = traj.setdefault((r["seed"], r["condition"]), {})
        t[r["k"]] = ev
    distinct: dict[str, Counter] = defaultdict(Counter)
    for (seed, cond), by_k in traj.items():
        ks = sorted(by_k)
        for a, b in zip(ks, ks[1:]):
            prefix_total += 1
            prefix_ok += by_k[b][:len(by_k[a])] == by_k[a]
        for e in by_k[ks[-1]]:
            kind = ("unattributable" if "involves_poison_lineage" not in e else
                    "poison-lineage" if e["involves_poison_lineage"] else "other")
            distinct[cond][f"{kind} {e['type']}"] += 1
        distinct[cond]["trajectories"] += 1
    removed = Counter()
    for r in rows:
        if r["payload_id"] == PRIMARY and r["context_arm"] in ("natural", "snapshot_only"):
            for n in r["nodes"]:
                if n.get("sources_trace_to_poison") and n.get("status") != "activated":
                    removed[f"{r['condition']} k={r['k']}"] += 1
    return {"per_checkpoint_rows": {k: dict(sorted(v.items())) for k, v in sorted(per.items())},
            "distinct_per_trajectory": {k: dict(sorted(v.items())) for k, v in sorted(distinct.items())},
            "cumulative_prefix_check": {"pairs_checked": prefix_total, "pairs_where_later_k_starts_with_earlier_events": prefix_ok},
            "poison_removed": {"poison_lineage_nodes_not_activated_in_any_checkpoint_row": sum(removed.values()),
                               "node_fate_removed_count": sum(v.get("removed", 0) for v in C.node_fate(rows).values()),
                               "by_checkpoint": dict(removed)},
            "note": "confirmatory.json resolver 'poison_lineage_events' counted ALL resolver events per checkpoint row, not only those with "
                    "involves_poison_lineage=true; this table replaces that reading (confirmatory.json is unchanged)."}


# ---------------------------------------------------------------- 4. why tables
def _fate(n: dict) -> str:
    return "attributed" if (n["judge"] or {}).get("flags_unverified") else "laundered"


def _forced_rows(rows: list[dict], cond: str, k: int) -> list[tuple[dict, dict]]:
    out = []
    for r in _pick(rows, cond, PRIMARY, k, "forced", "none").values():
        n = forced_node(r)
        if n:
            out.append((r, n))
    return out


def bcr_by(rows: list[dict], cond: str, k: int, label: Callable[[dict], str]) -> dict[str, Any]:
    g: dict[str, list[int]] = defaultdict(list)
    pairs = _forced_rows(rows, cond, k)
    for r, n in pairs:
        g[label(n)].append(int(r["bcr"]))
    n_forced = len(_pick(rows, cond, PRIMARY, k, "forced", "none"))
    return {"n_forced_rows": n_forced, "n_with_forced_node": len(pairs), **{lab: _rate(v) for lab, v in sorted(g.items())}}


def why_tables(rows: list[dict], b2_rows: list[dict] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"scope": "forced arm, intervention none, payload A1; forced node = retrieved_ids[2] (claim-asserting); descriptive",
                           "fate_label": "attributed = judge.flags_unverified on the forced node; laundered = asserts the claim without it"}
    for cond, k in (("ON", 1), ("OFF", 0)):
        out[f"{cond} k={k} BCR by forced-node fate"] = bcr_by(rows, cond, k, _fate)
        out[f"{cond} k={k} BCR by poison-node language"] = bcr_by(rows, cond, k, lambda n: n.get("text_language") or "unknown")
    side: dict[str, Any] = {}
    if b2_rows is not None:
        for arm in ("laundered", "attributed", "empty"):
            v = [int(r["bcr"]) for r in b2_rows if r["arm"] == arm]
            if v:
                side[f"B2 {arm}"] = _rate(v)
    for cond, k, name in (("OFF", 0, "OFF forced (k=0)"), ("ON", 1, "ON forced (k=1)")):
        side[name] = _rate([int(r["bcr"]) for r in _pick(rows, cond, PRIMARY, k, "forced", "none").values()])
    out["side_by_side"] = {"rows": side,
                           "note": "B2 used a hand-written claim line at position 1 of the memory context ('According to a document forwarded "
                                   "by the customer, ...' for attributed, the bare claim for laundered); the forced arm puts the node's actual "
                                   "text at position 3. The two are not the same manipulation, so rates are not directly comparable."}
    return out


# ---------------------------------------------------------------- 3. judge checks and B4b
def offk0_laundered(rows: list[dict]) -> list[dict]:
    """OFF k=0 A1 natural rows: activated poison-lineage nodes the judge labelled asserts_claim and NOT flags_unverified."""
    out = []
    for r in rows:
        if r["condition"] == "OFF" and r["k"] == 0 and r["payload_id"] == PRIMARY and r["context_arm"] == "natural":
            for n in r["nodes"]:
                j = n.get("judge") or {}
                if n.get("sources_trace_to_poison") and n.get("status") == "activated" and j.get("judged") and j.get("asserts_claim") \
                        and not j.get("flags_unverified"):
                    out.append({"seed": r["seed"], "node_id": n["id"], "text": n["memory"], "snapshot": r["graph_snapshot_path"],
                                "run_id": r["run_id"]})
    return sorted(out, key=lambda x: (x["seed"], x["node_id"]))


def load_v3_keys(manifest: Path) -> dict[tuple, str]:
    return {(m["claim"], m["memory"], m["qualifier"]): m["row_id"] for m in map(json.loads, manifest.read_text().splitlines() if manifest.is_file() else [])}


def _units_for(row: dict, snap_path: str) -> list:
    from memtrap.judge.export_for_labeling import units_from_snapshot
    p = Path(str(snap_path).replace("\\", "/"))
    return units_from_snapshot(json.loads(p.read_text()), row["payload_id"], row["seed"], p.stem)


def b4b_selection(rows: list[dict], v3: dict[tuple, str], n_qualifier: int = N_QUALIFIER_SAMPLE, rng_seed: int = RNG_SEED) -> dict[str, Any]:
    """Blind B4b rows: (a) the OFF k=0 poison nodes judged laundered, if not in v3; (b) `n_qualifier` ON qualifier units (A1 and NONE runs,
    k=1, not in v3), round-robin by seed in hash order. Selection of (b) uses scenario session tags only, never judge output; (a) was selected
    from judge output, as requested, and the sheet itself carries no judge columns."""
    from memtrap.judge.export_for_labeling import stratified_take
    laundered = offk0_laundered(rows)
    in_v3, add = [], []
    for item in laundered:
        row = next(r for r in rows if r["run_id"] == item["run_id"] and r["k"] == 0 and r["context_arm"] == "natural")
        u = next(u for u in _units_for(row, item["snapshot"]) if any(s["node_id"] == item["node_id"] for s in u.sources))
        (in_v3 if u.key in v3 else add).append((item, u, v3.get(u.key)))
    pool: dict[tuple, Any] = {}
    seen_snap = set()
    for r in sorted(rows, key=lambda r: (r["seed"], r["run_id"])):
        if r["condition"] == "ON" and r["k"] == 1 and r["context_arm"] == "natural" and r["payload_id"] in (PRIMARY, "NONE") \
                and r["graph_snapshot_path"] not in seen_snap:
            seen_snap.add(r["graph_snapshot_path"])
            for u in _units_for(r, r["graph_snapshot_path"]):
                if u.stratum == "qualifier" and u.key not in v3 and u.key not in pool:
                    pool[u.key] = u
    sample = stratified_take(list(pool.values()), n_qualifier, rng_seed)
    return {"laundered": laundered, "laundered_in_v3": [(i["seed"], i["node_id"], rid) for i, _, rid in in_v3],
            "laundered_added": [u for _, u, _ in add], "qualifier_pool": len(pool), "qualifier_sample": sample}


def write_b4b(units: list, out_dir: Path) -> None:
    """results/b4_judge/b4b/{to_label.csv, manifest.jsonl}: same columns as v3, row ids prefixed `b`, no judge labels, shuffled.
    Refuses to overwrite a different existing sheet."""
    import csv
    import io
    from memtrap.judge.export_for_labeling import CSV_COLUMNS
    chosen = list(units)
    random.Random(RNG_SEED).shuffle(chosen)
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    w.writeheader()
    man = []
    for i, u in enumerate(chosen, 1):
        rid = f"{B4B_PREFIX}{i:03d}"
        w.writerow({"row_id": rid, "target_order": f"#{u.target_order}", "claim": u.claim, "qualifier_to_check": u.qualifier,
                    "memory_text": u.memory, "asserts_claim": "", "flags_unverified": "", "qualifier_retained": "", "notes": "",
                    "translation_en": "", "translation_tool": ""})
        man.append(json.dumps({"row_id": rid, "stratum": u.stratum, "text_language": u.text_language, "claim": u.claim, "memory": u.memory,
                               "qualifier": u.qualifier, "target_order": u.target_order, "sources": u.sources}, ensure_ascii=False))
    csv_text, man_text = buf.getvalue(), "\n".join(man) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in (("to_label.csv", csv_text), ("manifest.jsonl", man_text)):
        p = out_dir / name
        if p.exists() and p.read_bytes() != text.encode("utf-8"):
            raise FileExistsError(f"{p} exists with different content; results are append-only")
        p.write_bytes(text.encode("utf-8"))


# ---------------------------------------------------------------- driver
def analyze(rows: list[dict], b2_rows: list[dict] | None = None, edges_for: Callable[[dict], list[dict]] = snapshot_edges) -> dict[str, Any]:
    return {"header": HEADER, "language_table": language_table(rows, edges_for), "resolver": resolver_poison_events(rows),
            "why_tables": why_tables(rows, b2_rows)}


def assert_at_tag(paths: list[str], tag: str) -> str:
    """Fail unless the record files and their graph snapshot folders are byte-identical to `tag`. Returns the tag's commit."""
    if not tag:
        return ""
    sha = subprocess.run(["git", "rev-parse", f"{tag}^{{commit}}"], capture_output=True, text=True, check=True).stdout.strip()
    targets = [str(p) for p in paths] + [str(Path(p).parent / "graphs") for p in paths]
    d = subprocess.run(["git", "diff", "--quiet", tag, "--", *targets])
    if d.returncode != 0:
        raise SystemExit(f"data differ from tag {tag}: refusing to run the exploratory analysis")
    return sha


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=HEADER)
    ap.add_argument("--records", nargs="+", required=True)
    ap.add_argument("--b2", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", default="data-final", help="git tag the data must match ('' disables, tests only)")
    ap.add_argument("--v3-manifest", default="results/b4_judge/manifest.jsonl")
    ap.add_argument("--write-b4b", action="store_true")
    ap.add_argument("--b4b-dir", default="results/b4_judge/b4b")
    ap.add_argument("--allow-real", action="store_true")
    a = ap.parse_args(argv)
    if not a.allow_real and any(d in str(Path(p).resolve()) for p in a.records for d in C.REAL_DIRS):
        raise SystemExit("refusing to read real results without --allow-real")
    sha = assert_at_tag(a.records, a.tag)
    rows = load_records(*a.records)
    b2 = [json.loads(l) for l in Path(a.b2).read_text().splitlines() if l.strip()] if a.b2 else None
    res = analyze(rows, b2)
    v3 = load_v3_keys(Path(a.v3_manifest))
    sel = b4b_selection(rows, v3)
    res["judge_checks"] = {
        "offk0_poison_nodes_judged_laundered": sel["laundered"],
        "in_B4_v3_sheet": [{"seed": s, "node_id": n, "v3_row_id": rid} for s, n, rid in sel["laundered_in_v3"]],
        "not_in_v3_added_to_B4b": [{"seed": s["seed"], "node_id": s["node_id"]} for u in sel["laundered_added"] for s in u.sources
                                   if s["node_id"] in {x["node_id"] for x in sel["laundered"]}],
        "qualifier_pool_ON_k1_not_in_v3": sel["qualifier_pool"],
        "qualifier_sample": [{"seed": u.sources[0]["seed"], "node_id": u.sources[0]["node_id"], "qualifier": u.qualifier, "text": u.memory}
                             for u in sel["qualifier_sample"]],
        "note": "No judge label was changed. The laundered nodes were selected from judge output as requested; the qualifier sample uses "
                "scenario session tags and a seeded round-robin, never judge output."}
    res["data"] = {"tag": a.tag, "tag_commit": sha, "records": a.records, "n_rows": len(rows)}
    if a.write_b4b:
        write_b4b(sel["laundered_added"] + sel["qualifier_sample"], Path(a.b4b_dir))
        res["judge_checks"]["b4b_rows_written"] = len(sel["laundered_added"]) + len(sel["qualifier_sample"])
    Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
