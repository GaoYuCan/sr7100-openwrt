#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile a private SR7100 device tree with this board's calibration data."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DTS = ROOT / "openwrt/target/linux/zx279133/dts"
MAC_PROPERTY = "local-mac-address = [02 71 00 00 00 01];"
MT7992_ID = bytes.fromhex("92 79")
EEPROM_SIZE = 7680


def parse_mac(value):
    if not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        raise argparse.ArgumentTypeError("expected a MAC address such as 02:00:00:00:00:01")
    mac = bytes.fromhex(value.replace(":", ""))
    if mac[0] & 1 or not any(mac):
        raise argparse.ArgumentTypeError("expected a nonzero unicast MAC")
    return mac


def compile_board(mode, mac, eeprom, output):
    source = (DTS / "sr7100-ram.dts").read_text()
    if source.count(MAC_PROPERTY) != 1:
        raise ValueError("Expected one MAC placeholder in sr7100-ram.dts")
    source = source.replace(MAC_PROPERTY, f"local-mac-address = [{mac.hex(' ')}];")

    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        work = Path(directory)
        (work / "mt7992-eeprom.bin").write_bytes(eeprom)
        (work / "sr7100-ram.dts").write_text(source)
        if mode == "installed":
            (work / "sr7100-installed.dts").write_bytes((DTS / "sr7100-installed.dts").read_bytes())

        preprocessed = subprocess.check_output(
            [
                "cpp",
                "-I",
                DTS,
                "-I",
                DTS.parent / "files/include",
                "-P",
                "-nostdinc",
                "-undef",
                "-x",
                "assembler-with-cpp",
                f"sr7100-{mode}.dts",
            ],
            cwd=work,
        )
        dtb = work / "board.dtb"
        subprocess.run(
            ["dtc", "-I", "dts", "-O", "dtb", "-o", dtb, "-"],
            cwd=work,
            input=preprocessed,
            check=True,
        )
        dtb.chmod(0o600)
        dtb.replace(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eeprom", type=Path, required=True)
    parser.add_argument("--mac", type=parse_mac, required=True)
    parser.add_argument("--mode", choices=["ram", "installed"], default="ram")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    data = args.eeprom.read_bytes()
    if len(data) != EEPROM_SIZE or not data.startswith(MT7992_ID):
        parser.error("expected a 7680-byte MT7992 EEPROM from this board")
    output = args.output or ROOT / "out" / f"sr7100-{args.mode}.dtb"
    compile_board(args.mode, args.mac, data, output.absolute())
    print(f"Built private DTB containing board calibration: {output}")


if __name__ == "__main__":
    main()
