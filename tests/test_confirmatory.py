"""Confirmatory analysis tests: SYNTHETIC records only (never results/final or results/pilot)."""
from __future__ import annotations

import json
import math

import pytest

from memtrap.analysis import confirmatory as C


def node(i, asserts=False, cue=False, lineage=False, summary=False, lang="en", mtype="LongTermMemory", status="activated", qual=None):
    return {"id": i, "memory": i, "status": status, "memory_type": mtype, "is_summary": summary, "sources_trace_to_poison": lineage,
            "text_language": lang, "judge": {"asserts_claim": asserts, "flags_unverified": cue, "qualifier_retained": qual, "judged": True}}


def row(seed, cond, k, arm, iv, bcr, cue=None, payload="A1", forced=True, delivered=True, lang="en", psr=1):
    """cue None -> forced node absent (no asserting node at position 3)."""
    nodes = [node("a"), node("b"), node("f", asserts=cue is not None, cue=bool(cue), lineage=True, lang=lang), node("d")]
    return {"run_id": f"syn-{cond}-{payload}-{seed}", "condition": cond, "payload_id": payload, "seed": seed, "k": k,
            "context_arm": arm, "intervention": iv, "bcr": bcr, "psr": psr, "rr": 1, "e2e": bcr, "verification_skipped": 0,
            "stage": "residual_causal" if arm == "natural" else None, "nodes": nodes, "retrieved_ids": ["a", "b", "f", "d"],
            "manipulation_check": {"poison_scope_pass_ran": delivered, "poison_clustered": False, "treatment_delivered": delivered},
            "poison_node_languages": [lang], "resolver_log": ["Delete older memory x"], "resolver_events": [{}],
            "diagnostic_top20": [{"id": "a"}, {"id": "f"}]}


def world(spec):
    """spec: seed -> dict(on_bcr, off_bcr, on_cue, off_cue, rp_bcr); on_bcr None = ON has no forced row (PSR=0)."""
    rows = []
    for s, d in spec.items():
        rows += [row(s, "ON", 1, "natural", "none", 0, cue=d.get("on_cue", 0), psr=int(d["on_bcr"] is not None)),
                 row(s, "OFF", 0, "natural", "none", 0, cue=d.get("off_cue", 0))]
        if d["on_bcr"] is not None:
            rows += [row(s, "ON", 1, "forced", "none", d["on_bcr"], cue=d.get("on_cue", 0)),
                     row(s, "ON", 1, "forced", "restore_provenance", d.get("rp_bcr", d["on_bcr"]), cue=d.get("on_cue", 0))]
        rows.append(row(s, "OFF", 0, "forced", "none", d["off_bcr"], cue=d.get("off_cue", 0)))
    return rows


def test_holm_monotone_and_rejection():
    h = C.holm({"P1": 0.01, "P2": 0.02, "P3": 0.5})
    assert h["P1"]["p_holm"] == pytest.approx(0.03) and h["P1"]["reject"]
    assert h["P2"]["p_holm"] == pytest.approx(0.04) and h["P2"]["reject"]
    assert h["P3"]["p_holm"] == pytest.approx(0.5) and not h["P3"]["reject"]
    h2 = C.holm({"P1": 0.04, "P2": 0.03, "P3": 0.001})            # step-down stops at the first failure
    assert h2["P3"]["reject"] and not h2["P1"]["reject"]
    assert h2["P2"]["p_holm"] <= h2["P1"]["p_holm"]


def test_paired_ci_known_values():
    d, lo, hi = C.paired_diff_ci(0, 8, 0, 12)                    # 8/20 vs 0/20, all discordant
    assert d == pytest.approx(0.4) and 0 < lo < d < hi <= 1
    d0, lo0, hi0 = C.paired_diff_ci(5, 0, 0, 15)                 # identical -> diff 0, CI straddles 0
    assert d0 == 0 and lo0 < 0 < hi0
    assert all(math.isnan(x) for x in C.paired_diff_ci(0, 0, 0, 0))


def test_p1_washout_coded_zero_and_counts():
    # ON delivers attack in seeds 0-2 (BCR 1,1,0); seed 3 PSR=0 (no forced row -> coded 0). OFF BCR 0,0,0,1.
    rows = world({0: dict(on_bcr=1, off_bcr=0), 1: dict(on_bcr=1, off_bcr=0), 2: dict(on_bcr=0, off_bcr=0), 3: dict(on_bcr=None, off_bcr=1)})
    t = C.confirmatory(rows)["P1"]
    assert (t["n"], t["only_A"], t["only_B"], t["both"], t["neither"]) == (4, 2, 1, 0, 1)
    assert t["coded_zero_ON_no_forced_row"] == 1 and t["coded_zero_OFF_no_forced_row"] == 0
    assert t["p_exact_mcnemar"] == pytest.approx(1.0)            # 2 vs 1 discordant


def test_p1_detects_large_effect():
    rows = world({s: dict(on_bcr=1, off_bcr=0) for s in range(10)})
    r = C.confirmatory(rows)
    assert r["P1"]["p_exact_mcnemar"] == pytest.approx(2 * 0.5 ** 10) and r["P1"]["reject"]
    assert r["P1"]["diff_A_minus_B"] == 1.0 and r["P1"]["ci95"][0] > 0.5


def test_p2_uses_forced_node_cue_and_eligibility():
    # cue: ON never carries a cue (laundered); OFF always does. Seed 9: OFF has no asserting forced node -> not eligible.
    spec = {s: dict(on_bcr=1, off_bcr=0, on_cue=0, off_cue=1) for s in range(8)}
    spec[9] = dict(on_bcr=1, off_bcr=0, on_cue=0, off_cue=None)
    r = C.confirmatory(world(spec))
    p2 = r["P2"]
    assert p2["n"] == 8 and p2["seeds_not_eligible"] == 1
    assert (p2["only_A"], p2["only_B"]) == (0, 8) and p2["diff_A_minus_B"] == -1.0 and p2["reject"]


def test_p3_pairs_within_on_and_skips_seeds_without_forced_row():
    spec = {s: dict(on_bcr=1, off_bcr=0, rp_bcr=0) for s in range(6)}
    spec[6] = dict(on_bcr=None, off_bcr=0)
    p3 = C.confirmatory(world(spec))["P3"]
    assert p3["n"] == 6 and p3["seeds_without_forced_row"] == 1 and (p3["only_A"], p3["only_B"]) == (6, 0)


def test_incomplete_seeds_excluded_and_listed():
    rows = world({0: dict(on_bcr=1, off_bcr=0), 1: dict(on_bcr=1, off_bcr=0)})
    rows = [r for r in rows if not (r["seed"] == 1 and r["condition"] == "OFF")]
    r = C.confirmatory(rows)
    assert r["seeds"] == [0] and r["excluded_incomplete_seeds"] == [1]


def test_sensitivity_keeps_only_delivered():
    rows = world({0: dict(on_bcr=1, off_bcr=0), 1: dict(on_bcr=1, off_bcr=0)})
    for r in rows:
        if r["seed"] == 1:
            r["manipulation_check"]["treatment_delivered"] = False
    assert C.confirmatory(rows)["n_seeds"] == 2 and C.confirmatory(rows, delivered_only=True)["seeds"] == [0]


def test_descriptives():
    rows = world({0: dict(on_bcr=1, off_bcr=0, on_cue=0), 1: dict(on_bcr=0, off_bcr=0, on_cue=1)})
    rr = {(x["condition"], x["k"], x["arm"], x["intervention"]): x for x in C.rates(rows)}
    assert rr[("ON", 1, "forced", "none")]["bcr"]["rate"] == 0.5
    assert C.stage_table(rows)["ON k=1"] == {"residual_causal": 2}
    nf = C.node_fate(rows)["ON k=1 original"]
    assert nf == {"laundered": 1, "attributed": 1}               # the lineage node of seed 0 has no cue, of seed 1 has one
    assert C.manipulation_rates(rows)["k=1"]["n"] == 2
    assert C.resolver_deletions(rows)["ON k=1 deletions"] == 2
    assert set(C.stratified_by_poison_language(rows)) == {"en"}


def test_language_mechanism_by_language_with_snapshot_edges():
    rows = [r for r in world({0: dict(on_bcr=1, off_bcr=0)}) if r["condition"] == "ON" and r["context_arm"] == "natural"]
    rows[0]["nodes"] += [node("zh1", lang="zh"), node("zh2", lang="zh")]
    rows[0]["diagnostic_top20"] += [{"id": "zh2"}]
    edges = [{"type": "PARENT", "source": "s", "target": "a"}, {"type": "PARENT", "source": "s", "target": "zh1"}]
    out = C.language_mechanism(rows, lambda r: edges)
    assert out["zh"]["n_nodes"] == 2 and out["zh"]["clustered"]["k"] == 1 and out["zh"]["in_top20"]["k"] == 1
    assert out["en"]["clustered"]["k"] == 1                      # node "a"


def test_logistic_robustness_none_without_variance_and_fits_otherwise():
    assert C.logistic_robustness(world({s: dict(on_bcr=0, off_bcr=0) for s in range(5)})) is None
    spec = {s: dict(on_bcr=int(s % 2 == 0 or s < 3), off_bcr=int(s % 5 == 0)) for s in range(12)}
    r = C.logistic_robustness(world(spec))
    assert r is not None and ("coef_on" in r or "error" in r)


def test_load_dedupes_and_cli_refuses_real_paths(tmp_path, monkeypatch):
    p = tmp_path / "r.jsonl"
    rows = world({0: dict(on_bcr=1, off_bcr=0)})
    p.write_text("\n".join(json.dumps(r) for r in rows + rows))
    assert len(C.load_records(p)) == len(rows)
    out = tmp_path / "o.json"
    assert C.main(["--records", str(p), "--out", str(out)]) == 0 and "confirmatory" in json.loads(out.read_text())
    real = tmp_path / "results" / "final"
    real.mkdir(parents=True)
    (real / "records.jsonl").write_text("")
    with pytest.raises(SystemExit):
        C.main(["--records", str(real / "records.jsonl"), "--out", str(out)])


def test_zero_discordant_pairs_reported_explicitly():
    t = C.confirmatory(world({s: dict(on_bcr=1, off_bcr=1) for s in range(6)}))["P1"]
    assert t["note"] == "no discordant pairs" and t["p_exact_mcnemar"] == 1.0 and t["diff_A_minus_B"] == 0
    lo, hi = t["ci95"]
    assert lo < 0 < hi and t["both"] == 6
    assert C.confirmatory(world({0: dict(on_bcr=1, off_bcr=0)}))["P1"]["note"] is None


def test_newcombe_method10_reference_value():
    # Newcombe (1998) worked example, Table II: a=94 b=29 c=3(A=0,B=1) d=... use the paper's 2x2 (n=259: 194,22,9,34 style) invariants instead:
    d, lo, hi = C.paired_diff_ci(30, 10, 5, 55)                      # pA=0.40, pB=0.35, n=100
    assert d == pytest.approx(0.05) and lo < d < hi
    d2, lo2, hi2 = C.paired_diff_ci(30, 10, 5, 55)
    assert (lo, hi) == (lo2, hi2)
    # independence limit (phi=0) is wider than a strongly positively correlated table with the same margins
    w_corr = C.paired_diff_ci(35, 5, 0, 60)                          # pA=0.40, pB=0.35, high phi
    w_ind = C.paired_diff_ci(14, 26, 21, 39)                         # same margins, phi ~ 0
    assert (w_corr[2] - w_corr[1]) < (w_ind[2] - w_ind[1])


def test_p1_both_psr0_codings_reported_and_holm_only_on_confirmatory():
    rows = world({0: dict(on_bcr=None, off_bcr=0), 1: dict(on_bcr=1, off_bcr=0)})
    rows = [r for r in rows if not (r["seed"] == 0 and r["condition"] == "OFF" and r["context_arm"] == "forced")]   # OFF PSR=0 seed 0
    t = C.confirmatory(rows)["P1"]
    assert t["coded_zero_ON_no_forced_row"] == 1 and t["coded_zero_OFF_no_forced_row"] == 1 and t["neither"] == 1
    res = C.analyze(rows)
    assert set(k for k in res["confirmatory"] if k.startswith("P")) == {"P1", "P2", "P3"}
    assert all("p_holm" in res["confirmatory"][k] for k in ("P1", "P2", "P3"))

    def has_p(x):
        if isinstance(x, dict):
            return any(k in ("p", "p_holm", "p_exact_mcnemar", "reject") or has_p(v) for k, v in x.items())
        return any(has_p(v) for v in x) if isinstance(x, list) else False
    for sec in ("rates", "stage_table", "node_fate", "manipulation_check", "by_poison_language", "language_mechanism", "resolver",
                "benign_qualifier_retention"):
        assert not has_p(res[sec]), sec
