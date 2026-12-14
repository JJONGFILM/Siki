#!/usr/bin/env bash
# Source before publishing, or run: bash scripts/with-device-lock.sh <command> ...
set -euo pipefail

mkdir -p "$HOME/.local/state/siki"
# Keep the open file description in this shell until the whole operation exits.
# The OS releases it on exit, including after an interrupted deployment.
exec 9>>"$HOME/.local/state/siki/device.lock"
python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX)'

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  : "${1:?Provide a device command to run under the lock}"
  "$@"
fi
