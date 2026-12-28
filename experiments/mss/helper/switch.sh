# SPDX-License-Identifier: GPL-2.0-only
# Functions for a later, separately bound controller. No dispatch or provisioning.
# Pausing can request that a running worker stop. Neither operation changes
# modem policy, clears session history or removes an in-flight record.
switch_valid() {
    pins_present && [ "$(bb id -u)" = 0 ] && folder "$D" &&
        plain "$D/enabled" && read_one "$D/enabled" || return 1
    ticket=$value
    expected_sub=${ticket#v1.5 }
    case "$expected_sub" in 0*) return 1;; esac
    number "$expected_sub" && [ "$ticket" = "v1.5 $expected_sub" ] && private_ok
}
switch_off() {
    switch_valid || return 1
    if missing "$D/cancel"; then bb mkdir "$D/cancel" || return 1; fi
    folder "$D/cancel" && bb sync
}
switch_on() (
    switch_valid && folder "$D/cancel" || exit 1
    exec 9>>"$D/lease"
    "$A/flock" -n 1 1>&9 || exit 1
    missing "$D/inflight" && missing "$OLD" && missing "$OLDHOOK" &&
        read_one "$BOOTFILE" && uuid_ok "$value" || exit 1
    bid=$value
    init_target && switch_valid && folder "$D/cancel" &&
        bb rmdir "$D/cancel" && bb sync
)
