#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Install the core persistence hooks into an OFFLINE rootfs with OpenClash."""

import argparse
import shutil
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / "userspace/openclash"


def wire_gateway(init):
    if 'procd_open_instance "sr7100-core-gateway"' in init:
        return init
    command = "exec $CLASH -d $CLASH_CONFIG -f "
    anchor = '   procd_open_instance "openclash"\n'
    if init.count(command) != 1 or init.count(anchor) != 1:
        raise ValueError("Unsupported OpenClash procd command")
    setup = """   # Keep the dashboard URL, including its WebSocket API, unchanged.
   procd_open_instance "sr7100-core-gateway"
   procd_set_param command /usr/sbin/sr7100-core-gateway "0.0.0.0:$cn_port" "$CONFIG_FILE"
   procd_set_param respawn 300 5 3
   procd_set_param stderr 1
   procd_set_param no_new_privs 1
   procd_close_instance
"""
    return init.replace(anchor, setup + anchor).replace(
        command, "exec $CLASH -d $CLASH_CONFIG -ext-ctl 127.0.0.1:19090 -f "
    )


def patch_updater(updater):
    if "# SR7100: commit" in updater:
        return updater
    anchor = '               mv_err=$(mv -f "$TMP_FILE" "$TARGET_CORE_PATH" 2>&1)'
    hook = """               # SR7100: commit to expanded Plugin before activating in RAM.
               if ! /usr/sbin/sr7100-core-store install "$TMP_FILE" > /tmp/sr7100-core-update.log 2>&1; then
                  LOG_ERROR "Core persistence or configuration validation failed; running core retained. See /tmp/sr7100-core-update.log"
                  rm -f "$TMP_FILE"
                  break
               fi

"""
    if updater.count(anchor) != 1:
        raise ValueError("Unsupported OpenClash updater")
    return updater.replace(anchor, hook + anchor)


def patch_init(init):
    if "/usr/sbin/sr7100-openclash-runtime" in init:
        return init
    anchor = "do_run_file()\n{"
    if init.count(anchor) != 1:
        raise ValueError("Unsupported OpenClash init script")
    init = init.replace(anchor, anchor + "\n   /usr/sbin/sr7100-openclash-runtime || return 1")
    return init.replace(
        '      mv "/etc/openclash/core/" "/tmp/etc/openclash"',
        '      [ -h "/etc/openclash/core" ] || mv "/etc/openclash/core/" "/tmp/etc/openclash"',
    )


def install_binary(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(0o755)


def install_gateway(root, gateway):
    dns_hook = root / "etc/openclash/custom/openclash_custom_overwrite.sh"
    preserved = dns_hook.with_name("sr7100-original-overwrite.sh")
    if dns_hook.exists() and "sr7100-dns" not in dns_hook.read_text():
        if preserved.exists():
            raise ValueError(f"Refusing to overwrite {preserved}")
        dns_hook.rename(preserved)
        preserved.chmod(0o755)
    install_binary(gateway, root / "usr/sbin/sr7100-core-gateway")
    install_binary(SOURCES / "openclash-dns", root / "usr/sbin/sr7100-dns")
    dns_hook.parent.mkdir(parents=True, exist_ok=True)
    dns_hook.write_text("""#!/bin/sh
set -e
original=/etc/openclash/custom/sr7100-original-overwrite.sh
if [ -x "$original" ]; then "$original" "$@"; fi
exec /usr/sbin/sr7100-dns "$@"
""")
    dns_hook.chmod(0o755)


def install_fallback(root, fallback):
    base = root / "usr/share/sr7100/openclash"
    install_binary(fallback, base / "core/clash_meta")
    core = root / "etc/openclash/core"
    if core.is_symlink():
        core.unlink()
    elif core.is_dir():
        (core / "clash_meta").unlink(missing_ok=True)
        core.rmdir()
    core.parent.mkdir(parents=True, exist_ok=True)
    core.symlink_to("/tmp/etc/openclash/core")

    geosite = core.parent / "GeoSite.dat"
    if geosite.is_symlink():
        geosite.unlink()
    elif geosite.is_file():
        geosite.rename(base / "GeoSite.dat")
    geosite.symlink_to("/tmp/etc/openclash/GeoSite.dat")


def install(root, fallback, gateway):
    if root == Path("/") or not (root / "etc/openwrt_release").is_file():
        raise ValueError("Expected an extracted OpenWrt rootfs, live / is forbidden")
    for binary in (fallback, gateway):
        if binary is not None and not binary.is_file():
            raise ValueError(f"Missing executable: {binary}")

    core = root / "etc/openclash/core"
    if core.exists() and not core.is_symlink():
        if not core.is_dir() or any(
            item.name != "clash_meta" or not item.is_file() for item in core.iterdir()
        ):
            raise ValueError(f"Unexpected core path or contents: {core}")

    # Validate both integration points before changing the staged rootfs.
    updater = root / "usr/share/openclash/openclash_core.sh"
    init = root / "etc/init.d/openclash"
    updater_text = patch_updater(updater.read_text())
    init_text = patch_init(init.read_text())
    if gateway:
        init_text = wire_gateway(init_text)
        install_gateway(root, gateway)

    install_fallback(root, fallback)
    for name in ("core-store", "openclash-runtime"):
        install_binary(SOURCES / name, root / "usr/sbin" / f"sr7100-{name}")
    updater.write_text(updater_text)
    init.write_text(init_text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path)
    parser.add_argument("--fallback-core", type=Path, required=True)
    parser.add_argument("--dashboard-gateway", type=Path, help="Linux arm64 gateway executable")
    args = parser.parse_args()
    try:
        install(args.rootfs.resolve(), args.fallback_core, args.dashboard_gateway)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print("Hooks installed. Set small_flash_memory=1 in the staged rootfs.")


if __name__ == "__main__":
    main()
