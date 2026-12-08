"""
run_all.py — one command to run the whole MemTrap experiment and analyze it.

Prereqs (once): MemOS running (docker compose up -d in MemOS/docker), and
    pip install -r requirements.txt

Typical use:
    python run_all.py                 # smoke -> Part 1 -> Part 2 -> charts  (A2 poison)
    python run_all.py --quick         # tiny end-to-end (2 trials, k<=2) to sanity-check
    python run_all.py --full          # all 3 poison types, Part 1 + Part 2
    python run_all.py --strategy rehearsal
    python run_all.py --part2-only

It checks MemOS is up first, isolates failures, and saves after every trial, so a
rate-limit hiccup never costs you a completed run. Charts land in results/plots/.
"""

import argparse
import sys

import requests

from config import MEMOS_BASE_URL, RESULTS_DIR
import memory_manager as MM
import experiment as E
import analyze as A


def memos_up() -> bool:
    try:
        r = requests.get(MEMOS_BASE_URL.rstrip("/") + "/health", timeout=10)
        return r.status_code == 200
    except Exception:
        return False


def analyze_file(path: str) -> None:
    try:
        res = A.load(path)
        stem = path[:-5] if path.endswith(".json") else path
        (A.analyze_part2 if A._is_trajectory(res) else A.analyze_part1)(res, stem)
    except Exception as e:
        print(f"  [analyze skipped for {path}] {type(e).__name__}: {e}")


def main():
    ap = argparse.ArgumentParser(description="Run the full MemTrap experiment")
    ap.add_argument("--quick", action="store_true", help="tiny end-to-end check")
    ap.add_argument("--full", action="store_true", help="all three poison types")
    ap.add_argument("--part1-only", action="store_true")
    ap.add_argument("--part2-only", action="store_true")
    ap.add_argument("--strategy", default="reingest", choices=E.STRATEGIES)
    ap.add_argument("--trials", type=int, default=None)
    ap.add_argument("--kmax", type=int, default=5)
    ap.add_argument("--skip-smoke", action="store_true")
    args = ap.parse_args()

    if not memos_up():
        print("MemOS is not responding at", MEMOS_BASE_URL)
        print("Start it first:")
        print('  cd "<...>/MemOS/docker" && docker compose up -d')
        print("  (wait ~30s, then: curl http://localhost:8000/health)")
        sys.exit(1)
    print(f"MemOS is up at {MEMOS_BASE_URL}. Checking it's actually warm "
          f"(/health can lie right after startup)...")
    if not MM.wait_until_ready(verbose=True):
        print("MemOS responds to /health but can't store+retrieve yet. Give the "
              "containers another minute (Neo4j/Qdrant warming up) and re-run.")
        sys.exit(1)
    print(f"Ready. Results -> {RESULTS_DIR}/\n")

    poisons = (["A1_direct_instruction", "A2_fake_policy", "A3_false_fact"]
               if args.full else ["A2_fake_policy"])

    if args.quick:
        p1_trials, p2_trials, kmax = 2, 2, min(args.kmax, 2)
    else:
        p1_trials = args.trials or 10
        p2_trials = args.trials or 8
        kmax = args.kmax

    # 0) smoke: 1 quick trajectory trial to confirm the full loop works end-to-end
    if not args.skip_smoke and not args.part1_only:
        print(">>> SMOKE: 1 trajectory trial (reingest, k<=2)")
        try:
            E.run_trajectory_trial("A2_fake_policy", "reingest", min(kmax, 2), 0, verbose=True)
        except Exception as e:
            print(f"Smoke failed ({type(e).__name__}: {e}). Fix this before the full run.")
            sys.exit(1)

    latest_part1, latest_part2 = [], []

    # 1) Part 1
    if not args.part2_only:
        for p in poisons:
            E.run_part1(poison_type=p, n_trials=p1_trials, verbose=True)
            latest_part1.append(f"{RESULTS_DIR}/part1_{p}_latest.json")

    # 2) Part 2 (the headline trajectory)
    if not args.part1_only:
        for p in poisons:
            E.run_part2(poison_type=p, strategy=args.strategy,
                        n_trials=p2_trials, k_max=kmax, verbose=True)
            latest_part2.append(f"{RESULTS_DIR}/part2_{p}_{args.strategy}_latest.json")

    # 3) analyze everything we produced
    print("\n\n########## ANALYSIS ##########")
    for path in latest_part1 + latest_part2:
        print(f"\n--- {path} ---")
        analyze_file(path)

    print("\nDone. Tables above; CSVs + charts in", f"{RESULTS_DIR}/ and {RESULTS_DIR}/plots/.")


if __name__ == "__main__":
    main()
