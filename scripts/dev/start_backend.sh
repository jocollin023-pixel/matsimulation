#!/usr/bin/env bash
# Start the Django REST backend for local development (Linux/macOS).
# Bash equivalent of start_backend.ps1. Checks MongoDB first; --init also creates the
# indexes and loads the default catalog (both idempotent).
#
#   scripts/dev/start_backend.sh [--init] [--port 8000] [--host 127.0.0.1]
set -euo pipefail

PORT=8000
BIND_HOST=127.0.0.1
INIT=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --init) INIT=1 ;;
    --port) PORT="$2"; shift ;;
    --host) BIND_HOST="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="$ROOT/.venv-backend/bin/python"
MANAGE="$ROOT/backend/manage.py"
[[ -x "$PYTHON" ]] || { echo "Backend virtual environment not found at $PYTHON. See README.md (Setup)." >&2; exit 1; }
cd "$ROOT"

if ! "$PYTHON" -c "import os, pymongo; pymongo.MongoClient(os.environ.get('MONGODB_URI', 'mongodb://localhost:27017'), serverSelectionTimeoutMS=3000).admin.command('ping')" 2>/dev/null; then
  echo "MongoDB is not reachable. Start it first: scripts/dev/start_mongodb.sh" >&2
  exit 1
fi

# Use the local jobflow-remote dev project unless one is configured explicitly.
# Same default as scripts/dev/setup_jobflow_remote_dev.py (LOCALAPPDATA on Windows, $HOME elsewhere).
DEV_FOLDER="$HOME/materials_platform/jfremote"
CONFIGURED=0
[[ -n "${JOBFLOW_REMOTE_PROJECT:-}" ]] && CONFIGURED=1
[[ -f "$ROOT/.env" ]] && grep -Eq '^\s*JOBFLOW_REMOTE_PROJECT\s*=\s*\S' "$ROOT/.env" && CONFIGURED=1
if [[ $CONFIGURED -eq 0 && -f "$DEV_FOLDER/mp_dev.yaml" ]]; then
  export JOBFLOW_REMOTE_PROJECT=mp_dev
  export JOBFLOW_REMOTE_PROJECTS_FOLDER="$DEV_FOLDER"
  echo "Using the development jobflow-remote project 'mp_dev'."
elif [[ $CONFIGURED -eq 0 ]]; then
  echo "Note: no jobflow-remote project configured; run scripts/dev/setup_jobflow_remote_dev.py first."
fi

if [[ $INIT -eq 1 ]]; then
  echo "Creating indexes and loading the catalog..."
  "$PYTHON" "$MANAGE" setup_indexes
  "$PYTHON" "$MANAGE" seed_catalog
fi

echo "Backend API on http://${BIND_HOST}:${PORT}/api/v1/ (health: /api/v1/health/). Ctrl+C to stop."
exec "$PYTHON" "$MANAGE" runserver "${BIND_HOST}:${PORT}"
