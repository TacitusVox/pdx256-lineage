#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Modem recovery on this LineageOS build. The kernel starts with recovery
# "disabled" for the modem: every modem fault then restarts the whole phone.
# With "enabled" the kernel restarts the modem alone.
#
#   mss_recovery.sh status   show the setting now (changes nothing)
#   mss_recovery.sh try      switch it on until the next restart
#   mss_recovery.sh keep     switch it on at every start, as a Magisk module
#   mss_recovery.sh remove   delete that module
#
# Needs root for the shell on the phone (Magisk app, Superuser).
set -euo pipefail

ADB=${ADB:-adb}
ID=pdx256-modem-recovery
DIR=/data/adb/modules/$ID
STAGE=/data/local/tmp/$ID

# Runs on the phone, early in each start and once more when it is up.
ON_PHONE='#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# pdx256: restart the modem alone after a modem fault, not the phone.
CLASS=${PDX256_CLASS:-/sys/class/remoteproc}
LOG=${PDX256_LOG:-/dev/kmsg}
found=no
for d in "$CLASS"/remoteproc*; do
    [ -f "$d/name" ] && [ -f "$d/recovery" ] || continue
    read -r name < "$d/name" || continue
    [ "$name" = 4080000.remoteproc-mss ] || continue
    found=yes
    read -r was < "$d/recovery" || was=unreadable
    [ "$was" = enabled ] || echo enabled > "$d/recovery"
    read -r now < "$d/recovery" || now=unreadable
    echo "pdx256: modem recovery $now, was $was" > "$LOG"
done
[ "$found" = yes ] || echo "pdx256: modem recovery not set, no modem entry yet" > "$LOG"
exit 0
'

LATER='#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Once more when the phone is up, in case the modem entry came late.
exec /system/bin/sh "${0%/*}/post-fs-data.sh"
'

MODULE="id=$ID
name=pdx256 modem recovery
version=1
versionCode=1
author=pdx256
description=A modem fault restarts the modem, not the phone"

root() { "$ADB" shell "su -c '$1'"; }

need_root() {
    if ! root id 2>/dev/null | grep -q 'uid=0'; then
        echo "STOP | the shell has no root on the phone. Nothing was changed." >&2
        echo "       In the Magisk app, Superuser, allow Shell, then run this again." >&2
        exit 1
    fi
}

status() {
    need_root
    echo "Each processor the kernel manages: name, state, recovery"
    root 'for d in /sys/class/remoteproc/remoteproc*; do echo "  $(cat $d/name) | $(cat $d/state) | $(cat $d/recovery)"; done'
    if root "test -f $DIR/post-fs-data.sh" 2>/dev/null; then
        echo "Module: present"
    else
        echo "Module: absent"
    fi
    echo "Reason for the last restart: $("$ADB" shell getprop ro.boot.bootreason)"
}

try() {
    need_root
    root 'for d in /sys/class/remoteproc/remoteproc*; do [ "$(cat $d/name)" = 4080000.remoteproc-mss ] && echo enabled > $d/recovery; done; true'
    status
    echo "On until the next restart."
}

keep() {
    need_root
    local work
    work=$(mktemp -d)
    trap 'rm -rf "$work"' RETURN
    printf '%s' "$ON_PHONE" >"$work/post-fs-data.sh"
    printf '%s' "$LATER" >"$work/service.sh"
    printf '%s\n' "$MODULE" >"$work/module.prop"
    "$ADB" shell "rm -rf $STAGE && mkdir -p $STAGE"
    "$ADB" push "$work/post-fs-data.sh" "$work/service.sh" "$work/module.prop" "$STAGE/" >/dev/null
    root "mkdir -p $DIR && cp $STAGE/post-fs-data.sh $STAGE/service.sh $STAGE/module.prop $DIR/ && chmod 755 $DIR/post-fs-data.sh $DIR/service.sh && chmod 644 $DIR/module.prop"
    "$ADB" shell "rm -rf $STAGE"
    root "test -s $DIR/post-fs-data.sh && test -s $DIR/service.sh && test -s $DIR/module.prop" || {
        echo "STOP | the module was not written" >&2
        exit 1
    }
    echo "Module written to $DIR. It takes effect from the next restart."
}

remove() {
    need_root
    root "rm -rf $DIR"
    echo "Module removed. From the next restart the setting is the kernel's own again."
}

case "${1:-}" in
    status) status ;;
    try) try ;;
    keep) keep ;;
    remove) remove ;;
    *) sed -n '3,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
