# SPDX-License-Identifier: GPL-2.0-only
# Record every handoff. Power loss or failure before health confirmation
# leaves the next boot in fixed LAN recovery.
begin_boot() {
    [ -d "$base/system" ] && [ ! -L "$base/system" ] || return 1
    for marker in incomplete booting rescue; do
        [ ! -e "$base/$marker" ] && [ ! -L "$base/$marker" ] || return 1
    done
    sr_verify "$base/system" /release.pub || return 1
    cmp /release.pub "$base/release.pub" || return 1
    touch "$base/booting" && sync
}
