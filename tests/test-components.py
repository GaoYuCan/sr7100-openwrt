#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise publication checks with a synthetic rootfs, never private inputs."""

import gzip
import subprocess
import tempfile
import unittest
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[1]
collect = run_path(str(ROOT / "tools/collect-openwrt.py"))["collect"]


class ComponentsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.tree = root / "openwrt"
        self.out = root / "out"
        self.dest = self.tree / "bin/targets/zx279133/generic"
        self.fs = root / "fs"
        kernel = (
            self.tree
            / "build_dir/target-aarch64_generic_musl/linux-zx279133_generic/linux-6.12.test"
        )
        for path in (self.dest, kernel, self.fs):
            path.mkdir(parents=True)
        self.config = kernel / ".config"
        self.config.write_bytes((ROOT / "openwrt/target/linux/zx279133/config-6.12").read_bytes())
        image = self.dest / "openwrt-zte_sr7100-Image.gz"
        image.write_bytes(gzip.compress(bytes(56) + b"ARM\x64" + bytes(4)))
        packages = (
            "luci-base uhttpd uhttpd-mod-ubus firewall4 dnsmasq-full kmod-sr7100-ethernet "
            "kmod-mt7996e kmod-mt7992-firmware kmod-tun kmod-nft-tproxy kmod-nft-socket "
            "kmod-inet-diag luci-compat"
        )
        manifest = self.dest / "openwrt.manifest"
        manifest.write_text("".join(f"{name} - 1\n" for name in packages.split()))
        for name in (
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
        ):
            (self.fs / name).touch()

    def pack(self):
        squash = self.dest / "openwrt-zte_sr7100-squashfs-rootfs.bin"
        subprocess.run(
            ["mksquashfs", self.fs, squash, "-noappend", "-processors", "1"],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    def expect_rejection(self, message):
        self.pack()
        with self.assertRaisesRegex(ValueError, message):
            collect(self.tree, self.out)
        self.assertFalse((self.out / "public").exists())

    def test_private_files(self):
        for name in ("mcode_mtk7992.bin", "mt7992-eeprom.bin"):
            with self.subTest(name=name):
                path = self.fs / name
                path.touch()
                self.expect_rejection("private inputs")
                path.unlink()

    def test_ambiguous_kernel(self):
        (self.dest / "another-zte_sr7100-Image.gz").touch()
        self.expect_rejection("exactly one")

    def test_required_kernel_options(self):
        original = self.config.read_text()
        for key in ("MTD_BLOCK_RO", "CPU_LITTLE_ENDIAN"):
            with self.subTest(key=key):
                self.config.write_text(original.replace(f"CONFIG_{key}=y", ""))
                self.expect_rejection(key)

    def test_public_files_and_checksums(self):
        (self.dest / "unrelated.bin").touch()
        self.pack()
        collect(self.tree, self.out)
        public = self.out / "public"
        self.assertEqual(
            {p.name for p in public.iterdir()},
            {
                "Image.gz",
                "rootfs.squashfs",
                "kernel.config",
                "packages.manifest",
                "sources.lock.json",
                "sr7100.config",
                "README.txt",
                "SHA256SUMS",
            },
        )
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=public, check=True)


if __name__ == "__main__":
    unittest.main()
