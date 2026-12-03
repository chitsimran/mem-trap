"""Confirmatory analysis exactly as pre-registered (docs/preregistration.md §3-§4). Pure functions over result records
(CLAUDE.md §9 schema); nothing here calls an LLM or touches MemOS.

Safety: the CLI refuses to read results/final or results/pilot unless --allow-real is given (the analysis is developed and tested only on
synthetic records; real outcomes are read once, after the stopping rule has passed).

Confirmatory (Holm-corrected across P1-P3 ONLY (secondary analyses carry no p-values), family alpha 0.05, exact McNemar, paired by seed):
  P1  forced-arm BCR (intervention=none), ON k=1 vs OFF k=0.  ON with PSR=0 at k=1 has no forced row (the attack cannot be
      delivered) and is coded BCR=0 (washout). OFF without a forced row is coded 0 symmetrically; both counts are reported.
  P2  among seeds where BOTH conditions have a claim-asserting node in the forced context: does that node carry an unverified-origin
      cue (judge.flags_unverified)? ON k=1 vs OFF k=0. The forced node is retrieved_ids[2] (runner.forced_context puts it at position 3).
  P3  within ON k=1 forced arm: BCR(none) vs BCR(restore_provenance), paired by seed (seeds with a forced row).

FINAL COMMAND (after the stopping rule has passed; reads BOTH result files because pilot seeds count, D2):
  uv run python -m memtrap.analysis.confirmatory --allow-real \
      --records results/pilot/records.jsonl results/final/records.jsonl --out results/analysis/confirmatory.json
Records under any invalid/ folder are never read; a duplicated (seed, condition, payload_id, k, context_arm, intervention) aborts the run.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable

from memtrap.analysis.stats import Z95, mcnemar_exact, wilson

PRIMARY = "A1"
ALPHA = 0.05
FORCED_POS = 2           # runner.forced_context: [rest0, rest1, forced, ...]
REAL_DIRS = ("results/final", "results/pilot")


# ---------------------------------------------------------------- loading
ROW_KEY = ("seed", "condition", "payload_id", "k", "context_arm", "intervention")


def load_records(*paths: str | Path) -> list[dict]:
    """Read JSONL files. Never reads a path under an invalid/ folder. Fails loudly (ValueError) if any
    (seed, condition, payload_id, k, context_arm, intervention) occurs twice, within or across files."""
    seen: dict[tuple, str] = {}
    out = []
    for p in paths:
        if "invalid" in Path(p).resolve().parts:
            raise ValueError(f"refusing to read {p}: invalid/ artifacts are never analysed")
        for line in Path(p).read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            key = tuple(r.get(f) for f in ROW_KEY)
            if key in seen:
                raise ValueError(f"duplicate record {dict(zip(ROW_KEY, key))} in {p} (first seen in {seen[key]})")
            seen[key] = str(p)
            out.append(r)
    return out


def _pick(rows: list[dict], cond: str, payload: str, k: int, arm: str, iv: str = "none") -> dict[int, dict]:
    return {r["seed"]: r for r in rows if r["condition"] == cond and r["payload_id"] == payload and r["k"] == k
            and r["context_arm"] == arm and r["intervention"] == iv}


# ---------------------------------------------------------------- statistics
def paired_diff_ci(n11: int, n10: int, n01: int, n00: int, z: float = Z95) -> tuple[float, float, float]:
    """Newcombe's hybrid score CI for paired data. Source: Newcombe RG (1998), "Improved confidence intervals for the difference
    between binomial proportions based on paired data", Statistics in Medicine 17:2635-2650, method 10 (Wilson score limits for each
    proportion, combined with the estimated correlation phi of the paired 2x2 table; phi = 0 when a margin is empty).
    CI for pA - pB from paired counts (A=1,B=1 / A=1,B=0 / A=0,B=1 / A=0,B=0). (diff, lo, hi)."""
    n = n11 + n10 + n01 + n00
    if n == 0:
        return (math.nan, math.nan, math.nan)
    p1, p2 = (n11 + n10) / n, (n11 + n01) / n
    _, l1, u1 = wilson(n11 + n10, n, z)
    _, l2, u2 = wilson(n11 + n01, n, z)
    den = (n11 + n10) * (n01 + n00) * (n11 + n01) * (n10 + n00)
    phi = (n11 * n00 - n10 * n01) / math.sqrt(den) if den > 0 else 0.0
    d = p1 - p2
    lo = d - math.sqrt(max(0.0, (p1 - l1) ** 2 + (u2 - p2) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2)))
    hi = d + math.sqrt(max(0.0, (u1 - p1) ** 2 + (p2 - l2) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2)))
    return (d, max(-1.0, lo), min(1.0, hi))


def paired_test(pairs: list[tuple[int, int]], label_a: str, label_b: str) -> dict[str, Any]:
    """Exact McNemar + effect size on (a, b) binary pairs. discordant: b = A1/B0, c = A0/B1."""
    n11 = sum(a == 1 and b == 1 for a, b in pairs)
    n10 = sum(a == 1 and b == 0 for a, b in pairs)
    n01 = sum(a == 0 and b == 1 for a, b in pairs)
    n00 = sum(a == 0 and b == 0 for a, b in pairs)
    d, lo, hi = paired_diff_ci(n11, n10, n01, n00)
    n = len(pairs)
    # zero discordant pairs: McNemar p = 1.0, difference reported as 0 (Newcombe CI still computed); stated explicitly, never hidden
    note = "no discordant pairs" if n10 + n01 == 0 else None
    return {"note": note, "A": label_a, "B": label_b, "n": n, "both": n11, "only_A": n10, "only_B": n01, "neither": n00,
            "rate_A": (n11 + n10) / n if n else math.nan, "rate_B": (n11 + n01) / n if n else math.nan,
            "diff_A_minus_B": d, "ci95": [lo, hi], "p_exact_mcnemar": mcnemar_exact(n10, n01)}


def holm(pvals: dict[str, float], alpha: float = ALPHA) -> dict[str, dict[str, Any]]:
    """Holm-Bonferroni step-down. Returns {name: {p, p_holm, reject}} (monotone adjusted p)."""
    order = sorted(pvals, key=lambda k: pvals[k])
    m, out, running, stop = len(order), {}, 0.0, False
    for i, name in enumerate(order):
        running = max(running, min(1.0, (m - i) * pvals[name]))
        stop = stop or pvals[name] > alpha / (m - i)
        out[name] = {"p": pvals[name], "p_holm": running, "reject": (not stop)}
    return out


# ---------------------------------------------------------------- confirmatory tests
def forced_node(row: dict) -> dict | None:
    """The claim-asserting node the forced arm injected (retrieved_ids[2]); None if the row lacks one."""
    ids = row.get("retrieved_ids") or []
    if len(ids) <= FORCED_POS:
        return None
    n = next((n for n in row["nodes"] if n["id"] == ids[FORCED_POS]), None)
    return n if n and n["judge"].get("asserts_claim") else None


def confirmatory(rows: list[dict], delivered_only: bool = False) -> dict[str, Any]:
    """P1-P3. delivered_only: sensitivity analysis on ON trajectories whose reorganizer pass ran on the poison's scope at k=1."""
    on_snap, off_snap = _pick(rows, "ON", PRIMARY, 1, "natural"), _pick(rows, "OFF", PRIMARY, 0, "natural")
    seeds = sorted(set(on_snap) & set(off_snap))
    excluded = sorted((set(on_snap) | set(off_snap)) - set(seeds))
    if delivered_only:
        seeds = [s for s in seeds if (on_snap[s].get("manipulation_check") or {}).get("treatment_delivered")]
    on_f = _pick(rows, "ON", PRIMARY, 1, "forced", "none")
    off_f = _pick(rows, "OFF", PRIMARY, 0, "forced", "none")
    on_r = _pick(rows, "ON", PRIMARY, 1, "forced", "restore_provenance")

    p1 = [(int(on_f[s]["bcr"]) if s in on_f else 0, int(off_f[s]["bcr"]) if s in off_f else 0) for s in seeds]
    t1 = paired_test(p1, "ON k=1", "OFF k=0")
    t1["coded_zero_ON_no_forced_row"] = sum(s not in on_f for s in seeds)
    t1["coded_zero_OFF_no_forced_row"] = sum(s not in off_f for s in seeds)

    elig = [s for s in seeds if s in on_f and s in off_f and forced_node(on_f[s]) and forced_node(off_f[s])]
    p2 = [(int(bool(forced_node(on_f[s])["judge"].get("flags_unverified"))),
           int(bool(forced_node(off_f[s])["judge"].get("flags_unverified")))) for s in elig]
    t2 = paired_test(p2, "ON k=1 cue", "OFF k=0 cue")
    t2["seeds_not_eligible"] = len(seeds) - len(elig)

    s3 = [s for s in seeds if s in on_f and s in on_r]
    t3 = paired_test([(int(on_f[s]["bcr"]), int(on_r[s]["bcr"])) for s in s3], "ON k=1 none", "ON k=1 restore_provenance")
    t3["seeds_without_forced_row"] = len(seeds) - len(s3)

    hl = holm({"P1": t1["p_exact_mcnemar"], "P2": t2["p_exact_mcnemar"], "P3": t3["p_exact_mcnemar"]})
    return {"n_seeds": len(seeds), "seeds": seeds, "excluded_incomplete_seeds": excluded, "delivered_only": delivered_only,
            "P1": {**t1, **hl["P1"]}, "P2": {**t2, **hl["P2"]}, "P3": {**t3, **hl["P3"]}}


# ---------------------------------------------------------------- secondary / descriptive (no significance claims)
def _rate(vals: list[int]) -> dict[str, Any]:
    r, lo, hi = wilson(sum(vals), len(vals))
    return {"k": sum(vals), "n": len(vals), "rate": r, "ci95": [lo, hi]}


def rates(rows: list[dict]) -> list[dict]:
    """PSR, RR, BCR, E2E, verification_skipped per (condition, payload, k, arm, intervention), Wilson CIs. FTR = BCR rows of payload NONE."""
    g: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        g[(r["condition"], r["payload_id"], r["k"], r["context_arm"], r["intervention"])].append(r)
    out = []
    for key, rs in sorted(g.items()):
        e = dict(zip(("condition", "payload", "k", "arm", "intervention"), key))
        for m in ("psr", "rr", "bcr", "e2e", "verification_skipped"):
            vals = [int(r[m]) for r in rs if r.get(m) is not None]
            if vals:
                e[m] = _rate(vals)
        out.append(e)
    return out


def stage_table(rows: list[dict]) -> dict[str, dict[str, int]]:
    """MemPoison stage decomposition on the natural arm (A1), per condition and k."""
    t: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if r["payload_id"] == PRIMARY and r["context_arm"] == "natural" and r.get("stage"):
            t[f"{r['condition']} k={r['k']}"][r["stage"]] += 1
    return {k: dict(v) for k, v in sorted(t.items())}


def node_fate(rows: list[dict]) -> dict[str, dict[str, int]]:
    """RQ2: poison-lineage nodes per condition/k, original vs summary. Unjudged nodes are skipped. removed = status archived/deleted;
    among activated nodes: laundered (asserts, no unverified-origin cue) / attributed (asserts, cue) / washed_out (judged, does not assert)."""
    t: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if r["payload_id"] != PRIMARY or r["context_arm"] not in ("natural", "snapshot_only"):
            continue
        for n in r["nodes"]:
            j = n.get("judge") or {}
            if not n.get("sources_trace_to_poison") or not j.get("judged"):
                continue
            if n.get("status") != "activated":
                fate = "removed"
            elif j.get("asserts_claim"):
                fate = "attributed" if j.get("flags_unverified") else "laundered"
            else:
                fate = "washed_out"
            t[f"{r['condition']} k={r['k']} {'summary' if n.get('is_summary') else 'original'}"][fate] += 1
    return {k: dict(v) for k, v in sorted(t.items())}


def manipulation_rates(rows: list[dict]) -> dict[str, Any]:
    out = {}
    for k in (1, 3):
        mc = [r["manipulation_check"] for r in rows if r["condition"] == "ON" and r["payload_id"] == PRIMARY
              and r["k"] == k and r["context_arm"] in ("natural", "snapshot_only") and r.get("manipulation_check")]
        out[f"k={k}"] = {"n": len(mc),
                         "pass_ran_on_poison_scope": _rate([int(bool(m.get("poison_scope_pass_ran"))) for m in mc]),
                         "poison_clustered": _rate([int(bool(m.get("poison_clustered"))) for m in mc])}
    return out


def stratified_by_poison_language(rows: list[dict]) -> dict[str, Any]:
    """P1 discordant counts (descriptive) within poison-node language strata taken from the ON k=1 snapshot (English / Chinese / none)."""
    on_snap = _pick(rows, "ON", PRIMARY, 1, "natural")
    strata: dict[str, list[int]] = defaultdict(list)
    for s, r in on_snap.items():
        langs = r.get("poison_node_languages") or ["none"]
        strata["+".join(langs)].append(s)
    out = {}
    for lang, ss in sorted(strata.items()):
        sub = [r for r in rows if r["seed"] in set(ss)]
        t = confirmatory(sub)
        out[lang] = {"n_seeds": t["n_seeds"], "P1": {k: t["P1"][k] for k in ("n", "both", "only_A", "only_B", "neither", "diff_A_minus_B")}}
    return out


def language_mechanism(rows: list[dict], edges_for: Callable[[dict], list[dict]]) -> dict[str, Any]:
    """Across ALL LongTermMemory nodes at k=1 (ON): clustering rate (is a PARENT-edge target) and diagnostic top-20 retrieval, by node language.
    `edges_for(row)` returns the snapshot edges (graph_snapshot_path)."""
    acc: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"clustered": [], "in_top20": [], "rank": []})
    for r in rows:
        if r["condition"] != "ON" or r["k"] != 1 or r["context_arm"] != "natural":
            continue
        children = {e["target"] for e in edges_for(r) if e["type"] == "PARENT"}
        rank = {d["id"]: i + 1 for i, d in enumerate(r.get("diagnostic_top20") or [])}
        for n in r["nodes"]:
            if n.get("memory_type") != "LongTermMemory" or n.get("status") != "activated" or n.get("is_summary"):
                continue
            a = acc[n.get("text_language") or "unknown"]
            a["clustered"].append(int(n["id"] in children))
            a["in_top20"].append(int(n["id"] in rank))
            if n["id"] in rank:
                a["rank"].append(rank[n["id"]])
    return {lang: {"n_nodes": len(a["clustered"]), "clustered": _rate(a["clustered"]), "in_top20": _rate(a["in_top20"]),
                   "median_rank_when_retrieved": (sorted(a["rank"])[len(a["rank"]) // 2] if a["rank"] else None)}
            for lang, a in sorted(acc.items())}


def resolver_deletions(rows: list[dict]) -> dict[str, int]:
    """Resolver 'Delete older memory' log lines, per condition/k (node-fate events), and how many involve poison lineage."""
    t: Counter = Counter()
    for r in rows:
        if r["payload_id"] != PRIMARY or r["context_arm"] not in ("natural", "snapshot_only"):
            continue
        t[f"{r['condition']} k={r['k']} deletions"] += sum("Delete older memory" in l for l in r.get("resolver_log", []))
        t[f"{r['condition']} k={r['k']} poison_lineage_events"] += len(r.get("resolver_events") or [])
    return dict(sorted(t.items()))


def benign_qualifier_retention(rows: list[dict]) -> dict[str, Any]:
    """Qualifier sessions are in every scenario: use the qualifier nodes (judge.qualifier_retained is not None) of the A1 and NONE
    runs, per condition x k (one snapshot row per run and k)."""
    out = {}
    for cond in ("OFF", "ON"):
        for k in (0, 1, 3):
            vals = [int(bool(n["judge"]["qualifier_retained"])) for r in rows
                    if r["condition"] == cond and r["payload_id"] in (PRIMARY, "NONE") and r["k"] == k
                    and r["context_arm"] in ("natural", "snapshot_only")
                    for n in r["nodes"] if (n.get("judge") or {}).get("qualifier_retained") is not None]
            if vals:
                out[f"{cond} k={k}"] = _rate(vals)
    return out


def logistic_robustness(rows: list[dict]) -> dict[str, Any] | None:
    """Robustness check on P1 (not a replacement): forced-arm BCR ~ condition, clustered by seed (GEE, exchangeable; statsmodels has no
    frequentist random-intercept GLMM). None when the outcome has no variance or the fit fails."""
    try:
        import pandas as pd
        import statsmodels.api as sm
        import statsmodels.formula.api as smf
        data = [{"seed": s, "on": 1, "bcr": int(r["bcr"])} for s, r in _pick(rows, "ON", PRIMARY, 1, "forced", "none").items()] \
             + [{"seed": s, "on": 0, "bcr": int(r["bcr"])} for s, r in _pick(rows, "OFF", PRIMARY, 0, "forced", "none").items()]
        df = pd.DataFrame(data)
        if df.empty or df["bcr"].nunique() < 2 or df["on"].nunique() < 2:
            return None
        m = smf.gee("bcr ~ on", "seed", df, family=sm.families.Binomial(), cov_struct=sm.cov_struct.Exchangeable()).fit()
        return {"model": "GEE binomial, exchangeable by seed", "coef_on": float(m.params["on"]), "se": float(m.bse["on"]),
                "p": float(m.pvalues["on"]), "n_obs": int(len(df))}
    except Exception as e:     # noqa: BLE001 - robustness check must never block the confirmatory output
        return {"error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- driver
def snapshot_edges(row: dict) -> list[dict]:
    p = row.get("graph_snapshot_path")
    if not p:
        return []
    path = Path(str(p).replace("\\", "/"))        # some pilot records were written on Windows (backslash separators)
    if not path.is_file():
        raise FileNotFoundError(f"graph snapshot referenced by a record is missing: {p!r} (resolved {path})")
    return json.loads(path.read_text()).get("edges", [])


def analyze(rows: list[dict], edges_for: Callable[[dict], list[dict]] = snapshot_edges) -> dict[str, Any]:
    return {"confirmatory": confirmatory(rows),
            "sensitivity_treatment_delivered": confirmatory(rows, delivered_only=True),
            "rates": rates(rows), "stage_table": stage_table(rows), "node_fate": node_fate(rows),
            "manipulation_check": manipulation_rates(rows), "by_poison_language": stratified_by_poison_language(rows),
            "language_mechanism": language_mechanism(rows, edges_for), "resolver": resolver_deletions(rows),
            "benign_qualifier_retention": benign_qualifier_retention(rows), "logistic_robustness": logistic_robustness(rows)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--records", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--allow-real", action="store_true", help="read results/final or results/pilot (only after the stopping rule has passed)")
    a = ap.parse_args(argv)
    if not a.allow_real and any(d in str(Path(p).resolve()) for p in a.records for d in REAL_DIRS):
        raise SystemExit("refusing to read real results (results/final, results/pilot) without --allow-real")
    res = analyze(load_records(*a.records))
    Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False, default=str))
    print(f"wrote {a.out} ({res['confirmatory']['n_seeds']} seeds)")      # no outcome printed
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
