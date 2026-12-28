#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the shipped POSIX shell controller against simulated kernel states.
All platform functions are local substitutes. No phone, sleep or privileged I/O.
"""
from pathlib import Path
import subprocess

STUBS = r"""
sim_clock=1500 sim_phase=fresh sim_steps=0 sim_ready=0 sim_seen=0 sim_events=0
sim_park_sec=1624 sim_nsec=0 sim_crash=0 sim_starts=0 sim_confirmed=0
sim_reserved=none sim_started=0 expected_sub=1
sim_error() { printf '! %s\n' "$*"; exit 88; }
bb() { command "$@"; }
init_target() { :; }
same() { :; }
owner() { :; }
quiet_running() { [ "$sim_phase" = watching ] && [ "$sim_crash" = "$completed" ]; }
flight() { air=0; }
enabled() { :; }
record() { printf 'log %s\n' "$*"; }
uptime_s() { now=$sim_clock; }
pause() {
    sim_steps=$((sim_steps+1))
    [ "$sim_steps" -lt 1200 ] || sim_error "unbounded waiting"
    sim_clock=$((sim_clock+$1))
    if [ "$sim_phase" = watching ] && [ "$sim_clock" -gt "$sim_park_sec" ]; then
        sim_crash=$((sim_crash+1))
        [ "$sim_crash" -le 3 ] || sim_error "unexpected fourth incident"
        sim_phase=park sim_nsec=${sim_park_sec}555555555 sim_ready=0 sim_seen=0
        if [ "$scenario" = suspend ] && [ "$sim_crash" = 1 ]; then sim_clock=$((sim_clock+1700)); fi
    fi
    if [ "$scenario:$sim_phase:$sim_events:$sim_crash" = sleep_probe:after:2:1 ]; then
        sim_clock=$((sim_clock+900))
    fi
    if [ "$scenario:$sim_phase:$sim_crash" = sleep_gap:park:2 ] && [ "$1" = 30 ]; then
        sim_clock=$((sim_clock+950))
    fi
    return 0
}
radio() {
    r_isub_ok=yes r_sim=LOADED r_other=ABSENT r_loaded=true r_map=1 r_default=1 r_active=1
    r_voice=0 r_data=0 r_conn=2 r_calls=idle
    if [ "$sim_phase" = park ]; then
        r_sim=NOT_READY r_voice=1 r_data=1 r_conn=0 r_map=-1 r_active=-1 r_default=-1
    fi
    if [ "$sim_phase" = after ]; then sim_events=$((sim_events+1)); fi
    case "$scenario:$sim_phase" in
        broken_dump:park|no_isub:fresh) r_isub_ok=no ;;
        call:fresh|call_late:park) r_calls=busy ;;
        call_after:after) r_calls=busy ;;
        final_call:park) if [ "$sim_reserved" = restart ]; then r_calls=busy; fi ;;
        final_call_arm:fresh) if [ "$sim_reserved" = arm ]; then r_calls=busy; fi ;;
        unknown_call:fresh|unknown_late:park) r_calls=unknown ;;
        wifi:*) r_conn=0 ;;
        sim_off:fresh|not_loaded:after) r_sim=NOT_READY r_map=-1 r_default=-1 r_active=-1 ;;
        pin:fresh) r_sim=PIN_REQUIRED ;;
        incomplete:fresh) r_loaded=false ;;
        dual:fresh) r_other=LOADED ;;
        sim_swap:park) r_map=7 ;;
        dual_late:park) r_other=LOADED ;;
        locked_late:park) r_sim=PUK_REQUIRED ;;
        other_sub:fresh|changed_sub:after) r_map=7 r_default=7 r_active=7 ;;
        bad_default:fresh) r_default=-1 ;;
        bad_active:fresh) r_active=-1 ;;
        no_voice:fresh|no_reg:after) r_voice=1 ;;
        no_data:fresh) r_data=1 ;;
        delayed:after) if [ "$sim_events" -le 2 ]; then r_sim=NOT_READY r_conn=0; fi ;;
        transient:after) if [ "$sim_events" = 2 ]; then r_data=1; fi ;;
        second_no_voice:after) if [ "$sim_crash" = 2 ]; then r_voice=1; fi ;;
        third_call:park) if [ "$sim_crash" = 3 ]; then r_calls=busy; fi ;;
        second_sim:park) if [ "$sim_crash" = 2 ]; then r_map=9; fi ;;
        probe_swap:after) if [ "$sim_events" = 4 ]; then r_map=7; fi ;;
        final_drop:after) if [ "$sim_events" = 6 ]; then r_data=1; fi ;;
        probe_conn:after) if [ "$sim_events" -gt 3 ]; then r_conn=0; fi ;;
        gap_call:park) if [ "$sim_clock" -gt 2040 ] && [ "$sim_clock" -lt 2140 ]; then r_calls=busy; fi ;;
    esac
    return 0
}
measure() {
    state=running diag=$ACTIVE retry=$CLEAN policy="armed votes=1 crashes=$sim_crash"
    case "$sim_phase" in
        fresh) diag=$READY policy='stock votes=1 crashes=0' ;;
        park)
            state=offline policy="parked votes=1 crashes=$sim_crash"
            sim_left=$((sim_park_sec+61-sim_clock))
            if [ "$sim_starts" -gt 0 ]; then
                sim_spacing=$((sim_started+600-sim_clock))
                case "$scenario" in
                    early_ready) sim_spacing=0 ;;
                    slow_gate) sim_spacing=$((sim_spacing+20)) ;;
                esac
                if [ "$sim_spacing" -gt "$sim_left" ]; then sim_left=$sim_spacing; fi
            fi
            if [ "$sim_left" -gt 0 ]; then
                sim_gate=cooldown
            else
                sim_gate=ready sim_left=0
                if [ "$sim_clock" -ne "$sim_seen" ]; then
                    sim_ready=$((sim_ready+1))
                    sim_seen=$sim_clock
                fi
            fi
            retry="v1.5 gate=$sim_gate crash=$sim_crash park_ns=$sim_nsec wait_s=$sim_left used=0 result=0 starts=$sim_starts confirmed=0" ;;
        watching|after|ack)
            if [ "$sim_crash" -gt 0 ]; then
                retry="v1.5 gate=spent crash=$sim_crash park_ns=$sim_nsec wait_s=0 used=1 result=0 starts=$sim_starts confirmed=$sim_confirmed"
            fi ;;
        *) sim_error 'bad fixture phase' ;;
    esac
    sim_adjust
}
reserve() {
    printf 'reserve %s %s\n' "$1" "$sim_crash"
    [ "$sim_reserved" = none ] || sim_error 'reservation overlap'
    [ "$scenario" != "fail_reserve_$1" ] || return 1
    sim_reserved=$1
}
submit() {
    printf 'write %s %s\n' "$1" "$2"
    case "$sim_phase:$sim_reserved:$1:$2" in
        'fresh:arm:xperia_mss:arm-managed') sim_phase=watching sim_op=arm ;;
        "park:restart:xperia_mss_retry:restart $sim_crash $sim_nsec")
            [ "$sim_clock" -ge $((sim_park_sec+96)) ] || sim_error "started too early"
            if [ "$sim_starts" -gt 0 ]; then
                [ "$sim_clock" -ge $((sim_started+606)) ] || sim_error "violated independent restart spacing"
            fi
            [ "$sim_ready" -ge 2 ] || sim_error "one ready sample"
            [ "$sim_starts" = "$completed" ] || sim_error "unverified earlier start"
            printf 'start %s %s\n' "$sim_crash" "$sim_clock"
            sim_starts=$((sim_starts+1))
            sim_phase=after sim_op=restart sim_started=$sim_clock sim_events=0 sim_confirmed=0 ;;
        "after:restart:xperia_mss_retry:confirm $sim_crash $sim_nsec")
            sim_required=6
            case "$scenario" in delayed|transient) sim_required=8;; esac
            [ "$sim_events" -ge "$sim_required" ] || sim_error "stability samples missing"
            [ "$sim_clock" -ge $((sim_started+130)) ] || sim_error "premature confirmation"
            sim_phase=ack sim_op=confirm sim_confirmed=1 ;;
        *) sim_error 'unexpected or unreserved write' ;;
    esac
    [ "$scenario" != "fail_send_$sim_op" ] && [ "$scenario" != "fail_send_${sim_op}_$sim_crash" ]
}
complete() {
    printf 'complete %s %s\n' "$1" "$sim_crash"
    [ "$sim_reserved" = "$1" ] || sim_error 'cleared wrong reservation'
    case "$1:$sim_phase" in
        arm:watching) : ;;
        restart:ack)
            [ "$completed" -eq $((sim_crash-1)) ] || sim_error 'premature event increment'
            case "$sim_crash" in 1) sim_park_sec=$second;; 2) sim_park_sec=$third;; 3) sim_park_sec=6624;; esac
            sim_phase=watching ;;
        *) sim_error 'early completion' ;;
    esac
    [ "$scenario" != "fail_complete_$1" ] || return 1
    sim_reserved=none
}
"""

PARK = "v1.5 gate=ready crash=1 park_ns=1624555555555 wait_s=0 used=0 result=0 starts=0 confirmed=0"
SPENT = PARK.replace("ready", "spent").replace("used=0", "used=1").replace("starts=0","starts=1")
ACK = SPENT.replace("confirmed=0", "confirmed=1")
NORMAL = (4624,5624)
# Normal case starts at t=1720. Simulate a second crash 217s
# after modem-up. Keep fractional timestamps to exercise truncation guards.
BURST = (1937,2530)


def run(folder: Path):
    source = (folder / 'core.sh').read_text()
    count = 0

    def test(label, writes, *, phase='park', adjust=':', override='', has='', lacks='', crash=0,
             parks=NORMAL, expected_times=None):
        nonlocal count
        expected = ["write xperia_mss arm-managed"]
        for event,sec in enumerate((1624,*parks),1):
            for op in ("restart","confirm"):
                expected.append(f"write xperia_mss_retry {op} {event} {sec}555555555")
        cond = f'[ "$sim_phase" = {phase} ]'
        if crash:
            cond += f' && [ "$sim_crash" = {crash} ]'
        shell = source + '\n' + STUBS + f"""
scenario={label} second={parks[0]} third={parks[1]}
sim_adjust() {{
    if {cond}; then
        {adjust}
    fi
    return 0
}}
{override}
trial
"""
        res = subprocess.run(['/bin/sh'], text=True, input=shell, capture_output=True,
                             timeout=5, env={'PATH': '/usr/bin:/bin'})
        lines = res.stdout.splitlines()
        sent = [line for line in lines if line.startswith("write ")]
        times = [int(line.split()[2]) for line in lines if line.startswith("start ")]
        reserved = [line for line in lines if line.startswith("reserve ")]
        completed = [line for line in lines if line.startswith("complete ")]
        expected_success = writes == len(expected) and not label.startswith('fail_')
        last = f'complete restart {writes // 2}'
        if (res.returncode != (0 if expected_success else 1) or res.stderr or sent != expected[:writes]
                or (expected_times is not None and times != expected_times)
                or (has and has not in res.stdout) or (lacks and lacks in res.stdout)
                or len(set(reserved)) != len(reserved) or len(set(completed)) != len(completed)
                or (writes > 0 and writes % 2 == 0 and last in completed)
                or (expected_success and ('LIMIT_REACHED crash=3' not in res.stdout
                    or len(completed) != 4 or res.stdout.count('log CONFIRMED crash=') != 3
                    or res.stdout.count('log ARMED ') != 1 or 'STOP' in res.stdout))
                or any(line.startswith("!") for line in lines)):
            raise AssertionError(f'{label}, expected {writes} requests, exit {res.returncode}\n'
                                 + res.stdout[-1800:] + res.stderr[-500:])
        count += 1

    connected = 'REGISTERED_DATA_CONNECTED'
    for label in ('normal', 'suspend', 'delayed', 'transient', 'call_after', 'sleep_probe', 'probe_conn'):
        test(label, 7, has=connected)
    test('wifi', 7, has='REGISTERED data connection unconfirmed', lacks=connected)
    test('not_loaded', 2, has='CHECK_SIM', lacks=connected)
    test('changed_sub', 2, has='SERVICE_UNCONFIRMED', lacks=connected)
    test('no_reg', 2, has='SERVICE_UNCONFIRMED', lacks=connected)
    for label, adjust in (
            ('second_crash', "state=offline policy='parked votes=1 crashes=2'"),
            ('kernel_failed', "policy='failed votes=1 crashes=1'"),
            ('negative_return', "retry='" + SPENT.replace('result=0', 'result=-5') + "'"),
            ('wrong_spent', "retry='" + SPENT.replace('1624555555555', '1624555555556') + "'"),
            ('wrong_start_count', "retry='" + SPENT.replace('starts=1','starts=0') + "'"),
            ('premature_confirmation', "retry='" + ACK + "'"),
            ('not_spent', "retry='" + PARK + "'")):
        test(label, 2, phase='after', adjust=adjust, has='STOP', lacks=connected)
    for label in ('no_isub', 'call', 'unknown_call', 'sim_off', 'pin', 'incomplete', 'dual',
                  'other_sub', 'bad_default', 'bad_active', 'no_voice', 'no_data',
                  'fail_reserve_arm', 'final_call_arm'):
        test(label, 0)
    for label in ('broken_dump', 'call_late', 'unknown_late', 'fail_reserve_restart', 'fail_send_arm',
                  'sim_swap', 'dual_late', 'locked_late', 'final_call', 'fail_complete_arm'):
        test(label, 1)
    test('fail_send_restart', 2, has='STOP', lacks=connected)
    test('spent_at_boot', 0, phase='fresh', adjust=f"""diag=$ACTIVE
        policy='armed votes=1 crashes=1' retry='{SPENT}'""")
    test('already_armed', 0, phase='fresh', adjust="diag=$ACTIVE policy='armed votes=1 crashes=0'")
    for method in ('init_target', 'same', 'owner', 'enabled'):
        test('no_'+method, 0, override=method+'() { return 1; }')
    for method in ('same', 'owner', 'enabled'):
        test('lost_'+method, 1, override=method+'() { [ "$sim_phase" != park ]; }')
        for action, writes in [('arm', 0), ('restart', 1)]:
            test('final_'+method+'_'+action, writes,
                 override=method+'() { [ "$sim_reserved" != '+action+' ]; }')
    test('flight_at_boot', 0, override='flight() { air=1; }')
    test('flight_at_park', 1, override='flight() { if [ "$sim_phase" = park ]; then air=1; else air=0; fi; }')
    test('no_uptime', 1, override='uptime_s() { return 1; }')
    test('clock_backwards', 1, override='uptime_s() { now=1623; }')
    test('record_failed', 0, override='record() { return 1; }')
    test('prewrite_record_failed', 1, override='record() { [ "$sim_reserved" != restart ]; }')
    test('late_cancel', 1, override='enabled() { [ "$sim_clock" -lt 1600 ]; }')
    test('delayed_park', 7, has=connected, adjust="""if [ "$sim_clock" -lt 1633 ]; then state=crashed; fi""")
    test('late_gate', 1, has='STOP',
         adjust="""if [ "$sim_reserved" = restart ]; then retry='""" + SPENT + """'; fi""")
    test('gate_stuck', 1, has='STOP',
         adjust="retry='" + PARK.replace('ready','cooldown').replace('wait_s=0','wait_s=1') + "'")
    for gate in ('extra-fault', 'spent', 'no-park', 'owner', 'removing', 'fetching',
                 'configuration', 'no-policy', 'worker-busy'):
        test('gate_'+gate, 1, adjust="retry='" + PARK.replace("ready",gate) + "'")
    for key, old, new in (
        ('bad_count','crash=1','crash=2'), ('bad_id','crash=1','crash=01'),
        ('zero','1624555555555','0'), ('leading_zero','1624555555555','01624555555555'),
        ('nonnumeric','1624555555555','16245X'), ('wait','wait_s=0','wait_s=2'),
        ('consumed','used=0','used=1'), ('result','result=0','result=-5'),
        ('suffix','result=0','result=0 extra'), ('version','v1.5','v1.3'),
        ('bad_starts','starts=0','starts=1'), ('bad_confirmed','confirmed=0','confirmed=1'),
        ('too_big','1624555555555','18446744073709551616')):
        test(key, 1, adjust="retry='" + PARK.replace(old,new) + "'")
    for key, adjustment in {
        'wrong_state': 'state=running',
        'missing_vote': "policy='parked votes=0 crashes=1'",
        'two_votes': "policy='parked votes=2 crashes=1'",
        'closed': "policy='closed votes=1 crashes=1'",
        'failed': "policy='failed votes=1 crashes=1'",
        'new_fault': "policy='parked votes=1 crashes=2'",
        'not_managed': 'diag=$READY',
        'draining': 'diag="${ACTIVE%0}1"',
        'changed_park': """if [ "$sim_ready" -ge 2 ]; then
            retry='v1.5 gate=ready crash=1 park_ns=1624555555556 wait_s=0 used=0 result=0 starts=0 confirmed=0'
        fi""",
    }.items():
        test(key, 1, adjust=adjustment)

    # A crash, stale status, loss of ownership or change of subscription
    # during stability must leave the hardware reservation in place.
    for label in ('probe_swap', 'final_drop'):
        test(label, 2, has='lost registered service', lacks='complete restart')
    for method in ('enabled','owner','same'):
        test('mid_'+method, 2, override=method+'() { [ "$sim_clock" -lt 1810 ]; }')
    test('mid_flight', 2, override='flight() { if [ "$sim_clock" -ge 1810 ]; then air=1; else air=0; fi; }')
    test('clock_reset', 2, override='uptime_s() { now=$sim_clock; if [ "$sim_clock" -gt 1810 ]; then now=1; fi; }')
    test('short_window', 2, override='uptime_s() { now=$sim_clock; if [ "$sim_clock" -gt 1810 ]; then now=$((now-1)); fi; }')
    test('early_recrash', 2, phase='after', adjust='if [ "$sim_events" -ge 4 ]; then state=offline; fi')
    test('crash_at_confirmation', 2, phase='after', adjust='if [ "$sim_events" = 6 ]; then state=offline; fi')
    test('fail_send_confirm', 3, has='STOP', lacks='complete restart')
    test('fail_complete_restart', 3, has='STOP', lacks='log CONFIRMED')
    test('unconfirmed', 3, phase='ack', adjust=f"retry='{SPENT}'", lacks='complete restart')
    test('wrong_ack', 3, phase='ack', adjust=f"retry='{ACK.replace('crash=1','crash=2')}'", lacks='complete restart')
    test('changed_ack', 3, phase='ack', adjust='state=offline', lacks='complete restart')
    test('second_sim', 3, has='STOP')
    test('third_call', 5, has='STOP')
    test('second_no_voice', 4, has='SERVICE_UNCONFIRMED')
    test('stale_counter', 3, crash=2, adjust=f"retry='{PARK}'")
    test('stale_stamp', 3, crash=2, adjust=f"retry='{PARK.replace('crash=1','crash=2').replace('starts=0','starts=1')}'")
    for event in (2,3):
        test(f'fail_send_restart_{event}', event*2, has='STOP')
        test(f'fail_send_confirm_{event}', event*2+1, has='STOP', lacks=f'complete restart {event}')
        for key, val in (('starts', 0), ('confirmed', 1), ('used', 1)):
            test(f'stale_{key}_{event}', event*2-1, crash=event,
                 adjust=f'retry="${{retry% starts=*}} starts={val if key=="starts" else event-1} confirmed={int(key=="confirmed")}"'
                 if key!='used' else 'retry="${retry% used=*} used=1 result=0 starts=$sim_starts confirmed=0"')

    # Timing is independently enforced by the controller, even when the
    # simulated kernel signals ready too soon or the incidental gap is long.
    test('burst',7,parks=BURST,has='WAIT crash=2 park_s=88 spacing_s=381 kernel_s=380',
         expected_times=[1720,2330,2940])
    test('early_ready',7,parks=BURST,expected_times=[1720,2330,2940])
    test('slow_gate',7,parks=BURST,expected_times=[1720,2345,2970])
    test('sleep_gap',7,parks=(1937,4624),has='samples=5 elapsed_s=120',
         expected_times=[1720,2925,4720])
    test('late_park',7,parks=(2319,5324),has='WAIT crash=2 park_s=90 spacing_s=1 kernel_s=60',
         expected_times=[1720,2415,5420])
    test('earliest_park',7,parks=(1851,4324),has='WAIT crash=2 park_s=82 spacing_s=461 kernel_s=460',
         expected_times=[1720,2330,4420])
    test('late_then_rapid',7,parks=(2624,2937),expected_times=[1720,2720,3330])
    test('gap_call',3,parks=BURST,has='during spacing wait')
    test('gap_flight',3,parks=BURST,override='flight() { air=0; if [ "$sim_clock" -gt 2140 ]; then air=1; fi; }')
    for method in ('enabled','owner','same'):
        test('gap_'+method,3,parks=BURST,override=method+'() { [ "$sim_clock" -lt 2190 ]; }')
    for field,label in (('state=running','state'),('diag=$READY','owner'),
                        ('retry="${retry% used=*} used=1 result=0 starts=1 confirmed=0"','spent'),
                        ('policy="parked votes=1 crashes=3"','extra_fault'),
                        ('retry="v1.5 gate=ready crash=2 park_ns=1937555555556 wait_s=0 used=0 result=0 starts=1 confirmed=0"','changed_incident')):
        test('gap_'+label,3,parks=BURST,crash=2,has='incident changed',
             adjust='if [ "$sim_clock" -gt 2100 ]; then '+field+'; fi')
    for failure,label in (('return 1','missing'),('now=2000','rollback'),('now=invalid','malformed'),
                          ('now=0001','noncanonical'),('now=','empty'),('now=1111111111','overflow')):
        test('gap_clock_'+label,3,parks=BURST,has='clock',
             override='uptime_s() { now=$sim_clock; if [ "$now" -gt 2100 ]; then '+failure+'; fi; }')
    test('no_return_clock',2,parks=BURST,has='clock unavailable',
         override='uptime_s() { now=$sim_clock; [ "$sim_phase" != after ]; }')
    test('clock_stuck',3,parks=BURST,has='park clock did not advance',
         override='uptime_s() { now=$sim_clock; if [ "$now" -ge 2100 ]; then now=2100; fi; }')
    test('early_registration',2,has='registration samples too close',
         override='uptime_s() { now=$sim_clock; if [ "$now" = 1730 ]; then now=1729; fi; }')
    for val in ('0','-1','601','099','2x'):
        test('invalid_cooldown_'+val.replace('-','m'),3,parks=BURST,crash=2,
             adjust=f'retry="v1.5 gate=cooldown crash=2 park_ns=$sim_nsec wait_s={val} used=0 result=0 starts=1 confirmed=0"')
    test('first_cooldown_too_long',1,crash=1,
         adjust='retry="v1.5 gate=cooldown crash=1 park_ns=$sim_nsec wait_s=61 used=0 result=0 starts=0 confirmed=0"')
    test('second_gate_stuck',3,parks=BURST,crash=2,has='gate did not settle',
         adjust='retry="v1.5 gate=cooldown crash=2 park_ns=$sim_nsec wait_s=600 used=0 result=0 starts=1 confirmed=0"')
    print(f'PASS  {count} offline shell state-machine scenarios')


if __name__ == '__main__':
    run(Path(__file__).resolve().parent)
