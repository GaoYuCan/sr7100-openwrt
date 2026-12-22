#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Check the compiled NAND layout using synthetic calibration."""

import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

COMPILER = Path(__file__).resolve().parents[1] / "tools/compile-dts.py"
CONTROLLER = "/soc/spi@10d0f000"
PARTITIONS = CONTROLLER + "/flash@0/partitions"
PLUGIN = 0x36C0000
LAYOUT = {
    0: 0xF80000,
    0xF80000: 0x2440000,
    0x33C0000: 0x300000,
    PLUGIN: 0x4940000,
}


class BoardTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "board.dtb"
        self.eeprom = Path(directory.name) / "eeprom.bin"
        self.eeprom.write_bytes(bytes.fromhex("92 79") + bytes(7678))

    def compile(self, mode, mac="02:00:00:00:00:ab"):
        return subprocess.run(
            [
                sys.executable,
                COMPILER,
                "--mode",
                mode,
                "--mac",
                mac,
                "--eeprom",
                self.eeprom,
                "--output",
                self.output,
            ],
            capture_output=True,
            text=True,
        )

    def get(self, *args):
        return subprocess.check_output(["fdtget", self.output, *args], text=True).strip()

    def check_board(self, mode, compatible):
        result = self.compile(mode)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertEqual(self.get(CONTROLLER, "compatible"), compatible)
        mac = self.get("-t", "bx", "/soc/ethernet@19000000", "local-mac-address")
        self.assertEqual(mac, "2 0 0 0 0 ab")
        self.assertEqual(len(self.get("-l", PARTITIONS).splitlines()), len(LAYOUT))
        for address, size in LAYOUT.items():
            node = f"{PARTITIONS}/partition@{address:x}"
            with self.subTest(node=node):
                self.assertEqual(self.get("-t", "x", node, "reg"), f"{address:x} {size:x}")
                readonly = "read-only" in self.get("-p", node).splitlines()
                self.assertEqual(readonly, mode == "ram" or address != PLUGIN)

    def test_ram_readonly(self):
        self.check_board("ram", "zte,sr7100-sfc-readonly-lab")

    def test_installed_plugin_writable(self):
        self.check_board("installed", "zte,sr7100-sfc-expanded-storage")

    def test_invalid_board_data(self):
        for mac in ("00:00:00:00:00:00", "01:00:00:00:00:00", "02:00"):
            with self.subTest(mac=mac):
                self.assertEqual(self.compile("ram", mac).returncode, 2)
        for data in (bytes(7680), bytes.fromhex("92 79")):
            self.eeprom.write_bytes(data)
            self.assertEqual(self.compile("installed").returncode, 2)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
