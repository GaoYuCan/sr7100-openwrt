#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the real core-store script on a temporary, simulated Plugin volume."""

import gzip
import hashlib
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "userspace/openclash/core-store"
SHELL = shlex.split(os.environ.get("SR7100_TEST_SHELL", "busybox sh"))

# Shell functions take precedence over built-in BusyBox applets.
STUBS = """
uci() {
    echo "$FIXTURE/config"
}

df() {
    if [ -n "$LOW_SPACE" ]; then
        echo 'fixture 1000 999 1 99% overlay'
    else
        echo 'fixture 100000 1 99999 1% overlay'
    fi
}

sync() {
    [ -n "$CUT_AFTER" ] || return 0
    count=$((count + 1))
    if [ "$count" = "$CUT_AFTER" ]; then
        kill -KILL "$$"
    fi
}
count=0
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CoreStoreTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.volume = self.root / "overlay"
        self.volume.mkdir()
        self.layout = self.volume / ".sr7100-layout"
        self.layout.write_text("sr7100-plugin-expanded-v2\n")
        self.store = self.volume / "sr7100-core"
        self.runtime = self.root / "tmp/etc/openclash/core/clash_meta"
        (self.root / "config").write_text("valid config")
        (self.root / "mounts").write_text(f"ubi0:rootfs_data {self.volume} ubifs rw,relatime 0 0\n")

        self.script = self.root / "core-store"
        source = SOURCE.read_text()
        source = source.replace("/tmp/", f"{self.root}/tmp/")
        source = source.replace("/proc/mounts", f"{self.root}/mounts")
        source = source.replace(" -d /etc/openclash", f" -d {self.root}")
        self.script.write_text(source.replace("set -eu", "set -eu\n" + STUBS, 1))
        self.current = self.make_core(1)
        self.update = self.make_core(2)
        self.invoke("install", self.current)

    def make_core(self, version):
        binary = self.root / f"core-{version}"
        binary.write_text(
            "#!/bin/sh\n"
            '[ "$1" != -t ] || [ ! -f "$FIXTURE/reject" ] || exit 1\n'
            f'echo "Mihomo test version {version}"\n'
        )
        binary.chmod(0o755)
        return binary

    def invoke(self, *args, expected=0, cut_after="", low_space=""):
        env = dict(
            os.environ,
            FIXTURE=str(self.root),
            SR7100_CORE_VOLUME=str(self.volume),
            CUT_AFTER=str(cut_after),
            LOW_SPACE=low_space,
        )
        result = subprocess.run(
            [*SHELL, self.script, *args], env=env, capture_output=True, text=True
        )
        if expected is None:
            self.assertGreater(result.returncode, 0, args)
        else:
            self.assertEqual(result.returncode, expected, (args, result.stdout, result.stderr))

    def assert_restored(self, *allowed):
        self.runtime.unlink(missing_ok=True)
        self.invoke("restore")
        current = (self.store / "current").read_text().strip()
        self.assertIn(current, [digest(core) for core in allowed])
        self.assertEqual(digest(self.runtime), current)
        self.assertEqual(list(self.store.glob("*.gz")), [self.store / f"{current}.gz"])
        self.assertFalse((self.store / "previous").exists())

    def add_legacy_archive(self):
        previous = self.make_core(0)
        key = digest(previous)
        (self.store / f"{key}.gz").write_bytes(gzip.compress(previous.read_bytes()))
        (self.store / "previous").write_text(key + "\n")

    def test_migration_and_update(self):
        self.assert_restored(self.current)
        self.add_legacy_archive()
        self.invoke("prune")
        self.assertFalse((self.store / "previous").exists())
        self.assert_restored(self.current)
        self.invoke("install", self.update)
        self.assert_restored(self.update)

    def test_invalid_config(self):
        (self.root / "reject").touch()
        self.invoke("install", self.update, expected=None)
        self.assert_restored(self.current)

    def test_insufficient_space(self):
        self.invoke("install", self.update, low_space="1", expected=None)
        self.assert_restored(self.current)

    def test_corrupt_archive_does_not_activate_legacy_core(self):
        self.add_legacy_archive()
        archive = self.store / f"{digest(self.current)}.gz"
        archive.write_bytes(archive.read_bytes()[:10])
        self.runtime.unlink(missing_ok=True)
        self.invoke("restore", expected=None)
        self.assertFalse(self.runtime.exists())
        self.invoke("prune", expected=None)
        self.assertTrue((self.store / "previous").exists())

    def test_interrupted_update(self):
        snapshot = self.root / "snapshot"
        shutil.copytree(self.store, snapshot)
        for cut in range(1, 9):
            with self.subTest(sync=cut):
                shutil.rmtree(self.store)
                shutil.copytree(snapshot, self.store)
                self.invoke("install", self.update, cut_after=cut, expected=-signal.SIGKILL)
                self.assert_restored(self.current, self.update)

    def test_unrecognized_layout(self):
        self.layout.write_text("old layout\n")
        self.invoke("install", self.update, expected=None)
        self.assertEqual((self.store / "current").read_text().strip(), digest(self.current))


if __name__ == "__main__":
    unittest.main()
