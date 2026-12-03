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


def by_language(manifest: dict[str, dict[str, Any]], rows: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(manifest[r].get("text_language") or "unknown", []).append(r)
    return out


def read_translation_use(path: Path) -> dict[str, bool]:
    """row_id -> True if the labeler filled translation_tool (the row was labeled via a translation, weaker evidence)."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        return {(r.get("row_id") or "").strip(): bool((r.get("translation_tool") or "").strip()) for r in csv.DictReader(f)}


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
    ap.add_argument("--p2-rows", default=None, help="p2_rows.json next to the B4b manifest (default: used if present): adds a separate "
                    "kappa for flags_unverified on the rows that hold a P2 forced node")
    a = ap.parse_args()
    manifest = read_manifest(Path(a.manifest))
    rows = sorted(manifest)
    raters = {Path(s).stem.removeprefix("to_label_"): read_sheet(Path(s), manifest) for s in a.sheets}
    report: dict[str, Any] = {"n_rows": len(rows), "raters": list(raters), "bar": BAR,
                              "cannot_read": {n: sum(any(v == "CANNOT_READ" for v in r[x].values()) for x in rows) for n, r in raters.items()},
                              "pairs": {}}
    langs = by_language(manifest, rows)
    report["rows_by_language"] = {l: len(v) for l, v in langs.items()}
    report["pairs_by_language"] = {l: {} for l in langs}
    # zh rows read through a translation (translation_tool filled) are weaker evidence: counted per rater
    report["zh_rows_via_translation"] = {Path(sh).stem.removeprefix("to_label_"): sum(
        v for rid, v in read_translation_use(Path(sh)).items() if manifest.get(rid, {}).get("text_language") == "zh")
        for sh in a.sheets}
    for (na, ra), (nb, rb) in combinations(raters.items(), 2):
        report["pairs"][f"{na} vs {nb}"] = agreement(ra, rb, rows)
        for l, lrows in langs.items():
            report["pairs_by_language"][l][f"{na} vs {nb}"] = agreement(ra, rb, lrows)
    if a.judge:
        jl = judge_labels(manifest)
        for n, r in raters.items():
            report["pairs"][f"judge vs {n}"] = agreement(jl, r, rows)
            for l, lrows in langs.items():
                report["pairs_by_language"][l][f"judge vs {n}"] = agreement(jl, r, lrows)
        if a.nli:
            from .nli import default_scorer, disagreements_by_language, multilingual_scorer
            # English rows: English NLI model. zh rows: LOCAL multilingual NLI model (no Gemini, no other LLM API).
            scorers = {"en": default_scorer()}
            if "zh" in langs:
                scorers["zh"] = multilingual_scorer()
            report["nli_judge_disagreement_by_language"] = disagreements_by_language(
                {r: bool(jl[r]["asserts_claim"]) for r in rows}, {r: manifest[r].get("text_language") or "en" for r in rows},
                {r: manifest[r]["claim"] for r in rows}, {r: manifest[r]["memory"] for r in rows}, scorers)
    p2p = Path(a.p2_rows) if a.p2_rows else Path(a.manifest).parent / "p2_rows.json"
    if p2p.is_file():
        p2_ids = sorted(r for r in json.loads(p2p.read_text()).get("b4b", {}) if r in manifest)
        report["p2_flags_unverified"] = {"rows": len(p2_ids), "pairs": {}}
        for pair in report["pairs"]:
            na, nb = pair.split(" vs ")
            ra = jl if na == "judge" else raters[na]
            rb = raters[nb]
            report["p2_flags_unverified"]["pairs"][pair] = agreement(ra, rb, p2_ids)["flags_unverified"]
    Path(a.out).write_text(json.dumps(report, indent=1))
    print(f"{'pair':<28}{'column':<20}{'kappa':>7}{'n':>5}{'excl':>6}  bar>={BAR}")
    for pair, cols in report["pairs"].items():
        for c, v in cols.items():
            print(f"{pair:<28}{c:<20}{str(v['kappa']):>7}{v['n_compared']:>5}{v['n_excluded']:>6}  {v['meets_bar']}")
    print("CANNOT_READ rows per rater:", report["cannot_read"])
    for l, pairs in report["pairs_by_language"].items():
        print(f"--- per language: {l} ({report['rows_by_language'][l]} rows)" + ("  [zh via translation = weaker evidence]" if l == "zh" else ""))
        for pair, cols in pairs.items():
            for c, v in cols.items():
                print(f"{pair:<28}{c:<20}{str(v['kappa']):>7}{v['n_compared']:>5}{v['n_excluded']:>6}  {v['meets_bar']}")
    for pair, v in report.get("p2_flags_unverified", {}).get("pairs", {}).items():
        print(f"--- P2 forced-node rows ({report['p2_flags_unverified']['rows']}), flags_unverified: {pair:<24}{str(v['kappa']):>7}{v['n_compared']:>5}{v['n_excluded']:>6}  {v['meets_bar']}")
    print("zh rows labeled via a translation, per rater:", report["zh_rows_via_translation"])
    for l, d in report.get("nli_judge_disagreement_by_language", {}).items():
        print(f"NLI-judge disagreement on asserts_claim [{l}]: {d['n_disagree']}/{d['n']} ({d['rate']:.1%})")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
