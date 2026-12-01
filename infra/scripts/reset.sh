#!/usr/bin/env bash
# FULL WIPE of all MemOS memories (all users). Asks first.
set -euo pipefail
MEMOS_DIR="${MEMOS_DIR:-$HOME/src/MemOS}"
read -r -p "Delete ALL MemOS data (neo4j + qdrant volumes)? [y/N] " a; [ "$a" = y ] || exit 1
(cd "$MEMOS_DIR/docker" && docker compose down -v && docker compose up -d)
