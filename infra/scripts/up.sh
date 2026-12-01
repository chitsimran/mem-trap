#!/usr/bin/env bash
# Usage: infra/scripts/up.sh [OFF|ON]   (MEMOS_DIR defaults to ~/src/MemOS, pinned to 3a16e5f)
set -euo pipefail
COND="${1:-OFF}"; REPO="$(cd "$(dirname "$0")/../.." && pwd)"; MEMOS_DIR="${MEMOS_DIR:-$HOME/src/MemOS}"
mkdir -p "$REPO/logs"
if ! curl -fs localhost:8787/health >/dev/null; then
  (cd "$REPO" && nohup uv run python -m infra.llm_proxy >"$REPO/logs/proxy.out" 2>&1 &)
  sleep 3
fi
curl -fs localhost:8787/health && echo
cp "$REPO/infra/memos/env.$COND" "$MEMOS_DIR/.env"
cp "$REPO/infra/memos/docker-compose.override.yml" "$MEMOS_DIR/docker/"
(cd "$MEMOS_DIR/docker" && docker compose up -d --build --force-recreate && docker compose ps)
