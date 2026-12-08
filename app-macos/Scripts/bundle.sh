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

# iCloud 冲突副本会让整个 target 重名而编译失败，进而一直跑旧二进制。
DUP=$(find Sources Tests -name "* [0-9].*" 2>/dev/null | head -5)
if [ -n "$DUP" ]; then
    echo "发现同步冲突副本，请先删除（工程会编译失败）：" >&2
    echo "$DUP" >&2
    exit 3
fi

# Swift Build can record the deployment target as the SDK, enabling legacy focus rings.
# https://github.com/swiftlang/swift-build/issues/1887
swift build --build-system native -c release
BIN_DIR=$(swift build --build-system native -c release --show-bin-path)
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
cp -X "$BIN_DIR/ReachyConsole" "$BUNDLE/Contents/MacOS/ReachyConsole"
cp -RX "$BIN_DIR/ReachyConsole_ReachyConsole.bundle" "$BUNDLE/Contents/Resources/"
cp -X "$ROOT/Resources/Info.plist" "$BUNDLE/Contents/Info.plist"
mkdir "$BUNDLE/Contents/Helpers"
TAP="$BUNDLE/Contents/Helpers/audio_tap"
swiftc -O "$ROOT/../tools/audio_tap.swift" -o "$TAP" \
    -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$ROOT/Resources/AudioTap.plist"
codesign --force --sign - --identifier console.reachy.mini.audio-tap "$TAP"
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
