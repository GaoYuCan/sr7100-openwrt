#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cc -O2 -Wall -Wextra -I "$root/openwrt/target/linux/zx279133/files/drivers/spi" \
    "$root/tests/test-bounded-policy.c" -o "$work/nand"

cc -O2 -Wall -Wextra -I "$root/openwrt/package/kernel/sr7100-ethernet/src" \
    "$root/tests/test-port-policy.c" -o "$work/ports"

"$work/nand"
"$work/ports"

python3 "$root/tests/test-core-store.py"
python3 "$root/tests/test-dts.py"
python3 "$root/tests/test-components.py"
echo 'Offline policy and persistence tests passed; no router was contacted'
