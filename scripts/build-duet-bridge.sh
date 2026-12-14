#!/usr/bin/env bash
set -euo pipefail

# Build Siki's native macOS Claude Duet direct bridge (.app bundle + CLI binary).
# Uses official Apple Accessibility (AXUIElement) APIs with LSUIElement=true (no Dock icon).

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$REPO_ROOT/scripts/with-device-lock.sh"
SRC="$REPO_ROOT/server/src/siki/analysis/macos/siki_duet_bridge.swift"
OUT_DIR="${SIKI_DATA_DIR:-$REPO_ROOT/data}/bin"
APP_BUNDLE="$OUT_DIR/SikiDuetBridge.app"
CLI_BIN="$OUT_DIR/siki-duet-bridge"

mkdir -p "$APP_BUNDLE/Contents/MacOS"

echo "Compiling siki_duet_bridge.swift..."
swiftc -O "$SRC" -o "$APP_BUNDLE/Contents/MacOS/SikiDuetBridge"
cp "$APP_BUNDLE/Contents/MacOS/SikiDuetBridge" "$CLI_BIN"

cat > "$APP_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key>
    <string>SikiDuetBridge</string>
    <key>CFBundleIdentifier</key>
    <string>com.siki.duetbridge</string>
    <key>CFBundleName</key>
    <string>SikiDuetBridge</string>
    <key>CFBundleDisplayName</key>
    <string>Siki Duet Bridge</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSUIElement</key>
    <true/>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true

echo "Built:"
echo "  App bundle : $APP_BUNDLE"
echo "  CLI binary : $CLI_BIN"
