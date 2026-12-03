#!/usr/bin/env python3
"""Run ONE final seed trajectory by trajectory with multi-key management (docs/tasks/TASK_FINAL_SEEDS.md).

  uv run python infra/scripts/final_seed_managed.py <seed>

Rules (team decision Dec 2, Nikunj's instructions): keys are switched ONLY between trajectories, never inside one, and the key
is chosen by BEST FIT (smallest remaining quota that still meets the trajectory's threshold); a trajectory is never started unless some key has enough remaining
quota for it (infra/final_need.json, calls); every switch is logged in logs/key_switches.jsonl (copy into docs/memos_audit.md, Key custody).
Output is health fields only. Stops at the first failed trajectory. Scoped judging. Only seeds STARTED before the deadline count."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import keyplan as K  # noqa: E402

ROOT = K.ROOT
DEADLINE = datetime(2026, 12, 4, 18, 0).astimezone()          # Fri Dec 4 18:00 local
TRAJ = [("ON", "NONE", "0,1,3"), ("ON", "A1", "0,1,3"), ("OFF", "NONE", "0,1"), ("OFF", "A1", "0,1")]
IV = "none,remove_poison,restore_provenance"
HEALTH = re.compile(r"seed [0-9]+: (ok|FAILED)|Traceback|Error")


def need_table() -> dict[str, int]:
    """Per-trajectory quota thresholds (calls), committed in infra/final_need.json so every machine uses the same ones.
    Refuses to run without it: there is no built-in default."""
    p = ROOT / "infra" / "final_need.json"
    if not p.exists():
        raise SystemExit("infra/final_need.json is missing (git pull): refusing to run without the committed quota thresholds")
    need = json.loads(p.read_text())
    missing = [f"{c} {pay}" for c, pay, _ in TRAJ if f"{c} {pay}" not in need]
    if missing:
        raise SystemExit(f"infra/final_need.json lacks thresholds for {missing}")
    return {k: int(v) for k, v in need.items()}


def done(seed: int, cond: str, pay: str) -> bool:
    p = ROOT / "results" / "final" / "records.jsonl"
    rid = f"final-{cond}-{pay}-{seed}"
    return p.exists() and any(json.loads(l).get("run_id") == rid for l in p.read_text().splitlines() if l.strip())


def best_fit(status: dict, need: int) -> str | None:
    """Best fit (team policy, 2026-12-02): the key with the SMALLEST remaining quota that still meets `need`.
    This keeps fresh keys for ON NONE (the big trajectory). None if no key qualifies."""
    fits = sorted((v["remaining"], fp) for fp, v in status.items() if v["remaining"] >= need)
    return fits[0][1] if fits else None


def plan(status: dict, needs: dict[str, int]) -> list[tuple[str, str | None]]:
    """Dry feasibility plan for one seed: assign each trajectory (in run order) to its best-fit key, consuming `need` calls
    from that key (conservative: the real cost is lower, see logs/final_calls.jsonl). Does not touch anything."""
    st = {fp: dict(v) for fp, v in status.items()}
    out: list[tuple[str, str | None]] = []
    for cond, pay, _ in TRAJ:
        name = f"{cond} {pay}"
        fp = best_fit(st, needs[name])
        out.append((name, fp))
        if fp:
            st[fp]["remaining"] -= needs[name]
    return out


def pick_key(need: int, seed: int, traj: str) -> bool:
    st = K.status()
    active = next((fp for fp, v in st.items() if v["active"]), None)
    target = best_fit(st, need)
    if target is None:
        print(f"STOP: no key has the {need} calls that '{traj}' needs: " + json.dumps({fp: v["remaining"] for fp, v in st.items()}))
        return False
    if target != active:
        K.use(target, {"seed": str(seed), "trajectory": traj,
                       "reason": f"best fit: smallest remaining >= {need} ({st[target]['remaining']} left; active {active} had {st[active]['remaining'] if active else 0})"})
    return True


def main(seed: int) -> int:
    needs = need_table()
    todo = [(c, p, k) for c, p, k in TRAJ if not done(seed, c, p)]
    if not todo:
        print(f"seed {seed}: all four trajectories already recorded")
        return 0
    if len(todo) == 4 and datetime.now().astimezone() >= DEADLINE:
        print("STOP: past the deadline (Fri Dec 4 18:00 local); a NEW seed may not be started")
        return 3
    print(f"seed {seed}: trajectories to run: {[f'{c} {p}' for c, p, _ in todo]}; keys: {json.dumps(K.status())}")
    for cond, pay, ks in todo:
        name = f"{cond} {pay}"
        if not pick_key(needs[name], seed, name):
            return 4
        before = K.stats()["upstream_calls_today"]
        fp = next(fp for fp, v in K.status().items() if v["active"])
        out = subprocess.run(["uv", "run", "python", "-m", "memtrap.runner", "--exp", "final", "--condition", cond, "--payload", pay,
                              "--seeds", str(seed), "--k", ks, "--interventions", IV, "--judge-scope", "scoped"],
                             cwd=ROOT, capture_output=True, text=True)
        lines = [l for l in (out.stdout + out.stderr).splitlines() if HEALTH.search(l)]
        print("\n".join(l[:330] for l in lines))
        used = K.stats()["upstream_calls_today"] - before
        rec = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "seed": seed, "trajectory": name, "key": fp, "calls": used}
        with (ROOT / "logs" / "final_calls.jsonl").open("a") as f:
            f.write(json.dumps(rec) + "\n")
        print(f"  [{name}] key {fp} used {used} calls; keys now: {json.dumps(K.status())}")
        if not done(seed, cond, pay):
            print(f"STOP: {name} of seed {seed} did not produce a record (see results/final/records.errors.jsonl)")
            return 2
    print(f"seed {seed}: complete")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--plan"]:          # dry feasibility check, no calls, no key change
        print(json.dumps(plan(K.status(), need_table())))
        sys.exit(0)
    sys.exit(main(int(sys.argv[1])))
