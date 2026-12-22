#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Refresh the reviewed 25.12.x baseline. Does not build, commit or deploy."""

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LOCK = ROOT / "sources.lock.json"
GITHUB = "https://codeload.github.com/openwrt"
CACHE = ROOT / "downloads"


def download(name, url, *, commit=None, digest=None):
    path = CACHE / name
    with tempfile.TemporaryDirectory(dir=CACHE) as work:
        source = path if path.exists() else Path(work) / name
        if not source.exists():
            urllib.request.urlretrieve(url, source)
        if commit:
            with tarfile.open(source) as archive:
                if archive.pax_headers.get("comment") != commit:
                    raise ValueError(f"{name}: archive does not match {commit}")
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        if digest and digest != sha:
            raise ValueError(f"{name}: OpenWrt SHA-256 mismatch")
        if source != path:
            source.rename(path)
    return dict(path="downloads/" + name, sha256=sha, size=path.stat().st_size, url=url)


def update(release):
    ref = "refs/tags/v" + release
    lines = subprocess.check_output(
        ["git", "ls-remote", "https://github.com/openwrt/openwrt.git", ref, ref + "^{}"], text=True
    )
    refs = {key: sha for sha, key in (s.split() for s in lines.splitlines())}
    commit = refs.get(ref + "^{}", refs.get(ref))
    if not commit:
        raise ValueError("Unknown OpenWrt release")
    CACHE.mkdir(exist_ok=True)
    src = download(f"openwrt-{release}.tar.gz", f"{GITHUB}/openwrt/tar.gz/{ref}", commit=commit)
    with tarfile.open(ROOT / src["path"]) as archive:

        def read(name):
            return archive.extractfile(f"openwrt-{release}/{name}").read().decode()

        feeds = read("feeds.conf.default")
        series = re.search(
            r"^KERNEL_PATCHVER:=(\S+)$",
            (ROOT / "openwrt/target/linux/zx279133/Makefile").read_text(),
            re.M,
        )[1]
        kernel = read("target/linux/generic/kernel-" + series)
    version = series + re.search(r"^LINUX_VERSION-\S+\s*=\s*(\.\d+)$", kernel, re.M)[1]
    linux_hash = re.search(
        rf"^LINUX_KERNEL_HASH-{re.escape(version)}\s*=\s*([0-9a-f]{{64}})$", kernel, re.M
    )[1]
    files = [
        src,
        download(
            f"linux-{version}.tar.xz",
            f"https://cdn.kernel.org/pub/linux/kernel/v{version.split('.')[0]}.x/linux-{version}.tar.xz",
            digest=linux_hash,
        ),
    ]
    for name in ("packages", "luci"):
        rev = re.search(rf"^src-git {name} \S+\^([0-9a-f]{{40}})$", feeds, re.M)[1]
        files.append(
            download(f"{name}-{rev[:8]}.tar.gz", f"{GITHUB}/{name}/tar.gz/{rev}", commit=rev)
        )
    lock = dict(files=files, release=release, commit=commit)
    with tempfile.TemporaryDirectory(dir=ROOT) as work:
        tmp = Path(work) / LOCK.name
        tmp.write_text(json.dumps(lock, indent=2) + "\n")
        tmp.replace(LOCK)
    print(f"OpenWrt {release} ({commit}), Linux {version}. Review sources.lock.json.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", help="25.12.x release without the v prefix")
    args = parser.parse_args()
    if not re.fullmatch(r"25\.12\.\d+", args.release):
        parser.error("Only 25.12.x releases are supported by this target")
    update(args.release)
