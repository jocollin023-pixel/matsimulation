#!/usr/bin/env bash
# Start a development MongoDB in the foreground, bound to 127.0.0.1, without authentication.
# Development only. Uses `mongod` from PATH (apt package mongodb-org) or $MONGOD.
#
#   scripts/dev/start_mongodb.sh [--root ~/.local/share/mongodb] [--port 27017]
set -euo pipefail
ROOT_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/mongodb"
PORT=27017
while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) ROOT_DIR="$2"; shift ;;
    --port) PORT="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
MONGOD="${MONGOD:-$(command -v mongod || true)}"
[[ -n "$MONGOD" ]] || { echo "mongod not found. Install mongodb-org (see README.md) or set MONGOD." >&2; exit 1; }
mkdir -p "$ROOT_DIR/data" "$ROOT_DIR/log"
echo "Starting $MONGOD on 127.0.0.1:$PORT (data: $ROOT_DIR/data). Ctrl+C to stop."
exec "$MONGOD" --dbpath "$ROOT_DIR/data" --logpath "$ROOT_DIR/log/mongod.log" --logappend \
  --bind_ip 127.0.0.1 --port "$PORT"
