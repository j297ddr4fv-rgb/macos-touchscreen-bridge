#!/bin/bash
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
set -eu
cd "$(dirname "$0")"
export SDKROOT="$(env -u SDKROOT xcrun --sdk macosx --show-sdk-path)"
out=../build/TouchPadProbe.app
mkdir -p "$out/Contents/MacOS"
xcrun clang -arch arm64 -mmacosx-version-min=27.0 -fobjc-arc -O2 -Wall -Werror -framework AppKit Pad.m -o "$out/Contents/MacOS/TouchPadProbe"
sed -e 's/XPSTouch/TouchPadProbe/g' -e 's|</dict>|<key>NSIsTouchNative</key><true/></dict>|' Info.plist > "$out/Contents/Info.plist"
codesign -f -s - --timestamp=none "$out" 2>/dev/null
