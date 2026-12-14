#!/usr/bin/env bash
# Build, test, and publish a new Siki Android APK straight to the self-hosted OTA endpoint.
# Usage: ./scripts/publish-android.sh "릴리스 노트"
set -euo pipefail

RELEASE_NOTES="${1:-Siki 최신 업데이트}"
SERVER_URL="${SIKI_SERVER_URL:-http://10.0.2.2:8765}"
LAN_URL="${SIKI_LAN_URL:-http://192.168.0.1:8765}"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT_DIR/scripts/with-device-lock.sh"
ANDROID_DIR="$ROOT_DIR/clients/android"
RELEASES_DIR="${SIKI_DATA_DIR:-$ROOT_DIR/data}/releases"

export JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home}"
export PATH="$JAVA_HOME/bin:/opt/homebrew/share/android-commandlinetools/platform-tools:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"

cd "$ANDROID_DIR"
./gradlew testDebugUnitTest assembleDebug \
  -PsikiServerUrl="$SERVER_URL" \
  -PsikiLanUrl="$LAN_URL" \
  --no-daemon

VERSION_CODE=$(grep -E 'versionCode\s*=' app/build.gradle.kts | head -n1 | tr -dc '0-9')
VERSION_NAME=$(grep -E 'versionName\s*=' app/build.gradle.kts | head -n1 | sed -E 's/.*"([^"]+)".*/\1/')
APK_SRC="$ANDROID_DIR/app/build/outputs/apk/debug/app-debug.apk"

mkdir -p "$RELEASES_DIR"
cp "$APK_SRC" "$RELEASES_DIR/siki-latest.apk"
SHA256=$(shasum -a 256 "$RELEASES_DIR/siki-latest.apk" | awk '{print $1}')

python3 - "$RELEASES_DIR/android-latest.json" "$VERSION_CODE" "$VERSION_NAME" "$SHA256" "$RELEASE_NOTES" << 'PY'
import json, sys
out_path, code, name, sha, notes = sys.argv[1:6]
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(
        {
            "version_code": int(code),
            "version_name": name,
            "sha256": sha,
            "release_notes": notes,
        },
        f,
        ensure_ascii=False,
        indent=2,
    )
PY

echo "Published Siki v${VERSION_NAME} (code=${VERSION_CODE}) to ${RELEASES_DIR}"
echo "SHA-256: ${SHA256}"
