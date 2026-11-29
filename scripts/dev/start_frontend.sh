#!/usr/bin/env bash
# Start the Dash frontend for local development (Linux/macOS). Equivalent of start_frontend.ps1.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
exec "$ROOT/.venv-frontend/bin/python" -m frontend.app
