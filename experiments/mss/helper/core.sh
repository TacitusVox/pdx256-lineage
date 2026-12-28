# SPDX-License-Identifier: GPL-2.0-only
# Arm once per eligible boot. Each hardware start needs a distinct managed park.
# This file is sourced with platform.sh and radio.sh in the same private worker.
READY='v1.5 arm=shutdown-on-close arm-managed=ready close=1 opens=1 starter=1 managed=0 draining=0'
ACTIVE='v1.5 arm=already-active arm-managed=already-active close=1 opens=1 starter=1 managed=1 draining=0'
CLEAN='v1.5 gate=no-park crash=0 park_ns=0 wait_s=0 used=0 result=0 starts=0 confirmed=0'
STOCK='stock votes=1 crashes=0'
ARMED='armed votes=1 crashes=0'

stop() { record "STOP $1" || :; exit 1; }
note() { record "$1" || exit 1; }
permit() { enabled || stop 'cancelled or permission changed'; }
fresh() {
    [ "$state" = running ] && [ "$policy" = "$STOCK" ] &&
        [ "$diag" = "$READY" ] && [ "$retry" = "$CLEAN" ]
}
armed() {
    [ "$state" = running ] && [ "$policy" = "$ARMED" ] &&
        [ "$diag" = "$ACTIVE" ] && [ "$retry" = "$CLEAN" ]
}
# Keep all deadlines in the current boot's time domain. Wall time is for logs.
clock_s() {
    now=
    uptime_s || stop 'boot clock unavailable'
    case "$now" in ''|*[!0-9]*|0?*) stop 'invalid boot clock';; esac
    [ "${#now}" -le 9 ] && [ "$now" -ge "$last_clock" ] || stop 'boot clock rolled back'
    last_clock=$now
}
# Preserve the full decimal timestamp. Convert only whole seconds for age checks.
event_id() {
    case "$retry" in "v1.5 gate="*" crash=$event park_ns="*" wait_s="*) ;; *) return 1;; esac
    ns=${retry#* park_ns=}; ns=${ns%% *}
    case "$ns" in ''|0*|*[!0-9]*) return 1;; esac
    case "$ns" in
        ??????????*) sec=${ns%?????????};;
        *) sec=0;;
    esac
    [ "${#sec}" -le 9 ] && [ "$sec" -ge "$last_confirmation" ]
}
spent() {
    [ "$state" = running ] && [ "$policy" = "armed votes=1 crashes=$event" ] &&
        [ "$diag" = "$ACTIVE" ] && [ "$retry" = "v1.5 gate=spent crash=$event park_ns=$incident wait_s=0 used=1 result=0 starts=$event confirmed=$1" ]
}
park() {
    [ "$state" = offline ] && [ "$policy" = "parked votes=1 crashes=$event" ] &&
        [ "$diag" = "$ACTIVE" ] && event_id || return 1
    tail_fields="used=0 result=0 starts=$completed confirmed=0"
    case "$retry" in
        "v1.5 gate=ready crash=$event park_ns=$ns wait_s=0 $tail_fields") gate=ready; left=0;;
        "v1.5 gate=cooldown crash=$event park_ns=$ns wait_s="*" $tail_fields")
            left=${retry#* wait_s=}; left=${left%% *}
            case "$left" in [1-9]|[1-9][0-9]|[1-5][0-9][0-9]|600) ;; *) return 1;; esac
            [ "$completed" -gt 0 ] || [ "$left" -le 60 ] || return 1
            [ "$retry" = "v1.5 gate=cooldown crash=$event park_ns=$ns wait_s=$left $tail_fields" ] || return 1
            gate=cooldown;;
        *) return 1;;
    esac
    clock_s
    [ "$now" -ge "$sec" ] || return 1
    age=$((now-sec))
    # Both anchors are truncated to whole seconds. Add one to avoid starting
    # early even if the actual anchor was at the very end of that second.
    park_left=$((91-age))
    if [ "$park_left" -lt 0 ]; then park_left=0; fi
    spacing_left=0
    if [ "$completed" -gt 0 ]; then
        [ "$last_return" -gt 0 ] && [ "$sec" -ge "$last_return" ] || return 1
        spacing_left=$((601-(now-last_return)))
        if [ "$spacing_left" -lt 0 ]; then spacing_left=0; fi
    fi
}
open_gate() {
    [ "$ns" = "$incident" ] && [ "$gate" = ready ] &&
        [ "$park_left" = 0 ] && [ "$spacing_left" = 0 ]
}
ready_now() {
    park && open_gate
}
radio_line() {
    line="SIM=$r_sim,$r_other isub=$r_isub_ok slot0=$r_map default=$r_default active=$r_active loaded=$r_loaded voice=$r_voice data=$r_data conn=$r_conn calls=$r_calls"
}
registered() {
    [ "$r_isub_ok" = yes ] && [ "$r_sim" = LOADED ] && [ "$r_other" = ABSENT ] && [ "$r_loaded" = true ] &&
        [ "$r_map" != -1 ] && [ "$r_map" = "$expected_sub" ] &&
        [ "$r_default" = "$expected_sub" ] && [ "$r_active" = "$expected_sub" ] &&
        [ "$r_voice" = 0 ] && [ "$r_data" = 0 ]
}
eligible() {
    registered && [ "$air" = 0 ] && [ "$r_calls" = idle ]
}
# A parked modem can temporarily lose its subscription mapping. Never change a
# SIM preference or infer that calls are idle from subscription state.
restart_radio_ok() {
    [ "$r_isub_ok" = yes ] && [ "$r_calls" = idle ] || return 1
    for sub in "$r_map" "$r_default" "$r_active"; do
        [ "$sub" = -1 ] || [ "$sub" = "$expected_sub" ] || return 1
    done
    case "$r_other" in ABSENT|UNKNOWN|NOT_READY) ;; *) return 1;; esac
    case "$r_sim" in PIN_REQUIRED|PUK_REQUIRED|PERM_DISABLED|NETWORK_LOCKED|CARD_RESTRICTED) return 1;; esac
    return 0
}
guard() {
    permit
    same && owner && flight && [ "$air" = 0 ] && measure ||
        stop 'boot, shutdown, modem, owner or airplane guard'
    permit
}
before_arm() {
    init_target || stop 'build or modem identity'
    stable=0; n=0; last=
    while [ "$n" -lt 60 ]; do
        permit
        same || stop 'boot or shutdown guard'
        measure && fresh || stop 'fresh stock policy unavailable'
        flight || stop 'airplane setting unreadable'
        [ "$air" = 0 ] || stop 'airplane mode on at startup'
        radio; radio_line
        if [ "$line" != "$last" ]; then note "BASELINE $line"; last=$line; fi
        if eligible && owner; then stable=$((stable+1)); else stable=0; fi
        [ "$stable" -lt 2 ] || return 0
        n=$((n+1)); pause 10
    done
    stop 'no stable idle service baseline'
}
watch_park() {
    while quiet_running; do
        permit
        pause 10
    done
    # A read can straddle the crash worker. Allow it to settle before accepting a park.
    n=0
    while :; do
        permit
        if measure && park; then break; fi
        n=$((n+1))
        [ "$n" -lt 5 ] || stop "no clean managed park for crash=$event"
        pause 3
    done
    incident=$ns
    note "PARKED crash=$event park_ns=$incident gate=$gate"
    note "WAIT crash=$event park_s=$park_left spacing_s=$spacing_left kernel_s=$left"
    # Bound a stuck gate against the first sample. Never extend this deadline
    # on subsequent polls. After suspend a fresh ready reading is still valid.
    hold=$park_left
    if [ "$spacing_left" -gt "$hold" ]; then hold=$spacing_left; fi
    if [ "$left" -gt "$hold" ]; then hold=$left; fi
    deadline=$((now+hold+30))
    polled=-1
    while :; do
        guard
        park && [ "$ns" = "$incident" ] || stop 'park invalidated or incident changed'
        [ "$now" -gt "$polled" ] || stop 'park clock did not advance'
        if open_gate; then break; fi
        [ "$now" -lt "$deadline" ] || stop 'gate did not settle'
        polled=$now
        if [ "$spacing_left" -gt 30 ]; then
            if [ "$park_left" = 0 ]; then
                radio
                restart_radio_ok || stop 'call or subscription changed during spacing wait'
            fi
            pause 30
        else
            pause 5
        fi
    done
    pause 5
    guard
    ready_now || stop 'ready sample changed'
    radio; radio_line; note "BEFORE_RESTART crash=$event $line"
    restart_radio_ok || stop 'call state, SIM lock or different subscription'
    guard
    ready_now || stop 'park lost before reservation'
}
after_start() {
    guard
    spent "$1" || stop "crash=$event running state or confirmation changed, no retry"
}
observe_radio() {
    radio; radio_line
    if [ "$line" != "$last" ]; then note "ANDROID crash=$event $line"; last=$line; fi
}
await_registration() {
    n=0; last=; stable=0; connected=0
    while [ "$n" -lt 30 ]; do
        after_start 0
        if [ "$n" = 0 ]; then note "MODEM_RUNNING crash=$event attempt=spent result=0"; fi
        observe_radio
        clock_s
        if registered; then
            if [ "$stable" = 0 ]; then initial_sample=$now; fi
            stable=$((stable+1))
            if [ "$r_conn" = 2 ]; then connected=$((connected+1)); else connected=0; fi
        else
            stable=0; connected=0
        fi
        if [ "$stable" -ge 2 ]; then
            [ $((now-initial_sample)) -ge 10 ] || stop 'registration samples too close'
            after_start 0
            if [ "$connected" -ge 2 ]; then
                note "REGISTERED_DATA_CONNECTED crash=$event two Android samples, calls and internet untested"
            else
                note "REGISTERED data connection unconfirmed crash=$event"
            fi
            return 0
        fi
        n=$((n+1))
        if [ "$n" -lt 30 ]; then pause 10; fi
    done
    if [ "$r_sim" != LOADED ] || [ "$r_map" = -1 ]; then
        stop "CHECK_SIM crash=$event review Use SIM in Settings, reservation retained"
    fi
    stop "SERVICE_UNCONFIRMED crash=$event reservation retained"
}
confirm_return() {
    # The second consecutive registration is sample 1. A suspend or forward
    # clock jump can delay but never replace the remaining four samples.
    clock_s
    stable_since=$now; last_sample=$now; samples=1
    note "STABILITY crash=$event checking registered service for two minutes"
    while [ "$samples" -lt 5 ]; do
        pause 30
        after_start 0
        observe_radio
        registered || stop "lost registered service during stability check crash=$event, reservation retained"
        clock_s
        [ $((now-last_sample)) -ge 30 ] || stop 'stability samples too close'
        last_sample=$now; samples=$((samples+1))
    done
    [ $((last_sample-stable_since)) -ge 120 ] || stop 'insufficient stable service time'
    # Confirmation records the observed return only. No hardware action or
    # call interruption is appropriate while a normal call is in progress.
    after_start 0
    last_confirmation=$last_sample
    submit xperia_mss_retry "confirm $event $incident" || stop 'confirmation failed or uncertain, reservation retained'
    after_start 1
    complete restart || stop 'restart completion could not be recorded'
    completed=$event
    note "CONFIRMED crash=$event park_ns=$incident samples=$samples elapsed_s=$((last_sample-stable_since)) conn=$r_conn"
}
trial() {
    completed=0; last_confirmation=0; event=0; incident=0; last_clock=0; last_return=0
    before_arm
    guard
    fresh || stop 'changed before arming'
    reserve arm || stop 'arm reservation'
    radio; eligible || stop 'service changed before arm'
    guard
    fresh || stop 'changed at arm'
    submit xperia_mss arm-managed || stop 'arm request uncertain, inspect status'
    guard
    armed || stop 'arm readback'
    complete arm || stop 'arm completion could not be recorded'
    note 'ARMED managed crash watch, up to three distinct restarts available'
    while [ "$completed" -lt 3 ]; do
        event=$((completed+1)); incident=0
        note "WATCHING next_crash=$event"
        watch_park
        reserve restart || stop 'restart reservation'
        note "RESTART_RESERVED crash=$event park_ns=$incident"
        radio
        restart_radio_ok || stop 'final call or subscription check'
        guard
        ready_now || stop 'changed at restart'
        permit
        submit xperia_mss_retry "restart $event $incident" || stop 'restart request uncertain or refused, no retry'
        # A successful sysfs return follows the actual hardware start. Anchor
        # the independent spacing rule here, not at the next confirmation.
        clock_s
        last_return=$now
        await_registration
        confirm_return
    done
    note 'LIMIT_REACHED crash=3 no further attempts this boot'
}
