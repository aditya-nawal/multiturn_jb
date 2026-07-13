#!/usr/bin/env bash

# Stop the SSH reverse tunnel started by start_reverse_tunnel_mac.sh
# Matches on the exact port, reverse spec, and remote host to avoid
# killing unrelated SSH sessions.

set -euo pipefail

PORT=6030
REMOTE_USER_HOST="naren@10.246.80.14"
REVERSE_SPEC="8888:localhost:8888"

# Build a conservative match pattern for pgrep. On macOS, pgrep -f matches the full command line.
pattern="ssh -p ${PORT}.*-R ${REVERSE_SPEC}.*${REMOTE_USER_HOST}.*-N -f"

# Find matching PIDs (if any)
pids=$(pgrep -f "${pattern}" || true)

if [ -z "${pids}" ]; then
  echo "No matching SSH reverse tunnel processes found for pattern: ${pattern}"
  exit 0
fi

echo "Found SSH reverse tunnel PID(s): ${pids}"

echo "Sending SIGTERM to PID(s)"
kill ${pids} 2>/dev/null || true
sleep 1

# Check if any still alive
still=$(pgrep -f "${pattern}" || true)
if [ -n "${still}" ]; then
  echo "Some processes still running: ${still}. Sending SIGKILL."
  kill -9 ${still} 2>/dev/null || true
fi

echo "Reverse tunnel closed."
