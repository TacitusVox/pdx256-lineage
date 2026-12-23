#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Bluetooth settings the system side of this LineageOS build leaves out.
#
#   bt_props.sh status   show what the phone has now (changes nothing)
#   bt_props.sh try      set them until the next restart
#   bt_props.sh keep     set them at every start, as a Magisk module
#   bt_props.sh remove   delete that module
#
# The list is the system-side list of LineageOS's own tree for Sony's
# previous platform (android_device_sony_sm8550-common, product.prop), less
# the one line that describes that platform's audio hardware.
set -euo pipefail

ADB=${ADB:-adb}
ID=pdx256-bluetooth
DIR=/data/adb/modules/$ID
STAGE=/data/local/tmp/$ID

PROPS='bluetooth.device.class_of_device=90,2,12
bluetooth.profile.a2dp.source.enabled=true
bluetooth.profile.avrcp.controller.enabled=true
bluetooth.profile.avrcp.target.enabled=true
bluetooth.profile.bas.client.enabled=true
bluetooth.profile.gatt.enabled=true
bluetooth.profile.hfp.ag.enabled=true
bluetooth.profile.hid.device.enabled=true
bluetooth.profile.hid.host.enabled=true
bluetooth.profile.map.server.enabled=true
bluetooth.profile.opp.enabled=true
bluetooth.profile.pan.nap.enabled=true
bluetooth.profile.pan.panu.enabled=true
bluetooth.profile.pbap.server.enabled=true'

MODULE="id=$ID
name=pdx256 Bluetooth settings
version=1
versionCode=1
author=pdx256
description=Phone device class and the classic Bluetooth profiles"

root() { "$ADB" shell "su -c '$1'"; }

status() {
    echo "Bluetooth settings on the phone:"
    "$ADB" shell getprop | grep -E '^\[bluetooth\.(device|profile)\.' | sort || true
    echo "Missing from the list:"
    local have line key n=0
    have=$("$ADB" shell getprop)
    while IFS= read -r line; do
        key=${line%%=*}
        if ! grep -qF "[$key]" <<<"$have"; then echo "  $key"; n=$((n + 1)); fi
    done <<<"$PROPS"
    [ "$n" -eq 0 ] && echo "  nothing"
    if root "test -f $DIR/system.prop" 2>/dev/null; then
        echo "Module: present"
    else
        echo "Module: absent"
    fi
}

try() {
    local line
    while IFS= read -r line; do
        root "setprop ${line%%=*} ${line#*=}"
    done <<<"$PROPS"
    echo "Set until the next restart. Switch Bluetooth off and on now."
}

keep() {
    local work
    work=$(mktemp -d)
    trap 'rm -rf "$work"' RETURN
    printf '%s\n' "$PROPS" >"$work/system.prop"
    printf '%s\n' "$MODULE" >"$work/module.prop"
    "$ADB" shell "rm -rf $STAGE && mkdir -p $STAGE"
    "$ADB" push "$work/system.prop" "$work/module.prop" "$STAGE/" >/dev/null
    root "mkdir -p $DIR && cp $STAGE/system.prop $STAGE/module.prop $DIR/ && chmod 644 $DIR/system.prop $DIR/module.prop"
    "$ADB" shell "rm -rf $STAGE"
    root "test -s $DIR/system.prop && test -s $DIR/module.prop" || {
        echo "STOP | the module was not written" >&2
        exit 1
    }
    echo "Module written to $DIR. It takes effect from the next restart."
}

remove() {
    root "rm -rf $DIR"
    echo "Module removed. The settings go at the next restart."
}

case "${1:-}" in
status) status ;;
try) try ;;
keep) keep ;;
remove) remove ;;
*)
    sed -n '3,8p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
    ;;
esac
