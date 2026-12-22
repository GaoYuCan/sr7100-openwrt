# SPDX-License-Identifier: GPL-2.0-only
# Called in a separate process with set -eu. All archive data stays in RAM
# until usign and both payload digests have been checked.
die() { echo "SR7100: $*" >&2; exit 1; }

check_storage() {
    [ "$p" = /overlay ] || [ "$p" = /mnt/plugin ] || die "wrong mount point"
    grep -Eq "^ubi0(:rootfs_data|_0) $p ubifs rw," /proc/mounts || die "Plugin not mounted"
    [ "$(cat /sys/class/mtd/mtd3/name)" = Plugin ] &&
    [ "$(cat /sys/class/mtd/mtd3/size)" = 76808192 ] &&
    [ "$(cat /sys/class/ubi/ubi0/mtd_num)" = 3 ] || die "unexpected storage"
    [ "$(cat "$p/.sr7100-layout")" = sr7100-plugin-expanded-v2 ] || die "incompatible layout"
    [ ! -e "$p/.reset-request" ] && [ -d "$p/work" ] && [ -d "$p/upper" ] || die "configuration unavailable"
    base=$p/sr7100-ota
    [ ! -L "$base" ] && [ ! -L "$base/system" ] || die "unexpected symlink"
    for f in 0 1 active trying pending; do
        [ ! -e "$base/$f" ] || die "legacy two-slot layout"
    done
}

check_package() {
    [ -f "$image" ] && [ ! -L "$image" ] || die "invalid image"
    size=$(wc -c < "$image")
    [ "$size" -gt 0 ] && [ "$size" -le 20971520 ] || die "image size"
    tmp=$(mktemp -d /tmp/sr7100-upgrade.XXXXXX)
    trap 'rm -rf "$tmp"' EXIT
    fwtool -q -i "$tmp/meta" "$image" || die "missing metadata"
    [ "$(dd if="$image" bs=1 count=25 2>/dev/null)" = sysupgrade-sr7100/CONTROL ] || die "invalid prefix"
    list=$(tar -tf "$image") || die "invalid archive"
    [ "$list" = "$(printf 'sysupgrade-sr7100/%s\n' CONTROL CONTROL.sig kernel root)" ] || die "unexpected members"
    for f in CONTROL CONTROL.sig kernel root; do
        tar -xOf "$image" "sysupgrade-sr7100/$f" > "$tmp/$f" || die "failed to read $f"
    done
    sr_verify "$tmp" "$pub" || die "signature, format or digest mismatch"
    avail=$(df -k "$p" | awk 'END{print $4}')
    old=0
    # A power cut during cp can strand the new root in its temporary name.
    # Include exactly those files that replace_system will reclaim.
    for f in kernel root .kernel.new .root.new; do
        if [ -f "$base/system/$f" ] && [ ! -L "$base/system/$f" ]; then
            old=$((old + $(du -k "$base/system/$f" | awk '{print $1}')))
        fi
    done
    required=$(((size+1023)/1024 + 4096))
    [ $((avail + old)) -ge "$required" ] || die "insufficient Plugin space"
}

replace_system() {
    # The only operating copy in Plugin may now be removed. The running loop
    # device uses a private tmpfs copy. The fixed rescue kernel uses neither.
    mkdir -p "$base/system"
    mkdir /tmp/sr7100-writing || die "upgrade already running"
    trap 'rm -rf "$tmp"; rmdir /tmp/sr7100-writing' EXIT
    [ ! -L "$base/incomplete" ] || die "invalid marker"
    touch "$base/incomplete"
    sync
    for f in CONTROL CONTROL.sig kernel root; do
        rm -f "$base/system/$f" "$base/system/.$f.new"
    done
    sync
    [ "$(df -k "$p" | awk 'END{print $4}')" -ge "$required" ] || die "insufficient space after reclaim"
    for f in kernel root CONTROL.sig CONTROL; do
        cp "$tmp/$f" "$base/system/.$f.new"
        mv "$base/system/.$f.new" "$base/system/$f"
    done
    if [ "$pub" != "$base/release.pub" ]; then
        rm -f "$base/release.pub.new"
        cp "$pub" "$base/release.pub.new"
        mv -f "$base/release.pub.new" "$base/release.pub"
    fi
    sync
    sr_verify "$base/system" "$base/release.pub" || die "readback failed"
    rm -f "$base/booting" "$base/rescue"
    sync
    rm -f "$base/incomplete"
    sync
}
