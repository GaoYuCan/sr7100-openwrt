#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build a signed SR7100 Plugin upgrade from a matched OpenWrt build."""

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_components(source):
    sums = {
        name: digest
        for digest, name in (
            line.split() for line in (source / "SHA256SUMS").read_text().splitlines()
        )
    }
    for name in (
        "Image.gz",
        "rootfs.squashfs",
        "kernel.config",
        "packages.manifest",
        "sources.lock.json",
    ):
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != sums[name]:
            raise ValueError(f"Build checksum mismatch: {name}")
    release = json.loads((source / "sources.lock.json").read_text())["release"]
    kernel = re.search(
        r"^kernel - (6\.12\.\d+)~", (source / "packages.manifest").read_text(), re.M
    )[1]
    if not re.fullmatch(r"25\.12\.\d+", release):
        raise ValueError("Unsupported release")
    config = set((source / "kernel.config").read_text().splitlines())
    for opt in (
        "CPU_LITTLE_ENDIAN",
        "BLK_DEV_LOOP",
        "UBIFS_FS",
        "OVERLAY_FS",
        "SQUASHFS_XZ",
        "MTD_BLOCK_RO",
    ):
        if f"CONFIG_{opt}=y" not in config:
            raise ValueError(f"Missing built-in {opt}")
    # Do not put a v2 signature on an older two-slot system.
    for script, path in (
        ("install.sh", "usr/lib/sr7100/install.sh"),
        ("upgrade", "usr/sbin/sr7100-upgrade"),
        ("verify.sh", "usr/lib/sr7100/verify.sh"),
    ):
        bundled = subprocess.check_output(["unsquashfs", "-cat", source / "rootfs.squashfs", path])
        if bundled != (ROOT / "userspace/ota" / script).read_bytes():
            raise ValueError(f"Stale system upgrade logic: {path}")
    return release, kernel


def read_payload(source):
    files = {
        "kernel": (source / "Image.gz").read_bytes(),
        "root": (source / "rootfs.squashfs").read_bytes(),
    }
    if gzip.decompress(files["kernel"])[56:60] != b"ARM\x64" or files["root"][:4] != b"hsqs":
        raise ValueError("Invalid ARM64/SquashFS payload")
    # OpenWrt emits unpadded SquashFS. The loop driver rounds down to sectors.
    files["root"] += bytes(-len(files["root"]) % 4096)
    return files


def build(source, key, output, usign, fwtool):
    release, kernel = check_components(source)
    files = read_payload(source)
    control = f"sr7100-single-v2 {release} {kernel}\n"
    for name, data in files.items():
        control += f"{hashlib.sha256(data).hexdigest()}  {name}\n"
    metadata = dict(
        metadata_version="1.1",
        compat_version="1.0",
        supported_devices=["zte,zx279133-f35sqa", "zte,sr7100"],
        version=dict(
            dist="OpenWrt", version=release, target="zx279133/generic", board="zte_sr7100"
        ),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        work = Path(td)
        (work / "CONTROL").write_text(control)
        (work / "meta").write_text(json.dumps(metadata))
        subprocess.run(
            [usign, "-S", "-s", key.resolve(), "-m", "CONTROL", "-x", "CONTROL.sig"],
            cwd=work,
            check=True,
        )
        archive = work / "upgrade.bin"
        with tarfile.open(archive, "w", format=tarfile.USTAR_FORMAT) as tar:
            for name in ("CONTROL", "CONTROL.sig", "kernel", "root"):
                data = files[name] if name in files else (work / name).read_bytes()
                info = tarfile.TarInfo("sysupgrade-sr7100/" + name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        subprocess.run([fwtool, "-I", work / "meta", archive], check=True)
        if archive.stat().st_size > 20 * 1024 * 1024:
            raise ValueError("Package exceeds the v2 staging budget")
        archive.replace(output)
    print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--components", type=Path, default=ROOT / "out/public")
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "out/upgrade/sr7100-sysupgrade.bin")
    parser.add_argument("--usign", default="usign")
    parser.add_argument("--fwtool", default="fwtool")
    args = parser.parse_args()
    build(args.components, args.key, args.output, args.usign, args.fwtool)
