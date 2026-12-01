#!/usr/bin/env bash
set -euo pipefail
MEMOS_DIR="${MEMOS_DIR:-$HOME/src/MemOS}"
(cd "$MEMOS_DIR/docker" && docker compose down)
pkill -f "infra.llm_proxy" || true
