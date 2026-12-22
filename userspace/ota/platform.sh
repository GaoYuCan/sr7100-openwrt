# SPDX-License-Identifier: GPL-2.0-only
# OpenWrt 25.12 stage2 later unmounts /overlay. Commit BEFORE switch_to_ramfs.
REQUIRE_IMAGE_METADATA=1

platform_check_image() {
    [ "$#" = 1 ] && [ "${SAVE_CONFIG:-1}" = 1 ] &&
        /usr/sbin/sr7100-upgrade check "$1" || return 74
}

platform_pre_upgrade() {
    if ! /usr/sbin/sr7100-upgrade stage "$1"; then
        echo "SR7100 upgrade rejected. Rebooting. Interrupted writes enter wired recovery." >&2
        sync
        reboot -f
        exit 1
    fi
}

platform_do_upgrade() {
    # The only writer is platform_pre_upgrade. Never invoke default_do_upgrade.
    [ -f /tmp/sr7100-staged ] || {
        echo "SR7100 staging did not complete." >&2
        reboot -f
        exit 1
    }
}
