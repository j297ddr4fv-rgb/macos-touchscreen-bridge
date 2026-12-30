#!/bin/bash
# SPDX-FileCopyrightText: 2026 j297ddr4fv-rgb
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
set -eu
cd "$(dirname "$0")"
export SDKROOT="$(env -u SDKROOT xcrun --sdk macosx --show-sdk-path)"
export CLANG_MODULE_CACHE_PATH="${CLANG_MODULE_CACHE_PATH:-$PWD/../build/cache}"
out="${1:-../build/XPSTouch.app}"
if [[ -e "$out/Contents/embedded.provisionprofile" || -L "$out" ]]; then echo "Refusing to overwrite a signed app or a symlink." >&2; exit 2; fi
mkdir -p "$out/Contents/MacOS"
cp Info.plist "$out/Contents/Info.plist"
xcrun clang++ -arch arm64 -mmacosx-version-min=27.0 -fobjc-arc -O2 -std=c++20 -Wall -Wextra -Werror -fvisibility=hidden -Wl,-no_adhoc_codesign -framework IOUSBHost -framework IOKit -framework AppKit XPSTouch.mm -o "$out/Contents/MacOS/XPSTouch"
codesign -f -s - --timestamp=none "$out"
codesign --verify --strict "$out"
echo "Built XPS USB touch bridge. Attach requires sudo on the tested machine."
