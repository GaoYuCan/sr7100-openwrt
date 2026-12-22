#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the native build and stage only public components for Actions."""

import gzip
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def one(base, pattern):
    matches = list(base.glob(pattern))
    if len(matches) != 1 or not matches[0].is_file() or matches[0].is_symlink():
        raise ValueError(f"Expected exactly one regular file for {pattern}: {matches}")
    return matches[0]


def check_images(image, squash):
    # These are upper bounds for components. FIT, initramfs and bad blocks
    # still need separate checks before assembling a device-specific image.
    if image.stat().st_size >= 0x600000 or squash.stat().st_size > 0x2440000:
        raise ValueError("Component exceeds the SR7100 partition budget")
    if gzip.decompress(image.read_bytes())[56:60] != b"ARM\x64":
        raise ValueError("Invalid ARM64 Image")
    listing = subprocess.check_output(["unsquashfs", "-ls", squash], text=True).splitlines()
    names = {Path(path).name for path in listing}
    missing = {
        "sr7100-gephy.ko",
        "zx279133.ko",
        "mt7996e.ko",
        "mt76.ko",
        "mt7992_wm.bin",
        "uhttpd",
        "platform.sh",
        "sr7100-upgrade",
        "sr7100-confirm",
        "S99sr7100-confirm",
        "usign",
        "fwtool",
    } - names
    if missing or "mcode_mtk7992.bin" in names or "mt7992-eeprom.bin" in names:
        raise ValueError(
            f"Invalid rootfs contents, missing {sorted(missing)} or private inputs present"
        )


def check_packages(manifest):
    packages = {s.split()[0] for s in manifest.read_text().splitlines() if s.strip()}
    required = {
        "luci-base",
        "uhttpd",
        "uhttpd-mod-ubus",
        "firewall4",
        "dnsmasq-full",
        "kmod-sr7100-ethernet",
        "kmod-mt7996e",
        "kmod-mt7992-firmware",
        "kmod-tun",
        "kmod-nft-tproxy",
        "kmod-nft-socket",
        "kmod-inet-diag",
        "luci-compat",
    }
    if required - packages:
        raise ValueError(f"Missing packages: {sorted(required - packages)}")


def check_kernel(config):
    options = set(config.read_text().splitlines())
    for key in (
        "ARCH_ZX279133",
        "COMMON_CLK_ZX279133",
        "PINCTRL_ZX279133",
        "GPIO_ZX279133",
        "MDIO_ZX279133",
        "PCIE_ZX279133",
        "ZX279133_WATCHDOG",
        "SERIAL_AMBA_PL011_CONSOLE",
        "DEVTMPFS",
        "BLK_DEV_INITRD",
        "MTD_SPI_NAND",
        "MTD_BLOCK_RO",
        "MTD_UBI",
        "CPU_LITTLE_ENDIAN",
        "BLK_DEV_LOOP",
        "UBIFS_FS",
        "SQUASHFS_XZ",
        "OVERLAY_FS",
    ):
        if f"CONFIG_{key}=y" not in options:
            raise ValueError(f"Required built-in missing: {key}")


def collect(tree, out):
    target = tree / "bin/targets/zx279133/generic"
    image = one(target, "*-zte_sr7100-Image.gz")
    squash = one(target, "*-zte_sr7100-squashfs-rootfs.bin")
    manifest = one(target, "*.manifest")
    config = one(tree, "build_dir/target-*/linux-zx279133_generic/linux-[0-9]*/.config")
    check_images(image, squash)
    check_packages(manifest)
    check_kernel(config)

    out.mkdir(exist_ok=True)
    if (out / "public").exists():
        raise FileExistsError("Move the previous out/public before collecting a new build")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp) / "public"
        dest.mkdir()
        for source, name in [
            (image, "Image.gz"),
            (squash, "rootfs.squashfs"),
            (config, "kernel.config"),
            (manifest, "packages.manifest"),
            (ROOT / "sources.lock.json", "sources.lock.json"),
            (ROOT / "configs/sr7100.config", "sr7100.config"),
        ]:
            shutil.copyfile(source, dest / name)
        release = json.loads((dest / "sources.lock.json").read_text())["release"]
        (dest / "README.txt").write_text(
            f"SR7100 OpenWrt {release} build components only. Do not flash.\n"
            "Missing private DTB, PPU microcode, initramfs and vendor boot envelope.\n"
        )
        sums = [
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
            for p in sorted(dest.iterdir())
        ]
        (dest / "SHA256SUMS").write_text("".join(sums))
        dest.rename(out / "public")


if __name__ == "__main__":
    collect(ROOT / "build/openwrt", ROOT / "out")
