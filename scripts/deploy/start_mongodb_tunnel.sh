#!/usr/bin/env bash
# Keep an SSH tunnel to the cluster's MongoDB open (Linux equivalent of start_mongodb_tunnel.ps1).
# Only needed when the backend does not run on the head node itself.
#
#   scripts/deploy/start_mongodb_tunnel.sh --host hpc-login01.example.org --user mpplatform \
#       --key ~/.ssh/id_ed25519_mpplatform [--local-port 27018] [--mongo-host 127.0.0.1] [--mongo-port 27017]
set -uo pipefail
LOCAL_PORT=27018; MONGO_HOST=127.0.0.1; MONGO_PORT=27017; RETRY=10
HOST=""; USER_NAME=""; KEY=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST="$2"; shift ;;
    --user) USER_NAME="$2"; shift ;;
    --key) KEY="$2"; shift ;;
    --local-port) LOCAL_PORT="$2"; shift ;;
    --mongo-host) MONGO_HOST="$2"; shift ;;
    --mongo-port) MONGO_PORT="$2"; shift ;;
    --retry) RETRY="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
[[ -n "$HOST" && -n "$USER_NAME" && -n "$KEY" ]] || { echo "--host, --user and --key are required." >&2; exit 2; }
[[ -f "$KEY" ]] || { echo "Key file not found: $KEY" >&2; exit 1; }

FORWARD="127.0.0.1:${LOCAL_PORT}:${MONGO_HOST}:${MONGO_PORT}"
echo "Tunnel: localhost:$LOCAL_PORT -> $HOST -> ${MONGO_HOST}:$MONGO_PORT  (Ctrl+C to stop)"
while true; do
  started=$(date +%s)
  ssh -N -L "$FORWARD" -i "$KEY" -o BatchMode=yes -o ExitOnForwardFailure=yes \
      -o ServerAliveInterval=30 -o ServerAliveCountMax=3 "$USER_NAME@$HOST"
  code=$?
  echo "$(date -u '+%F %TZ')  tunnel closed (exit code $code after $(( $(date +%s) - started )) s), reconnecting in $RETRY s..."
  sleep "$RETRY"
done
