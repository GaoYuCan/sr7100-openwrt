#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Boot a recovery FIT in QEMU. No host interface or physical board needed."""

import argparse
import http.client
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from guest import OTA, command, expect_boot, initrd, prepare_kernel


def build_guest():
    # Replace only physical storage, early UART and the LAN1 device. Manufacture
    # the on-disk state left by a power failure in the middle of a replacement.
    startup = (OTA / "selector-init").read_text()
    startup = (
        startup[: startup.index("if /bin/sr7100-plugin-ubi attach")]
        + r"""
set -ex
$b insmod /net/sr7100-gephy.ko
$b insmod /net/zx279133.ko
$b ip link set eth0 name lan1
$b mount -t tmpfs -o size=24m tmpfs /overlay
$b mkdir -p /overlay/upper /overlay/work "$base/system"
echo sr7100-plugin-expanded-v2 >/overlay/.sr7100-layout
echo preserved >/overlay/upper/example
# Only ~12 MiB will appear free until both files are reclaimed.
$b dd if=/dev/zero of="$base/system/kernel" bs=1M count=5
$b dd if=/dev/zero of="$base/system/.root.new" bs=1M count=7
touch "$base/incomplete"
$b mount -t tmpfs tmpfs /sys/class
$b mkdir -p /sys/class/mtd/mtd3 /sys/class/ubi/ubi0
echo Plugin >/sys/class/mtd/mtd3/name
echo 76808192 >/sys/class/mtd/mtd3/size
echo 3 >/sys/class/ubi/ubi0/mtd_num
$b mount -t tmpfs tmpfs /proc
echo 'ubi0:rootfs_data /overlay ubifs rw,relatime 0 0' >/proc/mounts
handoff && exit 1
/bin/sh /serve-test
"""
    )
    serve = (
        (OTA / "serve")
        .read_text()
        .replace(
            "        sync\n",
            """    set -ex
        [ "$(cat /overlay/upper/example)" = preserved ]
        [ ! -e /overlay/sr7100-ota/incomplete ]
        . /verify.sh
        sr_verify /overlay/sr7100-ota/system /release.pub
        echo RESCUE-WEB-PASSED
        $b poweroff -f
        sync
""",
        )
    )
    return initrd([("init", 0o100755, startup.encode()), ("serve-test", 0o100755, serve.encode())])


def check_response(port, path, expected, data=None, token=True):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=50)
    headers = {"Host": "192.168.71.1", "Content-Type": "application/octet-stream"}
    if token:
        headers["X-SR7100-Rescue"] = "1"
    try:
        conn.request("GET" if data is None else "POST", path, data, headers)
        result = conn.getresponse()
        body = result.read().decode()
        if result.status != expected:
            raise RuntimeError(f"{path}: expected {expected}, received {result.status}: {body}")
    finally:
        conn.close()


def check_dhcp(work, ramdisk, port):
    client = b"""#!/bin/sh
set -ex
b=/bin/busybox
$b mount -t devtmpfs devtmpfs /dev
$b mount -t proc proc /proc
$b mount -t sysfs sysfs /sys
$b mkdir /tmp
$b ip link set eth0 up
$b udhcpc -i eth0 -s /lease -n -q -f -t 4 -T 3
$b wget -O /tmp/page http://192.168.71.1/
$b grep -q SR7100 /tmp/page
echo LAN1-DHCP-PASSED
$b poweroff -f
"""
    lease = b"""#!/bin/sh
[ "$1" = bound ] || exit 0
case "$ip" in 192.168.71.1[01][0-9]) ;; *) exit 1 ;; esac
/bin/busybox ifconfig "$interface" "$ip" netmask "$subnet" up
"""
    (work / "client").write_bytes(
        ramdisk.read_bytes() + initrd([("init", 0o100755, client), ("lease", 0o100755, lease)])
    )
    network = f"socket,id=lan,connect=127.0.0.1:{port}"
    args = command(work / "Image", work / "client", network, mac="52:54:00:12:34:88")
    expect_boot(args, "LAN1-DHCP-PASSED", timeout=30)
    print("LAN1 DHCP lease and HTTP page passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path, help="rescue Image.gz")
    parser.add_argument("ram", type=Path, help="recovery.itb ramdisk extracted with dumpimage")
    parser.add_argument("image", type=Path, help="matching signed sysupgrade.bin")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument(
        "--dhcp", action="store_true", help="attach a second ARM64 guest as a LAN1 client"
    )
    parser.add_argument("--wrong-key-image", type=Path, help="valid v2 signed by another key")
    args = parser.parse_args()
    port = args.port
    if not port:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        image = prepare_kernel(args.kernel, work)
        extra = build_guest()
        (work / "ram").write_bytes(args.ram.read_bytes() + extra)
        log = work / "serial"
        nic = (
            "user,id=lan,restrict=on,net=192.168.71.0/24,host=192.168.71.2,"
            f"hostfwd=tcp:127.0.0.1:{port}-192.168.71.1:80"
        )
        if args.dhcp:
            nic = f"socket,id=lan,listen=127.0.0.1:{port}"
        cmd = command(image, work / "ram", nic)
        with log.open("wb") as out:
            child = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT
            )
        try:
            for _ in range(150):
                if b"LAN1 recovery available" in log.read_bytes() or child.poll() is not None:
                    break
                time.sleep(0.1)
            time.sleep(0.3)
            if args.dhcp:
                check_dhcp(work, args.ram, port)
                return
            check_response(port, "/", 200)
            check_response(port, "/retry", 403, b"", token=False)
            check_response(port, "/retry", 409, b"")
            check_response(port, "/install", 422, b"invalid")
            if args.wrong_key_image:
                check_response(port, "/install", 422, args.wrong_key_image.read_bytes())
            if args.port:
                print("LAN1 recovery page available on local port", port, flush=True)
            else:
                check_response(port, "/install", 200, args.image.read_bytes())
            code = child.wait(timeout=180 if args.port else 30)
            if code or b"RESCUE-WEB-PASSED" not in log.read_bytes().splitlines():
                raise RuntimeError("Recovery verification failed")
            print("ARM64 web recovery, signature, readback and data retention passed")
        except Exception:
            print(log.read_text(errors="replace")[-1600:])
            raise
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()


if __name__ == "__main__":
    main()
