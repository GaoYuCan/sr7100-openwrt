#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build fixed LAN recovery and optional one-time migration FITs. No flash access."""

import argparse
import gzip
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OTA = ROOT / "userspace/ota"


def initrd(entries):
    """Small deterministic newc archive including /dev/console, without mknod."""
    buf = bytearray()
    for ino, (name, mode, data) in enumerate(entries + [("TRAILER!!!", 0, b"")], 1):
        fields = (
            ino,
            mode,
            0,
            0,
            1,
            0,
            len(data),
            0,
            0,
            5 if name == "dev/console" else 0,
            1 if name == "dev/console" else 0,
            len(name) + 1,
            0,
        )
        buf.extend(("070701" + "".join(f"{x:08x}" for x in fields) + name).encode() + b"\0")
        buf.extend(bytes(-len(buf) % 4))
        buf.extend(data)
        buf.extend(bytes(-len(buf) % 4))
    return gzip.compress(bytes(buf), mtime=0)


def compile_c(work, path, cc):
    output = work / path.stem
    subprocess.run(
        [cc, "-Os", "-static", "-s", "-Wall", "-Wextra", path, "-o", output],
        check=True,
    )
    binary = output.read_bytes()
    if binary[18:20] != b"\xb7\0":
        raise ValueError("AArch64 compiler required")
    return binary


def common_files(args, work, key):
    def read(name):
        return subprocess.check_output(["unsquashfs", "-cat", args.rootfs, name])

    files = [(d, stat.S_IFDIR | 0o755, b"") for d in ("bin", "lib", "dev", "sys", "proc")]
    files.extend(
        [
            ("dev/console", stat.S_IFCHR | 0o600, b""),
            ("bin/sh", stat.S_IFLNK | 0o777, b"busybox"),
            ("lib/ld-musl-aarch64.so.1", stat.S_IFLNK | 0o777, b"libc.so"),
            (
                "bin/sr7100-plugin-ubi",
                0o100755,
                compile_c(work, ROOT / "userspace/boot/ubi-control.c", args.cc),
            ),
        ]
    )
    busybox = args.busybox.read_bytes()
    if busybox[18:20] != b"\xb7\0":
        raise ValueError("Use an ARM64 static BusyBox with udhcpd, insmod and cpio -o")
    usign = read("usr/bin/usign")
    ubox = re.search(rb"libubox\.so\.\d+", usign)[0].decode()
    for name in ("lib/libc.so", "lib/libgcc_s.so.1", "lib/" + ubox):
        files.append((name, 0o100755, read(name)))
    files.extend(
        [
            ("bin/busybox", 0o100755, busybox),
            ("bin/usign", 0o100755, usign),
            ("bin/fwtool", 0o100755, read("usr/bin/fwtool")),
            ("release.pub", 0o100644, key),
        ]
    )
    for name in ("verify.sh", "install.sh"):
        files.append((name, 0o100644, (OTA / name).read_bytes()))
    return files


def recovery_files(args, work):
    files = []
    for d in ("net", "lib/firmware", "lib/firmware/zte", "lib/firmware/zte/sr7100"):
        files.append((d, 0o40755, b""))
    for name in ("sr7100-gephy.ko", "zx279133.ko"):
        files.append(("net/" + name, 0o100644, (args.boot / "net" / name).read_bytes()))
    microcode = args.microcode.read_bytes()
    if len(microcode) != 103456:
        raise ValueError("Unexpected SR7100 PPU microcode size")
    files.extend(
        [
            ("lib/firmware/zte/sr7100/mcode_mtk7992.bin", 0o100644, microcode),
            ("init", 0o100755, (OTA / "selector-init").read_bytes()),
            ("bin/handoff", 0o100755, compile_c(work, OTA / "kexec.c", args.cc)),
            ("bin/rescue-http", 0o100755, compile_c(work, OTA / "rescue-http.c", args.web_cc)),
        ]
    )
    for name in ("select.sh", "runtime-init", "serve", "recover", "udhcpd.conf", "index.html"):
        files.append((name, 0o100755, (OTA / name).read_bytes()))
    return files


def write_fit(work, filename, entries):
    (work / "boot.cpio.gz").write_bytes(initrd(entries))
    subprocess.run(["mkimage", "-f", "boot.its", filename], cwd=work, check=True)


def make(args):
    key = args.public_key.read_bytes()
    if not re.fullmatch(rb"untrusted comment: [^\n]+\nRW[A-Za-z0-9+/]{54}\n?", key):
        raise ValueError("Expected a usign public key")
    if args.output.exists():
        raise FileExistsError(args.output)
    compat = subprocess.check_output(
        ["fdtget", args.dtb, "/soc/spi@10d0f000", "compatible"], text=True
    ).strip()
    if compat != "zte,sr7100-sfc-expanded-storage":
        raise ValueError("An installed-mode SR7100 device tree is required")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as td:
        work = Path(td)

        common = common_files(args, work, key)
        shutil.copyfile(args.dtb, work / "board.dtb")
        shutil.copyfile(args.boot / "Image.gz", work / "Image.gz")
        shutil.copyfile(ROOT / "userspace/boot/boot.its", work / "boot.its")
        write_fit(work, "recovery.itb", common + recovery_files(args, work))
        if (work / "recovery.itb").stat().st_size >= 0x5FFFE0:
            raise ValueError("Recovery FIT exceeds the boot payload budget")

        # Only the one-time TFTP image contains the full signed upgrade.
        if args.seed_image:
            seed = list(common)
            seed.extend(
                [
                    ("init", 0o100755, (OTA / "seed-init").read_bytes()),
                    ("seed", 0o100755, (OTA / "seed").read_bytes()),
                    ("firmware.bin", 0o100644, args.seed_image.read_bytes()),
                ]
            )
            write_fit(work, "migration.itb", seed)

        args.output.mkdir(mode=0o700)
        if args.seed_image:
            shutil.copyfile(work / "migration.itb", args.output / "migration.itb")
        shutil.copyfile(work / "recovery.itb", args.output / "recovery.itb")
        (args.output / "release.pub").write_bytes(key)
        print("Private RAM-test FIT only. No vendor wrapping or flash operations.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--dtb", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path, default=ROOT / "out/public/rootfs.squashfs")
    parser.add_argument("--output", type=Path, default=ROOT / "private/recovery")
    parser.add_argument(
        "--seed-image", type=Path, help="also prepare a private TFTP-only migration FIT"
    )
    parser.add_argument("--microcode", type=Path, required=True)
    parser.add_argument("--boot", type=Path, default=ROOT / "build/boot-kernel")
    parser.add_argument("--busybox", type=Path, default=Path("/bin/busybox"))
    parser.add_argument("--web-cc", default="musl-gcc")
    parser.add_argument("--cc", default="aarch64-linux-gnu-gcc")
    make(parser.parse_args())
