#!/bin/sh
# 编译并组装 ReachyConsole.app（ad-hoc 签名，够本机双击运行与 TCC 归因）。
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
OUT="${REACHY_CONSOLE_OUT:-$HOME/Library/Application Support/Reachy Console/Build}"
APP="$OUT/ReachyConsole.app"
LINK="$ROOT/build/ReachyConsole.app"
mkdir -p "$OUT" "$ROOT/build"
STAGING=$(mktemp -d "$OUT/.stage.XXXXXX")
trap 'rm -rf "$STAGING"' EXIT
BUNDLE="$STAGING/ReachyConsole.app"

swift build -c release
BIN_DIR=$(swift build -c release --show-bin-path)
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
cp -X "$BIN_DIR/ReachyConsole" "$BUNDLE/Contents/MacOS/ReachyConsole"
cp -RX "$BIN_DIR/ReachyConsole_ReachyConsole.bundle" "$BUNDLE/Contents/Resources/"
cp -X "$ROOT/Resources/Info.plist" "$BUNDLE/Contents/Info.plist"
mkdir "$STAGING/AppIcon.iconset"
swift "$ROOT/Scripts/app-icon.swift" "$STAGING/AppIcon.iconset"
iconutil -c icns "$STAGING/AppIcon.iconset" -o "$BUNDLE/Contents/Resources/AppIcon.icns"
printf 'APPL????' > "$BUNDLE/Contents/PkgInfo"

# Sign outside Documents, where File Provider can put Finder metadata back during signing.
codesign --force --sign - "$BUNDLE"
codesign --verify --deep --strict "$BUNDLE"
rm -rf "$APP"
mv "$BUNDLE" "$APP"
codesign --verify --deep --strict "$APP"
rm -rf "$LINK"
ln -s "$APP" "$LINK"
echo "已生成：$APP"
echo "启动：open \"$APP\""
echo "无真机体验（先退出当前实例）：open \"$APP\" --args --demo"
