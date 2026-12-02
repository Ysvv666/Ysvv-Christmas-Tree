#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
python_bin="${PYTHON:-python3}"
output="${1:-"$root/../dist"}"
mkdir -p "$output"
output="$(cd "$output" && pwd)"
work="$(mktemp -d /private/tmp/christmas-template-build.XXXXXX)"
trap 'rm -rf "$work"' EXIT

xcrun swiftc -target arm64-apple-macos14.0 -O -emit-library \
    "$root/ChristmasMedia.swift" -o "$work/ChristmasMedia.dylib"
"$python_bin" -m PyInstaller --noconfirm --windowed --onedir --target-arch arm64 \
    --name ChristmasTree-Intro --osx-bundle-identifier org.christmastree.merry.template \
    --icon "$root/assets/christmas-tree.icns" \
    --add-data "$root/assets:assets" \
    --add-binary "$work/ChristmasMedia.dylib:." \
    --collect-all moderngl --collect-all glcontext \
    --workpath "$work/work" --distpath "$work/dist" --specpath "$work" \
    "$root/purple_christmas_tree_fixed_layout.py"

app="$work/dist/ChristmasTree-Intro.app"
plist="$app/Contents/Info.plist"
"$python_bin" - "$plist" <<'PYPLIST'
import plistlib
import sys
from pathlib import Path

path = Path(sys.argv[1])
with path.open("rb") as stream:
    metadata = plistlib.load(stream)
metadata.update(
    CFBundleDisplayName="圣诞快乐圣诞树",
    CFBundleShortVersionString="1.0.1",
    NSCameraUsageDescription="用于在圣诞树窗口显示你的摄像头画面。摄像头画面在本机处理。",
    NSScreenCaptureUsageDescription="用于在录制圣诞树窗口时获取 Mac 播放的声音。录像保存在本机。",
    NSAudioCaptureUsageDescription="用于把 Mac 播放的声音保存到圣诞树录像中。",
    NSHighResolutionCapable=True,
    LSMinimumSystemVersion="14.0",
)
with path.open("wb") as stream:
    plistlib.dump(metadata, stream)
PYPLIST
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
test ! -e "$output/ChristmasTree-Intro.app" || {
    printf '输出目录已有 ChristmasTree-Intro.app，请指定另一个输出目录。\n' >&2
    exit 1
}
ditto "$app" "$output/ChristmasTree-Intro.app"
