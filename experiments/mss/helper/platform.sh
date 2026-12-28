#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Specific to the XQ-FS72 .265 MSS v1.5 lab on A. No cdev open.
umask 077
export PATH=/system/bin:/system/xbin
D=/data/adb/xperia-mss-v15
H=/data/adb/service.d/92-xperia-mss-v15.sh
OLD=/data/adb/xperia-mss-v14
OLDHOOK=/data/adb/service.d/91-xperia-mss-v14.sh
P=/storage/emulated/0/Documents/XperiaModem
B=/data/adb/magisk/busybox
A=/system/bin
BOOTFILE=/proc/sys/kernel/random/boot_id
BOOTDEV=/dev/block/by-name/boot_a
NOTES=/sys/kernel/notes
CLASS=/sys/class/remoteproc
PMROOT=/proc
UPTIME=/proc/uptime
BOOTSHA=@BOOTSHA@
KID=@KID@
bb() { "$B" "$@"; }
run_sys() { exe=$1; shift; "$A/$exe" "$@"; }
pause() { bb sleep "$1" || exit 1; }
hash_ok() {
    digest=$(bb sha256sum "$1") || return 1
    [ "${digest%% *}" = "$2" ]
}
uuid_ok() {
    case "$1" in ????????-????-????-????-????????????) ;; *) return 1;; esac
    case "$1" in *[!a-f0-9-]*) return 1;; esac
    compact=$(printf '%s' "$1" | bb tr -d '-') && [ "${#compact}" = 32 ]
}
number() {
    case "$1" in ''|*[!0-9]*) return 1;; esac
    [ "${#1}" -le 9 ]
}
read_one() { IFS= read -r value < "$1"; }
bcount() {
    count=$(bb timeout 10 "$A/settings" get global boot_count) && number "$count" && [ "$count" -gt 0 ]
}
flight() {
    air=$(bb timeout 10 "$A/settings" get global airplane_mode_on) || return 1
    case "$air" in 0|1) return 0;; *) return 1;; esac
}
uptime_s() {
    read -r up junk <"$UPTIME" || return 1
    now=${up%%.*}
    number "$now"
}
same() {
    read_one "$BOOTFILE" && [ "$value" = "$bid" ] &&
    [ "$(run_sys getprop ro.product.model)" = XQ-FS72 ] &&
    [ "$(run_sys getprop ro.semc.version.sw_revision)" = 71.1.A.2.265 ] &&
    [ "$(run_sys getprop ro.boot.slot_suffix)" = _a ] &&
    [ "$(run_sys getprop sys.boot_completed)" = 1 ] &&
    power=$(run_sys getprop sys.powerctl) && [ -z "$power" ]
}
kernel_id() {
    # Require one and only one 20-byte GNU build ID note with the exact ID.
    bb od -An -v -tx1 "$NOTES" | bb tr -d '[:space:]' |
      bb awk -v id="$KID" 'BEGIN {h="040000001400000003000000474e5500"}
        {p=index($0,h); if(p && index($0,h id)==p && !index(substr($0,p+length(h)),h)) ok=1}
        END {exit !(NR==1 && ok)}'
}
select_target() {
    d=
    for nd in "$CLASS"/remoteproc*; do
        read_one "$nd/name" || return 1
        [ "$value" = 4080000.remoteproc-mss ] || continue
        [ -z "$d" ] || return 1
        d=$nd
    done
    [ -n "$d" ] || return 1
    node=${d##*/}
    number "${node#remoteproc}" || return 1
    for attr in state firmware recovery xperia_mss xperia_mss_diag xperia_mss_retry; do
        [ -f "$d/$attr" ] && [ ! -L "$d/$attr" ] || return 1
    done
}
init_target() {
    [ "$(bb id -u)" = 0 ] && same && kernel_id && hash_ok "$BOOTDEV" "$BOOTSHA" &&
        select_target && same
}
owner() {
    pid=$(run_sys pidof pm-service) || return 1
    number "$pid" && read_one "$PMROOT/$pid/comm" && [ "$value" = pm-service ] || return 1
    for fd in "$PMROOT/$pid"/fd/*; do
        if [ "$(bb readlink "$fd" 2>/dev/null)" = "/dev/$node" ]; then return 0; fi
    done
    return 1
}
measure() {
    read_one "$d/name" && [ "$value" = 4080000.remoteproc-mss ] &&
    read_one "$d/recovery" && [ "$value" = enabled ] &&
    read_one "$d/firmware" && [ "$value" = modem.mdt ] &&
    read_one "$d/state" && state=$value &&
    read_one "$d/xperia_mss" && policy=$value &&
    read_one "$d/xperia_mss_diag" && diag=$value &&
    read_one "$d/xperia_mss_retry" && retry=$value
}
quiet_running() {
    if [ "$published" = no ] && [ -d "$P" ]; then publish || :; fi
    read_one "$d/xperia_mss" && [ "$value" = "armed votes=1 crashes=$completed" ]
}
missing() { [ ! -e "$1" ] && [ ! -L "$1" ]; }
plain() { [ -f "$1" ] && [ ! -L "$1" ]; }
folder() { [ -d "$1" ] && [ ! -L "$1" ]; }
# Only a future installer can bind the lab to the verified boot package.
pins_present() {
    case "$BOOTSHA$KID" in *[!0-9a-f]*) return 1;; esac
    [ "${#BOOTSHA}" = 64 ] && [ "${#KID}" = 40 ]
}
# Never read back or execute the shared log. Public copies are best effort.
publish() {
    [ "$published" != conflict ] && number "$expected_count" &&
        folder "$P" && folder "${P%/*}" && plain "$P/.xperia-modem-v1" || return 1
    dst="$P/mss-v15-$expected_count.txt"
    if [ "$published" = no ] && ! missing "$dst"; then
        published=conflict
        return 1
    fi
    missing "$dst" || plain "$dst" || return 1
    tmp=$(bb mktemp "$P/.mss15.XXXXXX") || return 1
    if bb cat "$D/events" >"$tmp" && run_sys mv -f "$tmp" "$dst"; then
        published=yes
        return 0
    fi
    bb rm -f "$tmp"
    return 1
}
record() {
    missing "$D/events" || plain "$D/events" || return 1
    stamp=$(run_sys date '+%Y-%m-%d %H:%M:%S %z') || return 1
    printf '%s | boot=%s | %s\n' "$stamp" "$expected_count" "$1" >> "$D/events" || return 1
    publish || :
}
# Control lives under Magisk's private directory, never under shared storage.
# Keep the polling path to builtins. Repeat full checks at mutation boundaries.
enabled() {
    folder "$D" && missing "$D/cancel" && missing "$OLD" && missing "$OLDHOOK" &&
        plain "$D/enabled" && read_one "$D/enabled" && [ "$value" = "$ticket" ] &&
        folder "$D/session" && plain "$D/session/boot" &&
        read_one "$D/session/boot" && [ "$value" = "$bid" ]
}
private_ok() {
    folder "$D" && [ "$(bb stat -c '%u:%a' "$D")" = 0:700 ] &&
        plain "$D/lease" && plain "$D/enabled" &&
        [ "$(bb stat -c %s "$D/enabled")" = "$((${#ticket}+1))" ]
}
control_ok() {
    private_ok && enabled && same
}
# boot_id, crash counter and park timestamp jointly identify a request.
select_operation() {
    case "$1" in
        arm)
            [ "$completed" = 0 ] || return 1
            marker=arm.once
            op_key="$bid arm";;
        restart)
            case "$event:$completed" in 1:0|2:1|3:2) ;; *) return 1;; esac
            case "$incident" in ''|0*|*[!0-9]*) return 1;; esac
            [ "${#incident}" -le 19 ] || return 1
            marker="restart.$event.once"
            op_key="$bid restart $event $incident";;
        *) return 1;;
    esac
}
match_operation() {
    select_operation "$1" && [ "$op_key" = "$reserved_key" ] &&
        folder "$D/session/$marker" && folder "$D/inflight" &&
        plain "$D/inflight/token" && read_one "$D/inflight/token" &&
        [ "$value" = "$op_key" ]
}
reserve() {
    # Inflight survives any failure from here until complete(). In particular,
    # a kernel panic inside the vendor start cannot queue another boot attempt.
    control_ok && [ -z "$reserved_key" ] && select_operation "$1" &&
        missing "$D/inflight" && bb mkdir "$D/session/$marker" &&
        bb mkdir "$D/inflight" &&
        printf '%s\n' "$op_key" >"$D/inflight/token" && bb sync || return 1
    reserved_key=$op_key
    op_phase=reserved
    control_ok && match_operation "$1"
}
submit() {
    # Never reopen a generic state file or resend an uncertain command.
    case "$1" in
        xperia_mss)
            [ "$2" = arm-managed ] && [ "$op_phase" = reserved ] &&
                match_operation arm || return 1
            next_phase=armed;;
        xperia_mss_retry)
            match_operation restart || return 1
            if [ "$2" = "restart $event $incident" ] && [ "$op_phase" = reserved ]; then
                next_phase=started
            elif [ "$2" = "confirm $event $incident" ] && [ "$op_phase" = started ]; then
                next_phase=confirmed
            else
                return 1
            fi;;
        *) return 1;;
    esac
    text=$2
    control_ok && plain "$d/$1" && enabled || return 1
    op_phase=uncertain
    printf '%s\n' "$text" | "$A/toybox" dd bs=$((${#text}+1)) count=1 > "$d/$1" || return 1
    op_phase=$next_phase
}
complete() {
    # Caller has independently checked kernel readback. For restart this means
    # the matching confirmation after a full stable recovery observation.
    case "$1:$op_phase" in arm:armed|restart:confirmed) ;; *) return 1;; esac
    control_ok && match_operation "$1" && bb rm "$D/inflight/token" &&
        bb rmdir "$D/inflight" && bb sync && missing "$D/inflight" || return 1
    reserved_key=
    op_phase=
    enabled
}
