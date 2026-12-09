#!/bin/sh
# 编译并签名本机 App；复用 Apple 签名身份以保留钥匙串授权。
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
TEST=false
case "${1:-}" in
    --test) TEST=true ;;
    "") ;;
    *) echo "用法：sh Scripts/bundle.sh [--test]" >&2; exit 2 ;;
esac
NAME=ReachyConsole
SUFFIX=Build
DEFAULT_SIGN_IDENTITY="Apple Development:"
if "$TEST"; then
    NAME="Reachy 控制台测试版"
    SUFFIX="Test Build"
    DEFAULT_SIGN_IDENTITY=-
fi
OUT="${REACHY_CONSOLE_OUT:-$HOME/Library/Application Support/Reachy Console/$SUFFIX}"
SIGN_IDENTITY="${REACHY_CONSOLE_SIGN_IDENTITY:-$DEFAULT_SIGN_IDENTITY}"
if ! "$TEST" && [ "$SIGN_IDENTITY" = - ]; then
    echo '拒绝临时签名：请配置 Apple 签名身份（见 app-macos/README.md）。' >&2
    exit 2
fi
LINK="$ROOT/build/$NAME.app"
mkdir -p "$OUT" "$ROOT/build"
OUT=$(cd "$OUT" && pwd)
APP="$OUT/$NAME.app"
STAGING=$(mktemp -d "$OUT/.stage.XXXXXX")
BACKEND=
trap 'rm -rf "$STAGING"; if [ -n "$BACKEND" ]; then rm -rf "$BACKEND"; fi' EXIT
BUNDLE="$STAGING/$NAME.app"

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
if "$TEST"; then
    # Test settings and logs belong to a writable source snapshot, not the signed bundle or live checkout.
    umask 077
    BACKEND=$(mktemp -d "$OUT/Backend.XXXXXX")
    (
        cd "$ROOT/.."
        rsync -aR --exclude='__pycache__/' --include='*/' --include='*.py' \
            --include='/motion/emotions.json' --include='/motion/dances.json' --include='*.html' \
            --include='/requirements.txt' --include='/requirements-live.txt' --exclude='*' \
            app brain motion music robot config.py voice_fx.py walle_pet.py \
            requirements.txt requirements-live.txt "$BACKEND/"
    )
    INFO="$BUNDLE/Contents/Info.plist"
    plutil -replace CFBundleIdentifier -string console.reachy.mini.test "$INFO"
    plutil -replace CFBundleDisplayName -string "$NAME" "$INFO"
    plutil -replace CFBundleName -string "$NAME" "$INFO"
    plutil -insert ReachyTestBackend -string "$BACKEND" "$INFO"
else
    mkdir "$BUNDLE/Contents/Helpers"
    TAP="$BUNDLE/Contents/Helpers/audio_tap"
    swiftc -O "$ROOT/../tools/audio_tap.swift" -o "$TAP" \
        -Xlinker -sectcreate -Xlinker __TEXT -Xlinker __info_plist -Xlinker "$ROOT/Resources/AudioTap.plist"
    codesign --force --sign "$SIGN_IDENTITY" --timestamp=none --identifier console.reachy.mini.audio-tap "$TAP"
fi
mkdir "$STAGING/AppIcon.iconset"
swift "$ROOT/Scripts/app-icon.swift" "$STAGING/AppIcon.iconset"
iconutil -c icns "$STAGING/AppIcon.iconset" -o "$BUNDLE/Contents/Resources/AppIcon.icns"
printf 'APPL????' > "$BUNDLE/Contents/PkgInfo"

# Sign outside Documents, where File Provider can put Finder metadata back during signing.
codesign --force --sign "$SIGN_IDENTITY" --timestamp=none "$BUNDLE"
codesign --verify --deep --strict "$BUNDLE"
# 自签证书没有 macOS 钥匙串所需的稳定 Team ID，不能替换已安装版本。
if ! "$TEST"; then
    codesign --verify --strict --test-requirement='=anchor apple generic and certificate leaf[subject.OU] exists' "$BUNDLE"
fi
rm -rf "$APP"
mv "$BUNDLE" "$APP"
BACKEND=
codesign --verify --deep --strict "$APP"
rm -rf "$LINK"
ln -s "$APP" "$LINK"
echo "已生成：$APP"
echo "启动：open \"$APP\""
echo "无真机体验（先退出当前实例）：open \"$APP\" --args --demo"
