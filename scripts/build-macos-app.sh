#!/usr/bin/env bash
# Build Siki.app (macOS menu bar app) and package a drag-to-Applications DMG installer.
# Usage: ./scripts/build-macos-app.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT_DIR/scripts/with-device-lock.sh"
MACOS_DIR="$ROOT_DIR/clients/macos"
OUT_DIR="${SIKI_DIST_DIR:-$ROOT_DIR/data/releases}"
APP_NAME="Siki"
APP_BUNDLE="$OUT_DIR/${APP_NAME}.app"
DMG_PATH="$OUT_DIR/Siki-macOS.dmg"
STAGE_DIR="$OUT_DIR/.dmg-stage"

mkdir -p "$OUT_DIR"

echo "==> Running Swift unit tests..."
(cd "$MACOS_DIR" && swift run SikiDesktopSelfTest)

echo "==> Building release binary (arm64 macOS)..."
(cd "$MACOS_DIR" && swift build -c release)
BIN_PATH="$MACOS_DIR/.build/release/SikiDesktop"

echo "==> Assembling ${APP_NAME}.app bundle..."
rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/$APP_NAME"
chmod +x "$APP_BUNDLE/Contents/MacOS/$APP_NAME"

# Bundle lightweight Siki Python server source (without .venv or runtime data) for standalone Mac installs
mkdir -p "$APP_BUNDLE/Contents/Resources/siki-server"
rsync -a \
  --exclude '.venv' \
  --exclude '.env*' \
  --exclude '__pycache__' \
  --exclude '.pytest_cache' \
  --exclude '.ruff_cache' \
  --exclude 'data' \
  "$ROOT_DIR/server/" "$APP_BUNDLE/Contents/Resources/siki-server/"

# Generate crisp Acoustic Paper .icns app icon using CoreGraphics via Swift
ICONSET_DIR="$OUT_DIR/.Siki.iconset"
rm -rf "$ICONSET_DIR"
mkdir -p "$ICONSET_DIR"
swift - "$ICONSET_DIR" << 'SWIFT'
import AppKit
import Foundation

let outDir = CommandLine.arguments[1]
let sizes: [(Int, String)] = [
    (16, "icon_16x16.png"),
    (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"),
    (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"),
    (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"),
    (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"),
    (1024, "icon_512x512@2x.png"),
]

for (px, filename) in sizes {
    let s = CGFloat(px)
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: px,
        pixelsHigh: px,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    )!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

    // Warm Paper rounded squircle background
    let inset = s * 0.06
    let bgRect = NSRect(x: inset, y: inset, width: s - inset * 2, height: s - inset * 2)
    let bgPath = NSBezierPath(roundedRect: bgRect, xRadius: s * 0.22, yRadius: s * 0.22)
    NSColor(calibratedRed: 0.961, green: 0.953, blue: 0.933, alpha: 1.0).setFill()
    bgPath.fill()

    // Subtle warm border
    NSColor(calibratedRed: 0.898, green: 0.878, blue: 0.835, alpha: 1.0).setStroke()
    bgPath.lineWidth = max(1, s * 0.015)
    bgPath.stroke()

    // Vermilion center acoustic orb
    let orbSize = s * 0.56
    let orbRect = NSRect(x: (s - orbSize) / 2, y: (s - orbSize) / 2, width: orbSize, height: orbSize)
    let orbPath = NSBezierPath(ovalIn: orbRect)
    NSColor(calibratedRed: 0.780, green: 0.243, blue: 0.114, alpha: 1.0).setFill()
    orbPath.fill()

    // 4 crisp white soundwave bars
    NSColor.white.setFill()
    let barFracs: [(CGFloat, CGFloat)] = [
        (0.37, 0.14),
        (0.455, 0.28),
        (0.545, 0.22),
        (0.63, 0.12),
    ]
    let barW = s * 0.052
    for (xFrac, hFrac) in barFracs {
        let barH = s * hFrac
        let rect = NSRect(x: s * xFrac - barW / 2, y: (s - barH) / 2, width: barW, height: barH)
        NSBezierPath(roundedRect: rect, xRadius: barW / 2, yRadius: barW / 2).fill()
    }

    NSGraphicsContext.restoreGraphicsState()
    let data = rep.representation(using: .png, properties: [:])!
    try data.write(to: URL(fileURLWithPath: "\(outDir)/\(filename)"))
}
SWIFT
iconutil -c icns "$ICONSET_DIR" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"
rm -rf "$ICONSET_DIR"

cat > "$APP_BUNDLE/Contents/Info.plist" << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>ko</string>
  <key>CFBundleExecutable</key>
  <string>Siki</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>com.siki.desktop</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Siki</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.6.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>LSUIElement</key>
  <false/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true

echo "==> Creating macOS DMG installer at $DMG_PATH..."
rm -rf "$STAGE_DIR" "$DMG_PATH"
mkdir -p "$STAGE_DIR"
cp -R "$APP_BUNDLE" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"
hdiutil create -volname "Siki Desktop" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH" >/dev/null
rm -rf "$STAGE_DIR"

echo "✅ Built: $APP_BUNDLE"
echo "✅ Built: $DMG_PATH ($(du -sh "$DMG_PATH" | awk '{print $1}'))"
