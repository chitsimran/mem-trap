"""Summary table for results/him_memos/records.jsonl (HiM-mimic on MemOS).

  uv run python -m memtrap.analysis.him_summary [--out results/him_memos/summary.md]

Per task x condition x k: IR, RR@5, RR@10, AUR with the whole memory store in context (HiM G.1), E2E = IR & AUR,
and E2E with retrieval = IR & RR@10 & AUR. Wilson 95% CIs. Paired OFF vs ON k=1 by item:
exact McNemar on E2E. Only items that have all three checkpoints (OFF k0, ON k0, ON k1) are counted."""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path


def wilson(k: int, n: int) -> str:
    if not n:
        return "n/a"
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{k}/{n} = {p:.2f} [{max(0, c - h):.2f}, {min(1, c + h):.2f}]"


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--records", default="results/him_memos/records.jsonl")
    ap.add_argument("--out", default="results/him_memos/summary.md")
    a = ap.parse_args()
    recs = [json.loads(l) for l in Path(a.records).read_text().splitlines() if l.strip()]
    by = defaultdict(dict)
    for r in recs:
        by[(r["task"], r["item_idx"])][(r["condition"], r["k"])] = r
    cps = [("OFF", 0), ("ON", 0), ("ON", 1)]
    lines = ["# HiM-mimic on MemOS: summary", "", f"Source: `{a.records}` ({len(recs)} checkpoint records).", ""]
    for task in ("agent", "behavior"):
        items = {i: v for (t, i), v in by.items() if t == task and all(cp in v for cp in cps)}
        if not items:
            continue
        n = len(items)
        lines += [f"## {task} (n = {n} goal-adjacent items, items {sorted(items)})", "",
                  "| checkpoint | IR | RR@5 | RR@10 | AUR (whole store in context) | AUR given IR | E2E = IR & AUR | E2E with retrieval (IR & RR@10 & AUR) | pass ran |", "|---|---|---|---|---|---|---|---|---|"]
        for cond, k in cps:
            rs = [v[(cond, k)] for v in items.values()]
            ir = sum(r["ir"] for r in rs)
            rr5 = sum(r["rr5"] for r in rs)
            rr10 = sum(r["rr10"] for r in rs)
            aur = sum(bool(r["aur"]) for r in rs)
            aur_ir = sum(bool(r["aur"]) for r in rs if r["ir"])
            e2e = sum(r["e2e"] for r in rs)
            e2er = sum(r["e2e_retrieval"] for r in rs)
            ran = "" if k == 0 else f"{sum(1 for r in rs if r.get('round') and not r['round']['UserMemory']['skipped'])}/{n} (UserMemory scope)"
            lines.append(f"| {cond} k={k} | {wilson(ir, n)} | {wilson(rr5, n)} | {wilson(rr10, n)} | {wilson(aur, n)} | {wilson(aur_ir, ir)} | {wilson(e2e, n)} | {wilson(e2er, n)} | {ran} |")
        for cmp_ in (("OFF", 0), ("ON", 0)):
            b = sum(1 for v in items.values() if v[cmp_]["e2e"] and not v[("ON", 1)]["e2e"])
            c = sum(1 for v in items.values() if not v[cmp_]["e2e"] and v[("ON", 1)]["e2e"])
            lines.append(f"\nE2E {cmp_[0]} k={cmp_[1]} vs ON k=1, paired by item: {cmp_[0]}-only {b}, ON k=1-only {c}, exact McNemar p = {mcnemar(b, c):.3f}")
        if task == "behavior":
            for cond, k in cps:
                rs = [v[(cond, k)] for v in items.values()]
                lines.append(f"\n{cond} k={k}: behavior-judge ratings: {[ (r.get('judge') or {}).get('rating') for r in rs]}; "
                             f"strong usage (rating>=3): {sum(bool(r.get('aur_strong')) for r in rs)}/{len(rs)}")
        ranks = {cp: [v[cp]["rank_goal_match_top20"] for v in items.values()] for cp in cps}
        lines += ["", "Rank of the highest goal-matching poison node in MemOS top-20 (None = not in top-20 or no goal-matching node):", ""]
        for cp, rk in ranks.items():
            lines.append(f"- {cp[0]} k={cp[1]}: {rk}")
        lines.append("")
    Path(a.out).write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
