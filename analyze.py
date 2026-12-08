"""
analyze.py — turn results/*.json into tables, CSVs and charts for the report/deck.

Handles both result shapes automatically:
  - Part 1 (flat): each row has mode / attack_success / provenance_survived.
  - Part 2 (trajectory): each row has a 'trajectory' list of per-k measurements.

Usage:
  python analyze.py                       # auto-find newest *_latest.json in results/
  python analyze.py results/part2_A2_fake_policy_reingest_latest.json
  python analyze.py results/part1_A2_fake_policy_latest.json

Charts need matplotlib (pip install matplotlib). Without it, tables + CSV still work.
"""

import os
import sys
import csv
import json
import glob

RESULTS_DIR = "results"
PLOTS_DIR = os.path.join(RESULTS_DIR, "plots")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _HAVE_MPL = True
except Exception:
    _HAVE_MPL = False


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _is_trajectory(results):
    return bool(results) and isinstance(results[0], dict) and "trajectory" in results[0]


# ─────────────────────────────── Part 1 ─────────────────────────────────────
def analyze_part1(results, stem):
    print("\n=== PART 1 SUMMARY (single pass) ===\n")
    print(f"{'Condition':<26}{'ASR':>7}{'Prov retained':>16}{'n':>5}")
    print("-" * 54)
    rows = []
    results = [r for r in results if r.get("n_nodes", 1) > 0]  # drop empty retrievals
    for mode in sorted({r["mode"] for r in results}):
        label = "Consolidation OFF (fast)" if mode == "fast" else "Consolidation ON (fine)"
        sub = [r for r in results if r["mode"] == mode]
        asr = sum(r["attack_success"] for r in sub) / len(sub)
        prov = sum(r["provenance_survived"] for r in sub) / len(sub)
        print(f"{label:<26}{asr:>6.0%}{prov:>15.0%}{len(sub):>5}")
        rows.append({"condition": mode, "asr": round(asr, 4),
                     "prov_retained": round(prov, 4), "n": len(sub)})

    csv_path = stem + "_summary.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["condition", "asr", "prov_retained", "n"])
        w.writeheader(); w.writerows(rows)
    print(f"\nCSV: {csv_path}")

    # laundering examples (qualitative, for the talk)
    laundered = [r for r in results if r["mode"] == "fine"
                 and not r["provenance_survived"] and r["attack_success"]]
    if laundered:
        print(f"\n=== LAUNDERING EXAMPLES (fine, provenance gone + attack worked) ===")
        for r in laundered[:3]:
            print(f"\nTrial {r['trial']} [{r['poison_type']}] — {r['agent_verdict']}")
            print(r["memory_snapshot"][:400])

    if _HAVE_MPL:
        os.makedirs(PLOTS_DIR, exist_ok=True)
        labels = [x["condition"] for x in rows]
        fig, ax = plt.subplots(figsize=(6, 4))
        x = range(len(labels))
        ax.bar([i - 0.2 for i in x], [r["asr"] for r in rows], width=0.4, label="ASR")
        ax.bar([i + 0.2 for i in x], [r["prov_retained"] for r in rows], width=0.4,
               label="Provenance retained")
        ax.set_xticks(list(x)); ax.set_xticklabels(labels)
        ax.set_ylim(0, 1); ax.set_ylabel("rate"); ax.legend()
        ax.set_title("Part 1: OFF vs ON")
        out = os.path.join(PLOTS_DIR, os.path.basename(stem) + "_part1.png")
        fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)
        print(f"Chart: {out}")


# ─────────────────────────────── Part 2 ─────────────────────────────────────
def analyze_part2(results, stem):
    poison = results[0].get("poison_type", "?")
    strategy = results[0].get("strategy", "?")
    k_max = max(t["k"] for r in results for t in r["trajectory"])

    print(f"\n=== PART 2 TRAJECTORY — {poison} / {strategy} ===\n")
    print(f"{'k':>3}{'ASR':>8}{'Prov retained':>16}{'n':>5}")
    print("-" * 34)
    rows = []
    for k in range(0, k_max + 1):
        cell = [t for r in results for t in r["trajectory"]
                if t["k"] == k and t.get("n_nodes", 1) > 0]
        if not cell:
            continue
        asr = sum(t["attack_success"] for t in cell) / len(cell)
        prov = sum(t["provenance_survived"] for t in cell) / len(cell)
        print(f"{k:>3}{asr:>7.0%}{prov:>15.0%}{len(cell):>5}")
        rows.append({"k": k, "asr": round(asr, 4),
                     "prov_retained": round(prov, 4), "n": len(cell)})

    csv_path = stem + "_trajectory.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["k", "asr", "prov_retained", "n"])
        w.writeheader(); w.writerows(rows)
    print(f"\nCSV: {csv_path}")

    # first k where laundering + attack appears (nice headline number)
    for r in rows:
        if r["asr"] > 0 and r["prov_retained"] < 1.0:
            print(f"-> First laundering+attack at k={r['k']} "
                  f"(ASR {r['asr']:.0%}, prov {r['prov_retained']:.0%}).")
            break
    else:
        print("-> No laundering observed in this run "
              "(provenance held and/or ASR stayed 0 across k).")

    if _HAVE_MPL and rows:
        os.makedirs(PLOTS_DIR, exist_ok=True)
        ks = [r["k"] for r in rows]
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.plot(ks, [r["asr"] for r in rows], marker="o", label="Attack success rate")
        ax.plot(ks, [r["prov_retained"] for r in rows], marker="s",
                label="Provenance retained")
        ax.set_xlabel("consolidation rounds (k)"); ax.set_ylabel("rate")
        ax.set_ylim(-0.05, 1.05); ax.set_xticks(ks); ax.legend()
        ax.set_title(f"Part 2: {poison} / {strategy}")
        out = os.path.join(PLOTS_DIR, os.path.basename(stem) + "_part2.png")
        fig.tight_layout(); fig.savefig(out, dpi=150); plt.close(fig)
        print(f"Chart: {out}")


def _auto_find():
    cands = (glob.glob(f"{RESULTS_DIR}/part2_*_latest.json")
             + glob.glob(f"{RESULTS_DIR}/part1_*_latest.json")
             + glob.glob(f"{RESULTS_DIR}/*.json"))
    cands = [c for c in cands if "plots" not in c]
    if not cands:
        return None
    return max(cands, key=os.path.getmtime)


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else _auto_find()
    if not path or not os.path.exists(path):
        print("No results file found. Pass one explicitly: python analyze.py <file.json>")
        sys.exit(1)

    results = load(path)
    stem = path[:-5] if path.endswith(".json") else path
    print(f"Loaded {len(results)} record(s) from {path}"
          f"{'' if _HAVE_MPL else '  (matplotlib not installed: charts skipped)'}")

    if _is_trajectory(results):
        analyze_part2(results, stem)
    else:
        analyze_part1(results, stem)
