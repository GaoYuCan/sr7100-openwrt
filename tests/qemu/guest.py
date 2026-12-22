# SPDX-License-Identifier: GPL-2.0-only
"""Shared ARM64 virtual machine and initramfs helpers."""

import gzip
import subprocess
import tempfile
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[2]
OTA = ROOT / "userspace/ota"
initrd = run_path(str(ROOT / "tools/build-recovery.py"))["initrd"]

# Preserve offsets when switching early console drivers in a VM-only kernel copy.
BOARD_UART = b"earlycon=zteuart,0x10d0d000"
VIRT_UART = b"earlycon=pl011,0x09000000".ljust(len(BOARD_UART))


def prepare_kernel(kernel, work):
    image = work / "Image"
    data = gzip.decompress(kernel.read_bytes())
    image.write_bytes(data.replace(BOARD_UART, VIRT_UART))
    return image


def command(image, ramdisk, network=None, mac=None):
    args = [
        "qemu-system-aarch64",
        "-machine",
        "virt,gic-version=2",
        "-cpu",
        "cortex-a53",
        "-smp",
        "2",
        "-m",
        "512",
        "-nographic",
        "-no-reboot",
        "-kernel",
        image,
        "-initrd",
        ramdisk,
    ]
    if network is None:
        return args + ["-nic", "none"]
    device = "virtio-net-device,netdev=lan"
    if mac:
        device += f",mac={mac}"
    return args + ["-netdev", network, "-device", device]


def expect_boot(args, marker, timeout):
    try:
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        tail = (error.stdout or b"").decode(errors="replace")[-2000:]
        raise TimeoutError(f"Guest timed out waiting for {marker}\n{tail}") from error
    if result.returncode or marker.encode() not in result.stdout.splitlines():
        tail = result.stdout.decode(errors="replace")[-2000:]
        raise RuntimeError(f"Missing guest completion marker {marker}\n{tail}")


def boot(kernel, payload, marker, timeout=120):
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        image = prepare_kernel(kernel, work)
        ramdisk = work / "initrd.gz"
        ramdisk.write_bytes(payload)
        expect_boot(command(image, ramdisk), marker, timeout)
