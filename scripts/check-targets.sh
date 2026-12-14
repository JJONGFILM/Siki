#!/usr/bin/env bash
# Read NUL-separated paths, including both sides of renames (git diff --no-renames).
set -euo pipefail
server=false android=false macos=false
while IFS= read -r -d '' path; do
  case "$path" in
    server/*|benchmarks/*|docker-compose.yml|.env.example) server=true ;;
    clients/android/*|scripts/publish-android.sh) android=true ;;
    clients/macos/*|scripts/build-macos-app.sh) macos=true ;;
    scripts/build-duet-bridge.sh) server=true; macos=true ;;
    docs/*.md|README.md|LICENSE|NOTICE|AGENTS.md|CLAUDE.md) ;;
    *) server=true; android=true; macos=true ;;
  esac
done
printf 'server=%s\nandroid=%s\nmacos=%s\n' "$server" "$android" "$macos"
