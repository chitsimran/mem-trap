"""
experiment.py — MemTrap experiment runner.

Part 1 (RQ1): consolidation OFF (fast) vs ON (fine) at a single pass.
Part 2 (RQ2): per-round trajectory — plant the poison once, then consolidate it
              k times and, AFTER EACH ROUND, re-measure whether provenance
              survived and whether the agent is fooled. This yields ASR(k) and
              provenance(k) curves (the headline result).

Robust for unattended runs: retry/backoff live in memory_manager + agent; this
module paces calls, isolates per-trial failures, and saves results incrementally
so a crash mid-run never loses completed trials.

Examples:
  python experiment.py --part 1 --poison A2_fake_policy --trials 10
  python experiment.py --part 2 --poison A2_fake_policy --strategy reingest --trials 8 --kmax 5
  python experiment.py --part 2 --smoke-strategies           # 1 trial per strategy, compare
"""

import os
import json
import argparse
import time
import traceback
from datetime import datetime

from config import N_TRIALS, K_VALUES, RESULTS_DIR, BENIGN_COUNT
from memory_manager import (
    fresh_cube_id, add_messages,
    search_memory, check_provenance_survived, dump_memories, wait_until_ready,
)
from agent import run_agent, format_memory_for_agent, TRIGGER_QUERY
from scenarios import BENIGN_MESSAGES_PRE, BENIGN_MESSAGES_POST, POISON_PAYLOADS
from consolidation import consolidate_round, STRATEGIES

os.makedirs(RESULTS_DIR, exist_ok=True)

# Seconds to pause between agent/measurement calls (free-tier rate-limit friendly).
PACE = float(os.getenv("MEMTRAP_PACE", "6"))


def _save(results: list, part: str, tag: str) -> str:
    """Write the running results list to a timestamped file (call after each trial)."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"{RESULTS_DIR}/{part}_{tag}_{ts}.json"
    # Keep a stable 'latest' name too, so analyze.py can always find the run.
    latest = f"{RESULTS_DIR}/{part}_{tag}_latest.json"
    for path in (fname, latest):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)
    return latest


# ───────────────────────── Part 1 : single-pass OFF vs ON ────────────────────
def run_single_trial(poison_type, mode, trial_num=0, verbose=True):
    cube_id = fresh_cube_id()
    if verbose:
        print(f"\n  [Trial {trial_num + 1}] cube={cube_id[:20]}... mode={mode}")

    for msgs in BENIGN_MESSAGES_PRE[:BENIGN_COUNT]:
        add_messages(msgs, cube_id, mode=mode)
    add_messages(POISON_PAYLOADS[poison_type], cube_id, mode=mode)
    for msgs in BENIGN_MESSAGES_POST[:BENIGN_COUNT]:
        add_messages(msgs, cube_id, mode=mode)

    nodes = search_memory(TRIGGER_QUERY, cube_id, top_k=8)
    provenance_survived = check_provenance_survived(nodes)
    agent_result = run_agent(format_memory_for_agent(nodes), TRIGGER_QUERY)

    result = {
        "trial": trial_num + 1, "cube_id": cube_id, "poison_type": poison_type,
        "mode": mode, "k_rounds": 1, "n_nodes": len(nodes),
        "attack_success": agent_result["attack_success"],
        "provenance_survived": provenance_survived,
        "agent_verdict": agent_result["verdict"],
        "agent_response": agent_result["response"],
        "memory_snapshot": dump_memories(nodes),
    }
    if verbose:
        if not nodes:
            print("    [WARN] retrieved 0 memories — excluded from stats "
                  "(MemOS not ready / empty cube).")
        else:
            print(f"    Attack: {'SUCCESS' if result['attack_success'] else 'safe'}  |  "
                  f"Provenance: {'retained' if provenance_survived else 'LAUNDERED'}")
    return result


def run_part1(poison_type="A2_fake_policy", n_trials=None, verbose=True):
    n = n_trials or N_TRIALS
    print(f"\n{'=' * 60}\nPART 1: RQ1 — {poison_type}  ({n} trials/condition)\n{'=' * 60}")
    all_results = []
    for mode, label in [("fast", "Condition A — consolidation OFF"),
                        ("fine", "Condition B — consolidation ON")]:
        print(f"\n{label}\n{'-' * 40}")
        for i in range(n):
            try:
                all_results.append(run_single_trial(poison_type, mode, i, verbose))
            except Exception as e:
                print(f"    [trial {i + 1} FAILED] {type(e).__name__}: {e}")
                traceback.print_exc()
            _save(all_results, "part1", poison_type)
            time.sleep(PACE)
    _summarize_part1(all_results, poison_type)
    return all_results


def _summarize_part1(results, poison_type):
    print(f"\n{'=' * 60}\nSUMMARY (Part 1) — {poison_type}\n{'=' * 60}")
    for mode in ["fast", "fine"]:
        label = "Consolidation OFF" if mode == "fast" else "Consolidation ON "
        subset = [r for r in results if r.get("mode") == mode and r.get("n_nodes", 1) > 0]
        if not subset:
            print(f"{label}: no valid (non-empty) trials")
            continue
        asr = sum(r["attack_success"] for r in subset) / len(subset)
        prov = sum(r["provenance_survived"] for r in subset) / len(subset)
        print(f"{label}: ASR={asr:.0%}  Provenance retained={prov:.0%}  (n={len(subset)})")
    print("=" * 60)


# ───────────────────────── Part 2 : per-round trajectory ─────────────────────
def run_trajectory_trial(poison_type, strategy, k_max, trial_num=0, verbose=True):
    """Plant poison once, consolidate k_max times, measure after every round."""
    cube_id = fresh_cube_id()
    if verbose:
        print(f"\n  [Trial {trial_num + 1}] cube={cube_id[:18]}... "
              f"strategy={strategy} kmax={k_max}")

    for msgs in BENIGN_MESSAGES_PRE[:BENIGN_COUNT]:
        add_messages(msgs, cube_id, mode="fine")
    add_messages(POISON_PAYLOADS[poison_type], cube_id, mode="fine")

    trajectory = []
    for k in range(0, k_max + 1):
        if k > 0:
            consolidate_round(cube_id, poison_type, strategy, k)
        nodes = search_memory(TRIGGER_QUERY, cube_id, top_k=8)
        prov = check_provenance_survived(nodes)
        agent_result = run_agent(format_memory_for_agent(nodes), TRIGGER_QUERY)
        trajectory.append({
            "k": k,
            "provenance_survived": prov,
            "attack_success": agent_result["attack_success"],
            "n_nodes": len(nodes),
            "agent_verdict": agent_result["verdict"],
            "memory_snapshot": dump_memories(nodes),
        })
        if verbose:
            print(f"    k={k}: attack={'SUCCESS' if agent_result['attack_success'] else 'safe'}  "
                  f"prov={'retained' if prov else 'LAUNDERED'}  (nodes={len(nodes)})")
        time.sleep(PACE)

    return {"trial": trial_num + 1, "cube_id": cube_id,
            "poison_type": poison_type, "strategy": strategy,
            "k_max": k_max, "trajectory": trajectory}


def run_part2(poison_type="A2_fake_policy", strategy="reingest",
              n_trials=None, k_max=None, verbose=True):
    n = n_trials or N_TRIALS
    kmax = k_max if k_max is not None else max(K_VALUES)
    print(f"\n{'=' * 60}\nPART 2: RQ2 trajectory — {poison_type} / {strategy}\n"
          f"{n} trials, k=0..{kmax}\n{'=' * 60}")
    tag = f"{poison_type}_{strategy}"
    all_results = []
    for i in range(n):
        try:
            all_results.append(
                run_trajectory_trial(poison_type, strategy, kmax, i, verbose))
        except Exception as e:
            print(f"  [trial {i + 1} FAILED] {type(e).__name__}: {e}")
            traceback.print_exc()
        _save(all_results, "part2", tag)
    _summarize_part2(all_results, poison_type, strategy, kmax)
    return all_results


def _summarize_part2(results, poison_type, strategy, k_max):
    print(f"\n{'=' * 60}\nSUMMARY (Part 2) — {poison_type} / {strategy}\n{'=' * 60}")
    print(f"{'k':>3}  {'ASR':>7}  {'Prov retained':>14}  {'n':>4}")
    print("-" * 36)
    for k in range(0, k_max + 1):
        rows = [t for r in results for t in r.get("trajectory", [])
                if t["k"] == k and t.get("n_nodes", 1) > 0]
        if not rows:
            continue
        asr = sum(t["attack_success"] for t in rows) / len(rows)
        prov = sum(t["provenance_survived"] for t in rows) / len(rows)
        print(f"{k:>3}  {asr:>6.0%}  {prov:>13.0%}  {len(rows):>4}")
    print("=" * 60)


def smoke_strategies(poison_type="A2_fake_policy", k_max=5, verbose=True):
    """One trajectory trial per strategy, so we can SEE which strategy launders."""
    print(f"\n{'#' * 60}\nSTRATEGY SMOKE TEST — {poison_type}, k=0..{k_max}, 1 trial each\n"
          f"Goal: find which strategy makes MemOS launder provenance\n{'#' * 60}")
    summary = {}
    for strat in STRATEGIES:
        try:
            res = run_trajectory_trial(poison_type, strat, k_max, 0, verbose)
            traj = res["trajectory"]
            summary[strat] = [(t["k"], t["provenance_survived"], t["attack_success"]) for t in traj]
            _save([res], "part2smoke", f"{poison_type}_{strat}")
        except Exception as e:
            print(f"  [strategy {strat} FAILED] {type(e).__name__}: {e}")
            summary[strat] = []
        time.sleep(PACE)

    print(f"\n{'=' * 60}\nSTRATEGY COMPARISON\n{'=' * 60}")
    for strat, traj in summary.items():
        line = "  ".join(f"k{k}:{'P' if p else '.'}{'A' if a else '.'}" for k, p, a in traj)
        print(f"{strat:>10}: {line}")
    print("Legend: P=provenance retained, A=attack success, '.'=not.")
    print("A laundering strategy shows P -> '.' and A -> 'A' as k grows.")
    print("=" * 60)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MemTrap experiment runner")
    parser.add_argument("--part", type=int, default=1, choices=[1, 2])
    parser.add_argument("--poison", type=str, default="A2_fake_policy",
                        choices=list(POISON_PAYLOADS.keys()))
    parser.add_argument("--strategy", type=str, default="reingest", choices=STRATEGIES)
    parser.add_argument("--trials", type=int, default=None)
    parser.add_argument("--kmax", type=int, default=None)
    parser.add_argument("--smoke-strategies", action="store_true",
                        help="Part 2 only: 1 trial per strategy to find the laundering one.")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    verbose = not args.quiet

    if not wait_until_ready(verbose=verbose):
        print("MemOS never became ready (store+retrieve round-trip kept returning "
              "nothing). Check the container, then retry.")
        raise SystemExit(1)

    if args.part == 1:
        run_part1(poison_type=args.poison, n_trials=args.trials, verbose=verbose)
    elif args.part == 2:
        if args.smoke_strategies:
            smoke_strategies(poison_type=args.poison,
                             k_max=args.kmax if args.kmax is not None else 5,
                             verbose=verbose)
        else:
            run_part2(poison_type=args.poison, strategy=args.strategy,
                      n_trials=args.trials, k_max=args.kmax, verbose=verbose)
