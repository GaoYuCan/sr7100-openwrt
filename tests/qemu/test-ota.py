#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the packaged OpenWrt validators, staging and boot state in an ARM64 VM."""

import argparse
import re
import subprocess
from pathlib import Path

from guest import OTA, ROOT, boot, initrd

HERE = Path(__file__).resolve().parent


def build_guest(components, firmware, public):
    def read(path):
        return subprocess.check_output(["unsquashfs", "-cat", components / "rootfs.squashfs", path])

    entries = [(d, 0o40755, b"") for d in ("bin", "lib", "dev", "sys", "proc")]
    entries += [
        ("bin/sh", 0o120777, b"busybox"),
        ("lib/ld-musl-aarch64.so.1", 0o120777, b"libc.so"),
        ("dev/console", 0o20600, b""),
        ("firmware.bin", 0o100644, firmware.read_bytes()),
        ("release.pub", 0o100644, public.read_bytes()),
        ("test", 0o100755, (HERE / "ota-virt-test").read_bytes()),
    ]
    for name in ("seed", "verify.sh", "select.sh", "install.sh"):
        entries.append((name, 0o100755, (OTA / name).read_bytes()))
    ubox = re.search(rb"libubox\.so\.\d+", read("usr/bin/usign"))[0].decode()
    for name in (
        "bin/busybox",
        "usr/bin/usign",
        "usr/bin/fwtool",
        "lib/libc.so",
        "lib/libgcc_s.so.1",
        "lib/" + ubox,
    ):
        entries.append((name.removeprefix("usr/"), 0o100755, read(name)))
    runtime = (OTA / "runtime-init").read_text()
    suffix = runtime[runtime.index("base=/overlay/") :].replace(
        "/newroot /sbin/init", "/newroot /test"
    )
    script = (HERE / "ota-virt-init").read_text() + suffix
    return initrd(entries + [("init", 0o100755, script.encode())])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("firmware", type=Path)
    parser.add_argument("public_key", type=Path)
    parser.add_argument("--components", type=Path, default=ROOT / "out/public")
    args = parser.parse_args()
    payload = build_guest(args.components, args.firmware, args.public_key)
    boot(args.components / "Image.gz", payload, "SR7100-OTA-PASSED")
    print("ARM64 upgrade, configuration retention and recovery flags passed")


if __name__ == "__main__":
    main()
