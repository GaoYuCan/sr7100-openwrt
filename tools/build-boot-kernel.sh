#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Fixed rescue Linux. Load the LAN modules only on the recovery path.
set -eu
root=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
kernel=$root/build/linux
output=$root/build/boot-kernel
export ARCH=arm64 CROSS_COMPILE=${CROSS_COMPILE:-aarch64-linux-gnu-}
test -f "$kernel/Makefile" || python3 "$root/tools/prepare-openwrt.py" --boot-kernel
mkdir -p "$output"
cp "$root/configs/boot-kernel.config" "$output/.config"
make -C "$kernel" O="$output" olddefconfig
for key in MODULES PHYLINK PHYLIB PTP_1588_CLOCK MDIO_ZX279133 FW_LOADER \
    PAGE_POOL CPU_LITTLE_ENDIAN KEXEC_CORE KEXEC_FILE HOTPLUG_CPU MTD_BLOCK_RO MTD_SPI_NAND \
    MTD_UBI UBIFS_FS SPI_MEM DEVTMPFS TMPFS BLK_DEV_INITRD RD_GZIP; do
    grep -Fxq "CONFIG_$key=y" "$output/.config" || {
        echo "Missing $key" >&2
        exit 1
    }
done
if grep -Eq '^CONFIG_(PCI|KEXEC_SIG_FORCE)=y' "$output/.config"; then
    echo "Rescue kernel requires PCI and KEXEC_SIG_FORCE disabled" >&2
    exit 1
fi
make -C "$kernel" O="$output" -j"${JOBS:-6}" Image modules
mkdir -p "$output/net"
drivers=$root/openwrt/package/kernel/sr7100-ethernet/src
cp "$drivers/Makefile" "$drivers"/*.c "$drivers"/*.h "$output/net/"
make -C "$kernel" O="$output" M="$output/net" CONFIG_ZTE_ZX279133_ETH=m -j"${JOBS:-6}" modules
"${CROSS_COMPILE}strip" --strip-debug "$output/net/"*.ko
gzip -9n -c "$output/arch/arm64/boot/Image" >"$output/Image.gz"
