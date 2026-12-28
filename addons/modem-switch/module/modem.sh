#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# pdx256 modem switch: the program behind the add-on.
#
#   modem.sh start    early in every start: keep the modem off (Magisk runs this)
#   modem.sh watch    once the phone is up: serve the tile (Magisk runs this)
#   modem.sh on       switch the modem on until the next restart
#   modem.sh off      switch it off
#   modem.sh toggle   the other one of the two
#   modem.sh status   show the state (changes nothing)
#
# How it works. One vendor program, pm-service, starts the modem: it opens
# /dev/remoteprocN and writes "start". While that node is closed to it, it
# reports the modem as offline and carries on. After a restart of pm-service
# every program that wants the modem asks again, so opening or closing the node
# and restarting pm-service is the switch. The vendor's health monitor can start
# a modem it knows as well, through the "state" file, so that is closed too.
#
# Nothing is written to a partition, and every start begins with the modem off.
# Without this add-on (removed, switched off, or left out by Magisk's safe mode)
# the modem starts by itself again.

HERE=$(dirname "$0")
CLASS=${PDX256_CLASS:-/sys/class/remoteproc}
DEV=${PDX256_DEV:-/dev}
FLAG=${PDX256_FLAG:-/sys/kernel/qcom_rproc/shutdown_in_progress}
KLOG=${PDX256_KLOG:-/dev/kmsg}
MANAGER=${PDX256_MANAGER:-pm-service}
DMESG=${PDX256_DMESG:-dmesg}
APP=org.pdx256.modemswitch
TILE=${PDX256_TILE:-/data/user_de/0/$APP/files}
MODEM=4080000.remoteproc-mss
STEPPED_ASIDE="It switched itself off: the first start with it did not finish. Switch it on here to try again."

say() { echo "pdx256-modem: $*" 2>/dev/null >> "$KLOG"; }

# The tests shorten every wait with PDX256_PACE.
pause() { sleep "${PDX256_PACE:-$1}"; }

# One at a time: the tile, the Action button, a root shell and the watcher can
# all ask in the same moment.
alone() (
    flock 9
    "$@"
) 9> "$HERE/lock"

find_modem() {
    for d in "$CLASS"/remoteproc*; do
        [ -f "$d/name" ] || continue
        read -r name < "$d/name" || continue
        [ "$name" = "$MODEM" ] || continue
        SYS=$d
        NODE=$DEV/${d##*/}
        [ -e "$NODE" ]
        return
    done
    return 1
}

state() {
    now=unknown
    read -r now 2>/dev/null < "$SYS/state"
    echo "${now:-unknown}"
}

switched() {
    case $(stat -c %a "$NODE" 2>/dev/null) in
        0) echo off ;;
        *) echo on ;;
    esac
}

# Open is how Sony's ueventd.rc leaves the two files, for the group system.
open_modem() {
    chmod 640 "$NODE"
    chmod 660 "$SYS/state"
}

# Root needs its "w" on the state file: sysfs does not make an exception for it.
close_modem() {
    chmod 0 "$NODE"
    chmod 640 "$SYS/state"
}

# A modem fault then restarts the modem, not the phone, and if the modem does
# not come back the phone stays up without it. Both are settings of the vendor's
# own driver. The second one turns its panics into warnings, for the audio
# processor too, so it is set only while the modem can run.
keep_phone_up() {
    echo enabled 2>/dev/null > "$SYS/recovery"
    echo 1 2>/dev/null > "$FLAG"
}

# Magisk runs this while Android's init waits for it. No setprop in here: Magisk's
# guide warns that it can block the start. system.prop is there for that.
start() {
    tries=0
    until find_modem; do
        tries=$((tries + 1))
        if [ "$tries" -gt 50 ]; then
            say "no modem entry found, nothing was changed"
            return 1
        fi
        pause 0.1
    done
    if [ -f "$HERE/trying" ]; then
        step_aside
        return
    fi
    if [ ! -f "$HERE/works" ]; then
        touch "$HERE/trying"
        sed -i "s/^description=$STEPPED_ASIDE /description=/" "$HERE/module.prop"
    fi
    # If the modem was faster, a crash of it must not restart the phone. See watch.
    echo enabled 2>/dev/null > "$SYS/recovery"
    close_modem
    say "start with the modem $(switched), state $(state)"
}

# The first start with this add-on has to show that this phone starts without its
# modem. After one that did not finish, the add-on leaves itself out: Magisk reads
# "disable" after this script. The modem runs again then, so keep the phone up.
step_aside() {
    rm "$HERE/trying"
    touch "$HERE/disable"
    sed -i "s/^description=/&$STEPPED_ASIDE /" "$HERE/module.prop"
    keep_phone_up
    say "the first start with this add-on did not finish, it switched itself off"
}

# pm-service powers the modem down in good order when it is asked to end;
# Android's init starts it again at once.
restart_manager() {
    old=$(pidof "$MANAGER")
    if [ -z "$old" ]; then
        setprop ctl.start vendor.per_mgr
        return
    fi
    kill -TERM $old
    tries=0
    while [ "$tries" -lt 40 ]; do
        new=$(pidof "$MANAGER")
        [ -n "$new" ] && [ "$new" != "$old" ] && return
        tries=$((tries + 1))
        pause 0.5
    done
    setprop ctl.restart vendor.per_mgr
}

wait_for_running() {
    tries=0
    while [ "$(state)" != running ]; do
        tries=$((tries + 1))
        [ "$tries" -gt 40 ] && return 1
        pause 0.5
    done
}

# A modem that restarts after a crash is "offline" too, for as long as it takes to
# load its files and to start (the kernel gives it five seconds for that). So only
# eight seconds of it without a break count.
stays_off() {
    looks=0
    while [ "$looks" -lt 16 ]; do
        [ "$(state)" = offline ] || return 1
        looks=$((looks + 1))
        pause 0.5
    done
}

on() {
    if [ "$(switched) $(state)" = "on running" ]; then
        echo "The modem is on already."
        return 0
    fi
    keep_phone_up
    open_modem
    restart_manager
    # The vendor's programs ask pm-service again by themselves, for some
    # seconds. Its proxy, whose only job is to ask, does so after a restart too.
    if ! wait_for_running; then
        setprop ctl.restart vendor.per_proxy
        wait_for_running
    fi
    if [ "$(state)" = running ]; then
        say "switched on"
        echo "The modem is on until the next restart of the phone."
        return 0
    fi
    say "switched on, but the state is $(state)"
    echo "The modem did not start (state: $(state)). Switching it off again."
    off
    echo "Restart the phone, then switch it on once more."
    return 1
}

off() {
    keep_phone_up
    close_modem
    restart_manager
    tries=0
    until stays_off; do
        tries=$((tries + 1))
        if [ "$tries" -gt 40 ]; then
            say "switched off, but the state is $(state)"
            echo "The modem is still $(state). It is off after a restart of the phone."
            return 1
        fi
        # Linux without this project's change does not wait for a restart that is
        # under way. The modem then comes up for nobody, and only this ends it.
        [ "$(state)" = running ] && echo stop 2>/dev/null > "$SYS/state"
        pause 0.5
    done
    # While the phone shuts down, Android's init has set the flag itself.
    [ -n "$(getprop sys.shutdown.requested)" ] || echo 0 2>/dev/null > "$FLAG"
    # The radio service keeps the whole phone awake while it has no modem. The
    # property is its own note that it holds that lock already: with it, a newly
    # started one takes none. At the start of the phone system.prop sets it.
    setprop vendor.radio.qcril_pre_init_lock_held 1
    for service in vendor.qcrild vendor.qcrild2 vendor.qcrild3; do
        [ "$(getprop "init.svc.$service")" = running ] && setprop ctl.restart "$service"
    done
    say "switched off"
    echo "The modem is off: no calls, no texts, no mobile data, no emergency calls."
}

# Switches, and tells the app before and after.
turn() {
    tell "$1 busy"
    "$1"
    result=$?
    now="$(switched) $(state)"
    [ "$result" != 0 ] && [ "$now" = "off offline" ] && now="off failed"
    tell "$now"
    return "$result"
}

toggle() {
    echo "This can take a minute."
    if [ "$(switched) $(state)" = "off offline" ]; then alone turn on; else alone turn off; fi
}

status() {
    echo "Switch: $(switched)"
    echo "Modem:  $(state)"
    echo "Fault:  $(cat "$SYS/recovery" 2>/dev/null) (enabled: the modem restarts alone)"
    echo "Crashes: $(crashes) since the phone started"
}

# The kernel numbers the modem's crashes. The last one may have left the log.
crashes() {
    last=$($DMESG 2>/dev/null | sed -n "s/.*handling crash #\([0-9]*\) in $MODEM.*/\1/p" | tail -n 1)
    echo "${last:-0}"
}

# Three small files in the app's own folder: it writes "on" or "off" to "want",
# writes to "look" when somebody looks, and reads "state" with the switch, the
# state of the modem and, while it is on, the number of its last crash.
write_state() {
    [ -f "$TILE/state" ] || return
    line=$1
    case $line in "on busy") ;; on*) line="$line $(crashes)" ;; esac
    [ "$line" = "$(cat "$TILE/state")" ] && [ "$2" != always ] && return
    echo "$line" > "$TILE/state"
}

# The app keeps a notification for the time without emergency calls.
notice() {
    cmd activity broadcast --user 0 --async --include-stopped-packages -n "$APP/.Notice" > /dev/null 2>&1
}

tell() {
    write_state "$1" always
    notice
}

look() {
    now="$(switched) $(state)"
    # A failure is shown until somebody switches again.
    [ "$now $(cat "$TILE/state" 2>/dev/null)" = "off offline off failed" ] && now="off failed"
    write_state "$now" "$1"
}

# Twice a minute, because the state can change without the app. A modem that stays
# away after a fault is switched off: the radio service would keep the phone awake.
refresh() {
    if [ "$(switched)" = on ] && stays_off; then
        say "the modem stopped by a fault and stayed away"
        turn off > /dev/null && tell "off failed"
    else
        look
    fi
}

# What the app wrote is only compared with two words, never run.
serve() {
    case $1 in */look) alone look always; return ;; esac
    want=
    read -r want 2>/dev/null < "$TILE/want"
    case $want in on | off) alone turn "$want" > /dev/null ;; esac
}

watch() {
    until [ "$(getprop sys.boot_completed)" = 1 ]; do pause 2; done
    [ -f "$HERE/trying" ] && mv "$HERE/trying" "$HERE/works"
    say "phone is up, modem $(switched), state $(state)"
    # Magisk stops waiting for early scripts after 35 seconds in total. Then the
    # modem can have been faster than "start".
    [ "$(switched) $(state)" = "off offline" ] || alone turn off > /dev/null
    if [ ! -f "$TILE/look" ]; then
        # The first time. The notice makes the app create its files.
        cmd package grant --user 0 "$APP" android.permission.POST_NOTIFICATIONS > /dev/null 2>&1
        cmd statusbar add-tile "$APP/.ModemTile" > /dev/null 2>&1
        notice
    fi
    while :; do pause 30; alone refresh; done &
    while :; do
        if [ -f "$TILE/look" ]; then
            alone tell "$(switched) $(state)"
            inotifyd - "$TILE/want:w" "$TILE/look:w" |
                while read -r event file; do serve "$file" < /dev/null; done
        fi
        pause 5
    done
}

[ "$1" = start ] && { start; exit; }
if ! find_modem; then
    echo "STOP | this phone shows no modem entry. Nothing was changed."
    exit 1
fi
case $1 in
    watch | toggle | status) "$1" ;;
    on | off) alone turn "$1" ;;
    *) sed -n '3,10p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
