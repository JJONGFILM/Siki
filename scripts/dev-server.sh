#!/usr/bin/env bash
# Use a checkout-local sandbox and let the OS reserve a free port at bind time.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd -P)
umask 077
mkdir -p "$root/build/siki-dev"
cd "$root/build/siki-dev"

# Settings reads .env from the working directory. Don't inherit live credentials,
# data paths, cloud integrations or an active virtualenv from the parent shell.
exec env -i HOME="$HOME" PATH="$PATH" \
  SIKI_DATA_DIR="$PWD/data" SIKI_HOST=127.0.0.1 \
  SIKI_STT_BACKEND=mock SIKI_SPEAKER_BACKEND=spectral \
  SIKI_ANALYSIS_MODE=passthrough SIKI_PROACTIVE_AUTO_RUN=false \
  uv run --project "$root/server" --locked --python 3.12 --extra stt-local \
  uvicorn siki.main:app --host 127.0.0.1 --port 0
