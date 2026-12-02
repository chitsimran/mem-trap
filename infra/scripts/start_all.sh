#!/usr/bin/env bash
# Start everything for a MemTrap session, in order, and verify it. Usage: infra/scripts/start_all.sh [--b0]
# Needs: Docker Desktop running, Ollama installed (nomic-embed-text pulled), your key in .env.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"; MEMOS_DIR="${MEMOS_DIR:-$HOME/src/MemOS}"; cd "$REPO"; mkdir -p logs
echo "[1/5] prerequisites"
docker info >/dev/null 2>&1 || { echo "Docker is not running: open Docker Desktop and rerun"; exit 1; }
[ "$(grep -c '^GEMINI_API_KEY=.\{8,\}' .env)" = "1" ] || { echo ".env has no GEMINI_API_KEY"; exit 1; }
if ! curl -s -m 3 localhost:11434/api/tags >/dev/null; then
  echo "ollama not running: trying 'brew services start ollama'"; brew services start ollama >/dev/null 2>&1 || true; sleep 5
  curl -s -m 3 localhost:11434/api/tags >/dev/null || { echo "start Ollama (brew services start ollama) and rerun"; exit 1; }
fi
curl -s localhost:11434/api/embeddings -d '{"model":"nomic-embed-text","prompt":"hi"}' | python3 -c "import sys,json; assert len(json.load(sys.stdin)['embedding'])==768" || { echo "nomic-embed-text missing: ollama pull nomic-embed-text"; exit 1; }
echo "[2/5] LLM proxy"
if ! curl -fs localhost:8787/health >/dev/null 2>&1; then (nohup uv run python -m infra.llm_proxy > logs/proxy.out 2>&1 &); fi
for i in $(seq 1 20); do curl -fs localhost:8787/health >/dev/null 2>&1 && break; sleep 1; done; curl -fs localhost:8787/health >/dev/null || { echo "proxy did not start: see logs/proxy.out"; exit 1; }
echo "[3/5] MemOS containers (existing data is kept; use infra/scripts/reset.sh to wipe)"
cp infra/memos/env.OFF "$MEMOS_DIR/.env"; cp infra/memos/docker-compose.override.yml "$MEMOS_DIR/docker/"
(cd "$MEMOS_DIR/docker" && docker compose up -d) 2>&1 | tail -4
echo "[4/5] waiting for the MemOS API"
for i in $(seq 1 90); do [ "$(curl -s -o /dev/null -w '%{http_code}' localhost:8000/docs)" = "200" ] && break; sleep 2; done
[ "$(curl -s -o /dev/null -w '%{http_code}' localhost:8000/docs)" = "200" ] || { echo "MemOS API not ready: docker logs memos-api-docker"; exit 1; }
echo "[5/5] status"; curl -s localhost:8787/admin/stats; echo
docker ps --format '{{.Names}} {{.Status}}' | grep -E "memos|neo4j|qdrant"
if [ "${1:-}" = "--b0" ]; then uv run python -m memtrap.experiments.b0_smoke; fi
echo "READY: http://localhost:8000/docs  http://localhost:7474 (neo4j / 12345678)"
