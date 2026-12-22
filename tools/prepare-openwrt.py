#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Assemble an isolated OpenWrt source tree. Never read a device or private/."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LOCK = json.loads((ROOT / "sources.lock.json").read_text())
RELEASE = LOCK["release"]
BUILD = ROOT / "build"


ARCHIVES = {Path(item["path"]).name: item for item in LOCK["files"]}


def verify(path, entry):
    with path.open("rb") as archive:
        digest = hashlib.sha256()
        for chunk in iter(lambda: archive.read(1024 * 1024), b""):
            digest.update(chunk)
    if path.stat().st_size != entry["size"] or digest.hexdigest() != entry["sha256"]:
        raise ValueError(f"Source hash or size mismatch: {path.name}")


def unpack(name, dest):
    if name not in ARCHIVES:
        raise ValueError(f"Unpinned source: {name}")
    entry = ARCHIVES[name]
    archive = ROOT / "downloads" / name
    archive.parent.mkdir(exist_ok=True)
    if archive.exists():
        verify(archive, entry)
    else:
        with tempfile.TemporaryDirectory(dir=archive.parent) as work:
            temp = Path(work) / name
            urllib.request.urlretrieve(entry["url"], temp)
            verify(temp, entry)
            temp.replace(archive)
    dest.mkdir()
    subprocess.run(["tar", "-xf", archive, "--strip-components=1", "-C", dest], check=True)


def install_ota(tree):
    src = ROOT / "userspace/ota"
    dest = tree / "files"
    dest.mkdir()
    for name, target, mode in [
        ("install.sh", "usr/lib/sr7100/install.sh", 0o644),
        ("verify.sh", "usr/lib/sr7100/verify.sh", 0o644),
        ("platform.sh", "lib/upgrade/platform.sh", 0o644),
        ("upgrade", "usr/sbin/sr7100-upgrade", 0o755),
        ("confirm.init", "etc/init.d/sr7100-confirm", 0o755),
        ("confirm", "usr/sbin/sr7100-confirm", 0o755),
    ]:
        path = dest / target
        path.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src / name, path)
        path.chmod(mode)
    (dest / "etc/rc.d").mkdir(exist_ok=True)
    (dest / "etc/rc.d/S99sr7100-confirm").symlink_to("../init.d/sr7100-confirm")
    # The initramfs has already constructed the complete persistent root.
    for name in [
        "lib/preinit/80_mount_root",
        "etc/modules.d/20-sr7100-wired",
        "etc/modules.d/30-sr7100-wireless",
    ]:
        path = dest / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("# Managed by the SR7100 boot environment.\n")
    for name in ["sbin/firstboot", "sbin/factoryreset", "sbin/mount_root"]:
        path = dest / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(
            '#!/bin/sh\n[ "$1" = done ] && exit 0\necho "SR7100: automatic storage reset disabled" >&2\nexit 1\n'
        )
        path.chmod(0o755)


def install_drivers(tree):
    for directory in ("target/linux/zx279133", "package/kernel/sr7100-ethernet"):
        shutil.copytree(ROOT / "openwrt" / directory, tree / directory)
    patches = tree / "package/kernel/mt76/patches"
    for patch in sorted((ROOT / "openwrt/package/kernel/mt76/patches").glob("*.patch")):
        dest = patches / patch.name
        if dest.exists():
            raise FileExistsError(dest)
        shutil.copyfile(patch, dest)


def install_feeds(tree):
    defaults = (tree / "feeds.conf.default").read_text()
    lines = []
    for name in ("packages", "luci"):
        rev = re.search(rf"^src-git {name} \S+\^([0-9a-f]{{40}})$", defaults, re.M)[1]
        filename = f"{name}-{rev[:8]}.tar.gz"
        entry = ARCHIVES.get(filename)
        if not entry or not entry["url"].endswith("/" + rev):
            raise ValueError(f"Unpinned feed: {name}")
        unpack(filename, tree / ("feed-" + name))
        lines.append(f"src-link {name} {BUILD}/openwrt/feed-{name}\n")
    (tree / "feeds.conf").write_text("".join(lines))


def prepare_boot_kernel(tree, kernel):
    # Apply the same generic patch groups as OpenWrt's include/quilt.mk.
    generic = tree / "target/linux/generic"
    board = ROOT / "openwrt" / "target/linux/zx279133"
    series = re.search(r"KERNEL_PATCHVER:=(\S+)", (board / "Makefile").read_text())[1]
    version = (generic / ("kernel-" + series)).read_text()
    suffix = re.search(r"LINUX_VERSION-\S+\s*=\s*(\.\d+)", version)[1]
    filename = f"linux-{series}{suffix}.tar.xz"
    entry = ARCHIVES.get(filename)
    if not entry or entry["sha256"] not in version:
        raise ValueError("Linux archive does not match OpenWrt kernel hash")
    unpack(filename, kernel)
    for base in (generic, board):
        shutil.copytree(base / "files", kernel, dirs_exist_ok=True, symlinks=True)
    for group in ("backport", "pending", "hack"):
        subprocess.run(
            [
                "sh",
                tree / "scripts/patch-kernel.sh",
                kernel,
                generic / f"{group}-{series}",
                "*.patch",
            ],
            check=True,
        )
    for patch in sorted((board / ("patches-" + series)).glob("*.patch")):
        subprocess.run(
            ["patch", "--batch", "--forward", "--fuzz=0", "-p1", "-d", kernel],
            input=patch.read_bytes(),
            check=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boot-kernel", action="store_true", help="prepare only the rescue kernel")
    args = parser.parse_args()
    dest = BUILD / ("linux" if args.boot_kernel else "openwrt")
    if dest.exists():
        parser.error(f"Use a clean build directory, already present: {dest}")
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as work:
        tree = Path(work) / "openwrt"
        unpack(f"openwrt-{RELEASE}.tar.gz", tree)
        version = (tree / "include/version.mk").read_text()
        if f",{RELEASE})" not in version:
            raise ValueError("OpenWrt version does not match sources.lock.json")
        if args.boot_kernel:
            kernel = Path(work) / "linux"
            prepare_boot_kernel(tree, kernel)
            kernel.rename(dest)
        else:
            install_drivers(tree)
            install_ota(tree)
            install_feeds(tree)
            tree.rename(dest)
    print(f"OpenWrt {RELEASE} sources prepared at {dest}")


if __name__ == "__main__":
    main()
