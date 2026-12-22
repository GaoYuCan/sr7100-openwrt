#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Boot both ARM64 kernels. Pass a simulated Plugin across the VM's kexec."""

import argparse
import gzip
import re
import tarfile
from pathlib import Path

from guest import BOARD_UART, OTA, VIRT_UART, boot, initrd


def rescue_init(kernel):
    # Patch the uncompressed kernel in the guest after verifying the original bundle.
    patch = "\n".join(
        f"    printf '%s' '{VIRT_UART.decode()}' | $b dd of=/ram/Image bs=1 seek={match.start()} conv=notrunc"
        for match in re.finditer(re.escape(BOARD_UART), gzip.decompress(kernel))
    )
    script = (OTA / "selector-init").read_text()
    script = script[: script.index("if /bin/sr7100-plugin-ubi attach")]
    script = script.replace(
        "    /bin/handoff",
        patch
        + """
    # Pass only the simulated backing store along in the VM's initrd.
    printf '%s\\n' root | $b cpio -o -H newc >> /ram/runtime.cpio
    /bin/handoff""",
    )
    return (
        script
        + """
set -ex
$b mount -t tmpfs tmpfs /overlay
mkdir -p "$base/system"
cp /CONTROL /CONTROL.sig /kernel /root "$base/system/"
cp /release.pub "$base/"
handoff
exit 1
"""
    )


def runtime_init():
    script = (OTA / "runtime-init").read_text()
    return (
        script[: script.index('[ "$("$BB" cat /sys/class/mtd')]
        + """
set -ex
$BB mount -t tmpfs tmpfs /rom
$BB mount -t tmpfs tmpfs /overlay
$BB mkdir -p /rom/etc/init.d /rom/lib/firmware/zte/sr7100 /overlay/upper/etc/config /overlay/work
$BB mkdir -p /overlay/sr7100-ota/system
$BB touch /overlay/sr7100-ota/booting
$BB cp /root /overlay/sr7100-ota/system/root
echo 'root:!:0:0:99999:7:::' >/rom/etc/shadow
echo test >/rom/etc/init.d/openclash
$BB chmod +x /rom/etc/init.d/openclash
echo test >/rom/lib/firmware/zte/sr7100/mcode_mtk7992.bin
echo kept >/overlay/upper/etc/config/network
echo kept >/overlay/upper/etc/config/openclash
$BB cat > /overlay/upper/verify <<'END'
#!/bin/sh
set -e
[ "$(cat /etc/config/network)" = kept ]
[ "$(cat /etc/config/openclash)" = kept ]
test -x /usr/sbin/sr7100-upgrade
uname -r
echo SR7100-HANDOFF-PASSED
poweroff -f
END
$BB chmod +x /overlay/upper/verify
"""
        + script[script.index("base=/overlay/") :].replace(
            "/newroot /sbin/init", "/newroot /verify"
        )
    )


def handoff_payload(bundle):
    with tarfile.open(bundle) as tar:
        files = {
            name: tar.extractfile("sysupgrade-sr7100/" + name).read()
            for name in ("CONTROL", "CONTROL.sig", "root", "kernel")
        }
    entries = [(name, 0o100644, data) for name, data in files.items()]
    entries.append(("init", 0o100755, rescue_init(files["kernel"]).encode()))
    entries.append(("runtime-init", 0o100755, runtime_init().encode()))
    return initrd(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("ramdisk", type=Path)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    payload = args.ramdisk.read_bytes() + handoff_payload(args.bundle)
    boot(args.kernel, payload, "SR7100-HANDOFF-PASSED", timeout=60)
    print("ARM64 kernel handoff, loop mount and switch_root passed")


if __name__ == "__main__":
    main()
