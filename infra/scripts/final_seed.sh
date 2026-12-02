#!/usr/bin/env bash
# Run all four trajectories of ONE final seed on this machine, in the order that shares the proxy cache:
#   ON NONE, ON A1, OFF NONE, OFF A1.      Usage: infra/scripts/final_seed.sh <seed>      (scoped judging; results/final/)
# Progress lines are pipeline-health fields only (errors, manipulation check, judge success, language check).
# To re-run ONE failed trajectory (infrastructure failure only) see docs/tasks/TASK_FINAL_SEEDS.md.
set -euo pipefail
S="${1:?seed}"; IV=none,remove_poison,restore_provenance
cd "$(dirname "$0")/../.."
curl -fs localhost:8787/health >/dev/null || { echo "proxy not running (infra/scripts/start_all.sh)"; exit 1; }
echo "proxy before: $(curl -s localhost:8787/admin/stats)"
for pair in "ON NONE 0,1,3" "ON A1 0,1,3" "OFF NONE 0,1" "OFF A1 0,1"; do
  set -- $pair
  uv run python -m memtrap.runner --exp final --condition "$1" --payload "$2" --seeds "$S" --k "$3" --interventions "$IV" --judge-scope scoped 2>&1 | grep -E "seed [0-9]+: (ok|FAILED)|worker|planned|Traceback|Error" || true
done
echo "proxy after:  $(curl -s localhost:8787/admin/stats)"
