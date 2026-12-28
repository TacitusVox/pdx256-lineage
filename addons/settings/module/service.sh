#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Android is up. If this start used the add-on, its record is clean again.
until [ "$(getprop sys.boot_completed)" = 1 ]; do
    sleep 1
done
cd "${0%/*}" || exit
[ ! -e starting ] || rm -f starting failed
