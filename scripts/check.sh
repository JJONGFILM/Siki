#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

case ${1:-} in
  server)
    cd server
    uv run --locked --python 3.12 --extra dev --extra stt-local pytest -q
    ;;
  android)
    cd clients/android
    export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home}"
    export ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
    ./gradlew --no-daemon testDebugUnitTest assembleDebug
    ;;
  macos)
    cd clients/macos
    swift run SikiDesktopSelfTest
    swift build -c release
    ;;
  *) echo 'Usage: bash scripts/check.sh server|android|macos' >&2; exit 2 ;;
esac
