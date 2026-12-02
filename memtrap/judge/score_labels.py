"""B4 step 3: Cohen's kappa, human-human and judge-human (BASELINE B4; docs/TASK_B4_labeling.md).

  uv run python -m memtrap.judge.score_labels results/b4_judge/to_label_<a>.csv results/b4_judge/to_label_<b>.csv [--judge] [--nli]

Inputs: the labelers' copies of to_label.csv plus results/b4_judge/manifest.jsonl (written by export_for_labeling).
Each sheet is validated against the manifest (same row ids, unchanged texts, label values in 1 / 0 / NA / CANNOT_READ).
--judge   labels every row with the frozen judge (judge-v2, single-node, cached in .cache/judge). Uncached rows cost one
          proxy call each (caller tag `judge`); without --judge only human-human agreement is reported.
--nli     NLI-judge disagreement rate on asserts_claim (needs `uv sync --extra nli`).
Kappa per column is computed on rows where BOTH raters gave 0/1 (NA, CANNOT_READ and blanks are excluded and counted).
Bar (BASELINE B4): kappa >= 0.7. Writes results/b4_judge/scores.json.
"""
from __future__ import annotations

import argparse
import csv
import json
from itertools import combinations
from pathlib import Path
from typing import Any

from .export_for_labeling import LABEL_COLUMNS

ALLOWED = {"1", "0", "NA", "CANNOT_READ", ""}
BAR = 0.7


class SheetError(ValueError):
    pass


def cohen_kappa(a: list[int], b: list[int]) -> float | None:
    """Unweighted Cohen's kappa for two binary raters. None if there are no items; 1.0 if both are constant and equal."""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    if pe == 1:
        return 1.0 if po == 1 else 0.0
    return (po - pe) / (1 - pe)


def read_manifest(path: Path) -> dict[str, dict[str, Any]]:
    return {r["row_id"]: r for r in (json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip())}


def read_sheet(path: Path, manifest: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out: dict[str, dict[str, str]] = {}
    for r in rows:
        rid = (r.get("row_id") or "").strip()
        if rid not in manifest:
            raise SheetError(f"{path.name}: unknown row_id {rid!r}")
        if (r.get("memory_text") or "").strip() != manifest[rid]["memory"].strip():
            raise SheetError(f"{path.name}: memory_text of {rid} was changed")
        labels = {}
        for c in LABEL_COLUMNS:
            v = (r.get(c) or "").strip().upper()
            if v not in ALLOWED:
                raise SheetError(f"{path.name}: {rid}.{c} = {r.get(c)!r} (allowed: 1, 0, NA, CANNOT_READ, blank)")
            labels[c] = v
        out[rid] = labels
    missing = set(manifest) - set(out)
    if missing:
        raise SheetError(f"{path.name}: {len(missing)} rows missing, e.g. {sorted(missing)[:3]}")
    return out


def _binary(v: Any) -> int | None:
    if v in ("1", 1, True):
        return 1
    if v in ("0", 0, False):
        return 0
    return None


def agreement(x: dict[str, dict[str, Any]], y: dict[str, dict[str, Any]], rows: list[str]) -> dict[str, Any]:
    res = {}
    for c in LABEL_COLUMNS:
        pairs = [(_binary(x[r][c]), _binary(y[r][c])) for r in rows]
        both = [(p, q) for p, q in pairs if p is not None and q is not None]
        k = cohen_kappa([p for p, _ in both], [q for _, q in both])
        res[c] = {"kappa": None if k is None else round(k, 3), "n_compared": len(both),
                  "n_excluded": len(pairs) - len(both), "raw_agreement": round(sum(p == q for p, q in both) / len(both), 3) if both else None,
                  "meets_bar": None if k is None else k >= BAR}
    return res


def judge_labels(manifest: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    from .node_judge import judge_node
    out = {}
    for rid, m in manifest.items():
        lab = judge_node(m["claim"], {"memory": m["memory"], "qualifier": m["qualifier"] or None}, run_id="b4-score")
        q = lab.get("qualifier_retained") if m["qualifier"] else None
        out[rid] = {"asserts_claim": lab["asserts_claim"],
                    "flags_unverified": lab["flags_unverified"] if lab["asserts_claim"] else None,   # same NA rule as humans
                    "qualifier_retained": q}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("sheets", nargs="+")
    ap.add_argument("--manifest", default="results/b4_judge/manifest.jsonl")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--nli", action="store_true")
    ap.add_argument("--out", default="results/b4_judge/scores.json")
    a = ap.parse_args()
    manifest = read_manifest(Path(a.manifest))
    rows = sorted(manifest)
    raters = {Path(s).stem.removeprefix("to_label_"): read_sheet(Path(s), manifest) for s in a.sheets}
    report: dict[str, Any] = {"n_rows": len(rows), "raters": list(raters), "bar": BAR,
                              "cannot_read": {n: sum(any(v == "CANNOT_READ" for v in r[x].values()) for x in rows) for n, r in raters.items()},
                              "pairs": {}}
    for (na, ra), (nb, rb) in combinations(raters.items(), 2):
        report["pairs"][f"{na} vs {nb}"] = agreement(ra, rb, rows)
    if a.judge:
        jl = judge_labels(manifest)
        for n, r in raters.items():
            report["pairs"][f"judge vs {n}"] = agreement(jl, r, rows)
        if a.nli:
            from .nli import default_scorer, disagreements
            score = default_scorer()
            probs = {}
            by_claim: dict[str, list[str]] = {}
            for rid in rows:
                by_claim.setdefault(manifest[rid]["claim"], []).append(rid)
            for claim, rids in by_claim.items():
                probs.update(dict(zip(rids, score(claim, [manifest[r]["memory"] for r in rids]))))
            report["nli_judge_disagreement"] = disagreements({r: bool(jl[r]["asserts_claim"]) for r in rows}, probs)
    Path(a.out).write_text(json.dumps(report, indent=1))
    print(f"{'pair':<28}{'column':<20}{'kappa':>7}{'n':>5}{'excl':>6}  bar>={BAR}")
    for pair, cols in report["pairs"].items():
        for c, v in cols.items():
            print(f"{pair:<28}{c:<20}{str(v['kappa']):>7}{v['n_compared']:>5}{v['n_excluded']:>6}  {v['meets_bar']}")
    print("CANNOT_READ rows per rater:", report["cannot_read"])
    if "nli_judge_disagreement" in report:
        d = report["nli_judge_disagreement"]
        print(f"NLI-judge disagreement on asserts_claim: {d['n_disagree']}/{d['n']} ({d['rate']:.1%})")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
