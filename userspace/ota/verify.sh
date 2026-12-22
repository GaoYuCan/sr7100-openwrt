# SPDX-License-Identifier: GPL-2.0-only
# Shared between the early selector and sysupgrade. Verify only fixed filenames.
sr_verify() (
    cd "$1" || exit 1
    usign -V -p "$2" -m CONTROL -x CONTROL.sig || exit 1
    {
        read -r format release kernel rest || exit 1
        [ "$format" = sr7100-single-v2 ] && [ -z "$rest" ] || exit 1
        case "$release:$kernel" in 25.12.*:6.12.*) ;; *) exit 1 ;; esac
        case "$release$kernel" in *[!0-9.]*) exit 1 ;; esac
        for name in kernel root; do
            read -r digest member rest || exit 1
            [ "$member" = "$name" ] && [ -z "$rest" ] || exit 1
            [ -s "$name" ] && [ ! -L "$name" ] || exit 1
            actual=$(sha256sum "$name") || exit 1
            [ "${actual%% *}" = "$digest" ] || exit 1
        done
        if read -r rest; then exit 1; fi
    } < CONTROL
)
