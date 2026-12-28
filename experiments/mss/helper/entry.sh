# SPDX-License-Identifier: GPL-2.0-only
# The exclusive lease spans the whole worker lifetime. Never reclaim an
# interrupted operation. Only a future management action can clear that lock.
claim_boot() {
    missing "$D/inflight" || return 1
    if ! missing "$D/session"; then
        folder "$D/session" && plain "$D/session/boot" &&
            read_one "$D/session/boot" && uuid_ok "$value" &&
            [ "$value" != "$bid" ] || return 1
        for saved in arm.once restart.1.once restart.2.once restart.3.once; do
            missing "$D/session/$saved" || bb rmdir "$D/session/$saved" || return 1
        done
        bb rm "$D/session/boot" && bb rmdir "$D/session" || return 1
    fi
    if ! missing "$D/events"; then
        plain "$D/events" || return 1
        missing "$D/previous" || plain "$D/previous" || return 1
        bb mv -f "$D/events" "$D/previous" || return 1
    fi
    bb mkdir "$D/session" && printf '%s\n' "$bid" >"$D/session/boot" &&
        bb sync && enabled
}
worker() {
    pins_present && [ "$(bb id -u)" = 0 ] &&
        folder "$D" && plain "$D/lease" && plain "$D/enabled" &&
        read_one "$D/enabled" || exit 1
    ticket=$value
    expected_sub=${ticket#v1.5 }
    number "$expected_sub" && [ "$ticket" = "v1.5 $expected_sub" ] &&
        [ "$expected_sub" -gt 0 ] && private_ok || exit 1
    case "$expected_sub" in 0*) exit 1;; esac
    exec 9>>"$D/lease"
    if ! "$A/flock" -n 1 1>&9; then
        pause 1
        "$A/flock" -n 1 1>&9 || exit 1
    fi
    missing "$D/cancel" && missing "$OLD" && missing "$OLDHOOK" &&
        private_ok && read_one "$BOOTFILE" || exit 1
    bid=$value
    uuid_ok "$bid" && claim_boot || exit 1
    published=no
    expected_count=unknown
    reserved_key=
    op_phase=
    waits=0
    until [ "$(run_sys getprop sys.boot_completed)" = 1 ]; do
        permit
        waits=$((waits+1)); [ "$waits" -lt 180 ] || stop 'boot did not complete'
        pause 5
    done
    pause 10
    permit
    bcount || stop 'boot count unavailable'
    expected_count=$count
    note 'CLAIMED persistent policy, evaluating Android readiness'
    trial
}
