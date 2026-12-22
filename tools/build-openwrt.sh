#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
JOBS=${JOBS:-$(nproc)}
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --configure-only ]; }; then
    echo "Usage: $0 [--configure-only]" >&2
    exit 2
fi

python3 "$root/tools/prepare-openwrt.py"
cd "$root/build/openwrt"
./scripts/feeds update -a
./scripts/feeds install luci luci-compat
cp "$root/configs/sr7100.config" .config
make defconfig
while IFS= read -r setting; do
    [ -z "$setting" ] || grep -Fxq "$setting" .config || {
        echo "OpenWrt dropped required setting: $setting" >&2
        exit 1
    }
done <"$root/configs/sr7100.config"
[ "${1:-}" != --configure-only ] || exit 0
make -j"$JOBS" download
make -j"$JOBS" world || make -j1 V=s world
python3 "$root/tools/collect-openwrt.py"
