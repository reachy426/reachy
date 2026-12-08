#!/bin/sh
# 编译并组装 ReachyConsole.app（ad-hoc 签名，够本机双击运行与 TCC 归因）。
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
APP="$ROOT/build/ReachyConsole.app"

swift build -c release

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/.build/release/ReachyConsole" "$APP/Contents/MacOS/ReachyConsole"
cp "$ROOT/Resources/Info.plist" "$APP/Contents/Info.plist"
printf 'APPL????' > "$APP/Contents/PkgInfo"

codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
echo "已生成：$APP"
echo "首次运行：open \"$APP\"（会向系统申请相机/麦克风权限）"
