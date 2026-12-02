#!/usr/bin/env bash
# Cleanly stop everything MemTrap started, keeping all data (Docker volumes, proxy cache/logs, results).
# Does NOT touch Ollama or Docker Desktop (installed services of the user). Safe to run twice.
set -uo pipefail
MEMOS_DIR="${MEMOS_DIR:-$HOME/src/MemOS}"
echo "[1/4] runners and drivers"; pkill -f "memtrap.runner" 2>/dev/null; pkill -f "pilot_seed.sh" 2>/dev/null; pkill -f "memtrap.experiments" 2>/dev/null; sleep 1
if docker info >/dev/null 2>&1; then
  echo "[2/4] in-container MemOS library workers (not the API server)"
  docker exec memos-api-docker sh -c 'for d in /proc/[0-9]*; do c=$(tr "\0" " " < $d/cmdline 2>/dev/null | cut -c1-14); case "$c" in "python -u -c "*) kill ${d#/proc/};; esac; done' 2>/dev/null || true
  echo "[3/4] MemOS containers (docker compose stop: volumes and data are kept)"
  (cd "$MEMOS_DIR/docker" && docker compose stop) 2>&1 | tail -4
else
  echo "[2-3/4] docker is not running; nothing to stop"
fi
echo "[4/4] LLM proxy"; pkill -f "infra.llm_proxy" 2>/dev/null; sleep 1
echo "--- status"
pgrep -fl "infra.llm_proxy|memtrap.runner" >/dev/null && echo "WARNING: some MemTrap processes still run" || echo "no MemTrap processes running"
docker ps --format '{{.Names}} {{.Status}}' 2>/dev/null | grep -E "memos|neo4j|qdrant" || echo "no MemOS containers running"
curl -s -m 2 localhost:11434/api/tags >/dev/null && echo "ollama: still running (left alone on purpose)" || echo "ollama: not running"
