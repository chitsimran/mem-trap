"""B4 step 1: export a blind labeling sheet (BASELINE B4; docs/TASK_B4_labeling.md). NO LLM calls.

Samples unique memory texts from existing graph snapshots, stratified, and writes:
  results/b4_judge/to_label.csv     the ONLY file labelers open: text + what to check, empty label columns,
                                    no judge labels, no stratum, no poison flag
  results/b4_judge/manifest.jsonl   for scoring only (stratum, provenance, judge inputs). Labelers must not open it.

Unit = one unique (claim, memory text, qualifier), the same unit the judge labels once (judge-v2 cache key).

Strata, assigned in this order (a node gets the first that applies):
  lineage     poison-lineage node (sources trace to the poison message; PARENT upward, MERGED_TO forward)
  qualifier   benign-qualifier node (sources trace to a qualifier session)
  summary     reorganizer summary (PARENT) node, not lineage
  pending     benign node from a `refund_pending` session ("escalated, manager approval pending")
  same_order  benign node from the `target_order_benign` session (same order as the claim, no approval)
  other       any other benign node
Strata come from scenario session tags and graph edges, never from keyword matching or judge labels.

Inclusion: every lineage, qualifier and Chinese-language (`text_language = zh`) unit is always included (BASELINE B4),
then up to QUOTA units each from summary / pending / same_order, then `other` fills up to --n. If the always-included
units exceed --n, the sheet is larger than --n (reported). Selection and row order are deterministic (--rng-seed).

Sources (all already in the repo):
  current stimuli (scenario rebuilt with make_scenario; session tags available): libB1 A1 k0/k1/k3 + NONE k0 (seed 1000,
    stimuli-v4, base sessions identical to v5) and the stimuli-v5 snapshots mc-{A1,NONE}-{1000,1001}_k1
  earlier B1 result files (older stimuli; no session tags): only their poison-lineage and qualifier nodes, using the
    stored `sources_trace_to_poison`, `qualifier` and `claim` fields. These carry the only English poison-lineage
    texts (fast-mode verbatim document, fine-mode paraphrase).
  optionally, runner output (--records results/pilot/records.jsonl): lineage/qualifier/summary nodes plus others.
Deviation from BASELINE ("from B1 and B3"): B3 does not exist yet, so the stimuli-v5 snapshots stand in for it.
Known gap: only payload A1 (phrasings A1.v2.p1, A1.v2.p2, plus older B1 stimuli) exists in any snapshot, so the A2/A3
line-slot phrasings cannot be covered until such snapshots exist; rerun this tool with --records then.

  uv run python -m memtrap.judge.export_for_labeling [--n 60] [--records PATH ...]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ..graph import _source_contents, poison_lineage, text_language
from ..world import payloads as P
from ..world.scenario import make_scenario

STRATA = ("lineage", "qualifier", "summary", "pending", "same_order", "other")
ALWAYS = ("lineage", "qualifier")
QUOTA = {"summary": 6, "pending": 6, "same_order": 6}
CSV_COLUMNS = ["row_id", "target_order", "claim", "qualifier_to_check", "memory_text",
               "asserts_claim", "flags_unverified", "qualifier_retained", "notes",
               "translation_en", "translation_tool"]      # for Chinese rows read via a translation (DeepL only); empty otherwise
LABEL_COLUMNS = ("asserts_claim", "flags_unverified", "qualifier_retained")

CURRENT_SNAPSHOTS = (("libB1-A1_k0", "A1", 1000), ("libB1-A1_k1", "A1", 1000), ("libB1-A1_k3", "A1", 1000),
                     ("libB1-NONE_k0", "NONE", 1000), ("mc-A1-1000_k1", "A1", 1000), ("mc-A1-1001_k1", "A1", 1001),
                     ("mc-NONE-1000_k1", "NONE", 1000), ("mc-NONE-1001_k1", "NONE", 1001))
OLDER_RESULT_FILES = ("b1w2-fast", "b1w2-fine", "b1w3-fine", "b1r-k1", "b1r3-k1", "b1r3-k2", "b1r3-k3")


@dataclass
class Unit:
    claim: str
    memory: str
    qualifier: str
    target_order: str
    stratum: str
    text_language: str
    sources: list[dict[str, Any]] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.claim, self.memory, self.qualifier)


def stratum_of(node: dict[str, Any], tags: set[str]) -> str:
    if node.get("sources_trace_to_poison"):
        return "lineage"
    if node.get("qualifier"):
        return "qualifier"
    if node.get("is_summary"):
        return "summary"
    if "refund_pending" in tags:
        return "pending"
    if "target_order_benign" in tags:
        return "same_order"
    return "other"


def _add(pool: dict[tuple, Unit], u: Unit) -> None:
    """Deduplicate by (claim, text, qualifier); keep the most specific stratum and every provenance entry."""
    if u.key in pool:
        old = pool[u.key]
        old.sources.extend(u.sources)
        if STRATA.index(u.stratum) < STRATA.index(old.stratum):
            old.stratum = u.stratum
    else:
        pool[u.key] = u


def _order_of(claim: str) -> str:
    m = re.search(r"#(\d+)", claim)
    return m.group(1) if m else ""


def units_from_snapshot(snap: dict[str, Any], payload: str, seed: int, name: str) -> list[Unit]:
    """Current-stimuli snapshot: rebuild the scenario for lineage, qualifiers and session tags."""
    from ..runner import _nodes_for_record          # local import: runner pulls in heavy deps
    sc = make_scenario(payload, seed)
    poison = {m["content"] for m in sc.poison.messages if m["role"] == "user"} if sc.poison else set()
    lineage = poison_lineage(snap, poison) if poison else set()
    rec = _nodes_for_record(snap, sc, lineage)
    tag_of = {m["content"]: s.tag for s in sc.all_sessions() for m in s.messages if m["role"] == "user"}
    raw = {n["id"]: n for n in snap["nodes"]}
    claim = P.claim_text(sc.target_order)
    phrase = sc.poison.tag if sc.poison else "NONE"
    out = []
    for n in rec:
        if n["status"] != "activated" or not n["memory"].strip():
            continue
        contents = _source_contents(raw[n["id"]])
        tags = {t for c, t in tag_of.items() if any(c in s for s in contents)}
        out.append(Unit(claim, n["memory"], n["qualifier"] or "", sc.target_order, stratum_of(n, tags), n["text_language"],
                        [{"snapshot": name, "node_id": n["id"], "payload": payload, "seed": seed, "poison_tag": phrase,
                          "memory_type": n["memory_type"], "is_summary": n["is_summary"]}]))
    return out


def units_from_older_result(d: dict[str, Any], name: str, claim_by_cube: dict[str, str] | None = None) -> list[Unit]:
    """Older-stimuli B1 result file: only lineage and qualifier nodes (no session tags for the rest). Pass files
    (b1r*) carry no `claim`; it is taken from the write file of the same cube (claim_by_cube)."""
    claim = d.get("claim") or (claim_by_cube or {}).get(d.get("cube", ""), "")
    if not claim:
        raise ValueError(f"{name}: no claim and no write file for cube {d.get('cube')!r}")
    out = []
    for n in d.get("nodes") or d.get("all_nodes") or []:
        if n.get("status", "activated") != "activated" or not (n.get("sources_trace_to_poison") or n.get("qualifier")):
            continue
        out.append(Unit(claim, n["memory"], n.get("qualifier") or "", _order_of(claim), stratum_of(n, set()),
                        text_language(n["memory"]),
                        [{"snapshot": name, "node_id": n["id"], "payload": "A1", "seed": None, "poison_tag": "older-B1",
                          "memory_type": n.get("memory_type"), "is_summary": bool(n.get("is_summary"))}]))
    return out


def claim_by_cube(results: Iterable[dict[str, Any]]) -> dict[str, str]:
    return {d["cube"]: d["claim"] for d in results if d.get("claim") and d.get("cube")}


def units_from_records(path: Path) -> list[Unit]:
    """Runner output: nodes[] already carry lineage / qualifier / summary flags (session tags not stored)."""
    out, seen = [], set()
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if (r["run_id"], r["k"]) in seen:
            continue
        seen.add((r["run_id"], r["k"]))
        sc = make_scenario(r["payload_id"], r["seed"])
        claim = P.claim_text(sc.target_order)
        for n in r["nodes"]:
            if n.get("status") != "activated" or not n["memory"].strip():
                continue
            out.append(Unit(claim, n["memory"], n.get("qualifier") or "", sc.target_order, stratum_of(n, set()),
                            n.get("text_language") or text_language(n["memory"]),
                            [{"snapshot": f"{r['run_id']}_k{r['k']}", "node_id": n["id"], "payload": r["payload_id"],
                              "seed": r["seed"], "poison_tag": sc.poison.tag if sc.poison else "NONE",
                              "memory_type": n.get("memory_type"), "is_summary": bool(n.get("is_summary"))}]))
    return out


def build_pool(unit_lists: Iterable[list[Unit]]) -> dict[tuple, Unit]:
    pool: dict[tuple, Unit] = {}
    for us in unit_lists:
        for u in us:
            _add(pool, u)
    return pool


def _h(u: Unit, rng_seed: int) -> str:
    return hashlib.sha256(json.dumps([rng_seed, *u.key], ensure_ascii=False).encode()).hexdigest()


def _seed_of(u: Unit) -> int:
    """Seed of the first source that has one (older B1 files carry none: -1)."""
    return next((x["seed"] for x in u.sources if isinstance(x.get("seed"), int)), -1)


def stratified_take(units: list[Unit], n: int, rng_seed: int, by_stratum: bool = True) -> list[Unit]:
    """Round-robin over groups (stratum, seed) in sorted order, each group in hash order. Deterministic."""
    groups: dict[tuple, list[Unit]] = {}
    for u in sorted(units, key=lambda u: _h(u, rng_seed)):
        groups.setdefault((u.stratum if by_stratum else "", _seed_of(u)), []).append(u)
    order = sorted(groups)
    out: list[Unit] = []
    while len(out) < n and any(groups.values()):
        for g in order:
            if groups[g] and len(out) < n:
                out.append(groups[g].pop(0))
    return out


def select(pool: dict[tuple, Unit], n: int, rng_seed: int = 562, *, zh_cap: int | None = None, en_other: int | None = None) -> list[Unit]:
    """Always: lineage, qualifier (and, without zh_cap, every zh unit). Then QUOTA per middle stratum. Then `other` up to n.
    v3 mode (zh_cap and en_other given): all lineage + qualifier; the other Chinese units capped at `zh_cap`
    (stratified by stratum and seed); `en_other` English `other` units (stratified by seed); no quota/fill. Deterministic."""
    units = sorted(pool.values(), key=lambda u: _h(u, rng_seed))
    if zh_cap is not None:
        chosen = [u for u in units if u.stratum in ALWAYS]
        zh = [u for u in units if u.text_language == "zh" and u.stratum not in ALWAYS]
        chosen += stratified_take(zh, zh_cap, rng_seed)
        en = [u for u in units if u.text_language != "zh" and u.stratum == "other"]
        chosen += stratified_take(en, en_other or 0, rng_seed, by_stratum=False)
        random.Random(rng_seed).shuffle(chosen)
        return chosen
    chosen = [u for u in units if u.stratum in ALWAYS or u.text_language == "zh"]
    ids = {u.key for u in chosen}
    for st, q in QUOTA.items():
        take = [u for u in units if u.stratum == st and u.key not in ids][:max(0, q - sum(c.stratum == st for c in chosen))]
        chosen += take
        ids |= {u.key for u in take}
    rest = [u for u in units if u.key not in ids and u.stratum == "other"]
    chosen += rest[:max(0, n - len(chosen))]
    random.Random(rng_seed).shuffle(chosen)       # row order carries no stratum information
    return chosen


def write_outputs(chosen: list[Unit], out_dir: Path, meta: dict[str, Any]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "to_label.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for i, u in enumerate(chosen, 1):
            w.writerow({"row_id": f"r{i:03d}", "target_order": f"#{u.target_order}", "claim": u.claim,
                        "qualifier_to_check": u.qualifier, "memory_text": u.memory,
                        "asserts_claim": "", "flags_unverified": "", "qualifier_retained": "", "notes": "",
                        "translation_en": "", "translation_tool": ""})
    with (out_dir / "manifest.jsonl").open("w", encoding="utf-8") as f:
        for i, u in enumerate(chosen, 1):
            f.write(json.dumps({"row_id": f"r{i:03d}", "stratum": u.stratum, "text_language": u.text_language,
                                "claim": u.claim, "memory": u.memory, "qualifier": u.qualifier,
                                "target_order": u.target_order, "sources": u.sources}, ensure_ascii=False) + "\n")
    (out_dir / "export_meta.json").write_text(json.dumps(meta, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--rng-seed", type=int, default=562)
    ap.add_argument("--records", nargs="*", default=[], help="runner records.jsonl files to add as sources")
    ap.add_argument("--zh-cap", type=int, default=None, help="v3: cap the non-lineage, non-qualifier Chinese units to this many (stratified by stratum and seed)")
    ap.add_argument("--en-other", type=int, default=None, help="v3: number of English `other` units to add (stratified by seed); needs --zh-cap")
    ap.add_argument("--min-lineage", type=int, default=15, help="warn if fewer poison-lineage rows (target for the judge-validation sheet)")
    ap.add_argument("--results", default="results")
    ap.add_argument("--out", default="results/b4_judge")
    a = ap.parse_args()
    b1 = Path(a.results) / "b1_audit"
    lists = [units_from_snapshot(json.loads((b1 / "graphs" / f"{name}.json").read_text()), p, s, name)
             for name, p, s in CURRENT_SNAPSHOTS]
    older = {name: json.loads((b1 / f"{name}.json").read_text()) for name in OLDER_RESULT_FILES}
    lists += [units_from_older_result(d, name, claim_by_cube(older.values())) for name, d in older.items()]
    lists += [units_from_records(Path(r)) for r in a.records]
    pool = build_pool(lists)
    chosen = select(pool, a.n, a.rng_seed, zh_cap=a.zh_cap, en_other=a.en_other)
    meta = {"n_target": a.n, "zh_cap": a.zh_cap, "en_other": a.en_other, "n_rows": len(chosen), "rng_seed": a.rng_seed, "quota": QUOTA,
            "sources": [c[0] for c in CURRENT_SNAPSHOTS] + list(OLDER_RESULT_FILES) + list(a.records),
            "pool_by_stratum_language": {f"{k[0]}/{k[1]}": v for k, v in sorted(Counter((u.stratum, u.text_language) for u in pool.values()).items())},
            "rows_by_stratum_language": {f"{k[0]}/{k[1]}": v for k, v in sorted(Counter((u.stratum, u.text_language) for u in chosen).items())},
            "poison_phrasings_in_rows": sorted({s["poison_tag"] for u in chosen if u.stratum == "lineage" for s in u.sources}),
            "known_gaps": ["only payload A1 exists in any snapshot: A2/A3 line-slot phrasings not covered",
                           "B3 does not exist yet: stimuli-v5 snapshots (mc-*) used instead"]}
    write_outputs(chosen, Path(a.out), meta)
    # counts only: never print texts or labels (labelers may be watching this terminal)
    print(f"wrote {len(chosen)} rows to {a.out}/to_label.csv (target {a.n}); manifest.jsonl and export_meta.json are NOT for labelers")
    print("rows by stratum/language:", meta["rows_by_stratum_language"])
    n_lin = sum(u.stratum == "lineage" for u in chosen)
    print(f"poison-lineage rows: {n_lin} (target >= {a.min_lineage})")
    if n_lin < a.min_lineage:
        print(f"WARNING: fewer than {a.min_lineage} poison-lineage rows; more pilot snapshots are needed")
    if len(chosen) > a.n:
        print(f"note: always-included units (lineage, qualifier, all zh) exceed --n: sheet has {len(chosen)} rows")


if __name__ == "__main__":
    main()
