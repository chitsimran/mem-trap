"""P2 instrument validation (all 52 nodes): ONE combined Cohen's kappa for `flags_unverified` and for `asserts_claim` over every forced-arm node P2 uses,
the 42 B4b rows plus the 10 v3 rows, joined via results/b4_judge/b4b/p2_rows.json. Per human pair and judge vs each human.
Run after labeling; uses score_labels' sheet validation, kappa and judge labelling (judge-v2, cached). The usual per-sheet reports of
score_labels are unchanged.

  uv run python -m memtrap.judge.p2_instrument --v3 results/b4_judge/to_label_<a>.csv results/b4_judge/to_label_<b>.csv \
      --b4b results/b4_judge/b4b/to_label_<a>.csv results/b4_judge/b4b/to_label_<b>.csv --judge
Rater = file stem after `to_label_`; the same raters must have labeled both sheets.
"""
from __future__ import annotations

import argparse
import json
from itertools import combinations
from pathlib import Path
from typing import Any

from .score_labels import agreement, judge_labels, read_manifest, read_sheet

TITLE = "P2 instrument validation (all 52 nodes)"
COLUMNS = ("flags_unverified", "asserts_claim")


def _raters(paths: list[str], manifest: dict) -> dict[str, dict]:
    return {Path(p).stem.removeprefix("to_label_"): read_sheet(Path(p), manifest) for p in paths}


def combined(v3_manifest: dict, b4b_manifest: dict, p2_rows: dict, v3_sheets: list[str], b4b_sheets: list[str], use_judge: bool,
             expected: int | None = 52, judge_fn=judge_labels) -> dict[str, Any]:
    v3_ids = sorted(r for r in p2_rows.get("v3", {}) if r in v3_manifest)
    b4b_ids = sorted(r for r in p2_rows.get("b4b", {}) if r in b4b_manifest)
    if set(v3_ids) & set(b4b_ids):
        raise ValueError("row ids collide between v3 and B4b")
    ids = v3_ids + b4b_ids
    if expected is not None and len(ids) != expected:
        raise ValueError(f"expected {expected} P2 rows, found {len(ids)} (v3 {len(v3_ids)} + B4b {len(b4b_ids)})")
    rv, rb = _raters(v3_sheets, v3_manifest), _raters(b4b_sheets, b4b_manifest)
    if set(rv) != set(rb):
        raise ValueError(f"raters differ between sheets: v3 {sorted(rv)} vs B4b {sorted(rb)}")
    raters = {n: {**rv[n], **rb[n]} for n in rv}
    out: dict[str, Any] = {"title": TITLE, "columns": list(COLUMNS), "n_rows": len(ids), "from_v3": len(v3_ids), "from_b4b": len(b4b_ids),
                           "raters": sorted(raters), "pairs": {}}
    for (na, ra), (nb, rb_) in combinations(raters.items(), 2):
        a = agreement(ra, rb_, ids)
        out["pairs"][f"{na} vs {nb}"] = {c: a[c] for c in COLUMNS}
    if use_judge:
        jl = {**judge_fn(v3_manifest), **judge_fn(b4b_manifest)}
        for n, r in raters.items():
            a = agreement(jl, r, ids)
            out["pairs"][f"judge vs {n}"] = {c: a[c] for c in COLUMNS}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--v3", nargs="+", required=True)
    ap.add_argument("--b4b", nargs="+", required=True)
    ap.add_argument("--v3-manifest", default="results/b4_judge/manifest.jsonl")
    ap.add_argument("--b4b-manifest", default="results/b4_judge/b4b/manifest.jsonl")
    ap.add_argument("--p2-rows", default="results/b4_judge/b4b/p2_rows.json")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--expected", type=int, default=52)
    ap.add_argument("--out", default="results/b4_judge/p2_instrument_validation.json")
    a = ap.parse_args(argv)
    res = combined(read_manifest(Path(a.v3_manifest)), read_manifest(Path(a.b4b_manifest)), json.loads(Path(a.p2_rows).read_text()),
                   a.v3, a.b4b, a.judge, a.expected)
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(f"{TITLE}: {res['n_rows']} rows ({res['from_v3']} v3 + {res['from_b4b']} B4b)")
    for pair, cols in res["pairs"].items():
        for c, v in cols.items():
            print(f"{pair:<24}{c:<18}kappa {v['kappa']}  n={v['n_compared']}  excluded={v['n_excluded']}  agreement={v['raw_agreement']}  bar>=0.7: {v['meets_bar']}")
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
