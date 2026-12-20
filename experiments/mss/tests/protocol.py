#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run core.sh in a separate process against the actual C sysfs callbacks."""
import re
from pathlib import Path
import subprocess as sp
import runpy
import tempfile

BASE = Path(__file__).resolve().parent.parent
TEST = BASE/'tests'
SH = r"""
expected_sub=1 pending=none
exchange() { printf '%s\n' "$*" && IFS= read -r reply && [ "$reply" = OK ]; }
measure() {
    printf 'M\n' && IFS= read -r state && IFS= read -r policy &&
        IFS= read -r diag && IFS= read -r retry
}
uptime_s() { printf 'U\n' && IFS= read -r now; }
quiet_running() { measure && [ "$policy" = "armed votes=1 crashes=$completed" ]; }
pause() { exchange T "$1" || exit 74; }
init_target() { :; }
same() { :; }
owner() { :; }
enabled() { :; }
flight() { air=0; }
record() {
    printf '%s\n' "$1" >&2
    # End the bounded replay after the second recovery. Separate runs exercise the cap.
    if [ "$scenario" = burst01 ] && [ "$1" = "WATCHING next_crash=3" ]; then exit 0; fi
}
reserve() { [ "$pending" = none ] && pending=$1; }
complete() { [ "$pending" = "$1" ] && pending=none; }
submit() {
    case "$1:$pending" in
        xperia_mss:arm) exchange A "$2";;
        xperia_mss_retry:restart) exchange R "$2";;
        *) exit 75;;
    esac
}
radio() {
    r_isub_ok=yes r_sim=LOADED r_other=ABSENT r_map=1 r_default=1 r_active=1
    r_loaded=true r_voice=0 r_data=0 r_conn=2 r_calls=idle
    if [ "$state" = offline ] || { [ "$event" = 2 ] && [ "$scenario" = no_sim ]; }; then
        r_sim=NOT_READY r_map=-1 r_default=-1 r_active=-1 r_voice=1 r_data=1 r_conn=0
    fi
    if [ "$scenario" = wifi ]; then r_conn=0; fi
    case "$scenario:$event:$state" in
        burst01*:1:running)
            replay=${replay:-0}; replay=$((replay+1))
            if [ "$replay" = 1 ]; then
                r_sim=UNKNOWN r_other=UNKNOWN r_loaded=false r_voice=1 r_data=1 r_conn=0
            elif [ "$scenario" = burst01-loss ] && [ "$replay" = 5 ]; then
                r_voice=1 r_data=1 r_conn=0
            fi;;
        burst01*:*:offline)
            r_sim=UNKNOWN r_other=UNKNOWN r_loaded=false r_map=1 r_default=1 r_active=1;;
    esac
}
trial
"""

def check(exe, script, case, attempts, confirmed):
    with sp.Popen([str(exe),case],stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE) as kernel:
        try:
            shell=sp.run(['/bin/sh','-c',script],env={'scenario':case},stdin=kernel.stdout,
                         stdout=kernel.stdin,stderr=sp.PIPE,timeout=15)
            kernel.stdin.close()
            kernel.stdout.close()
            code=kernel.wait(timeout=5)
            trace=kernel.stderr.read().decode()
        finally:
            if kernel.poll() is None:
                kernel.kill()
    log=shell.stderr.decode()
    expected=[]
    ids=dict(reversed(re.findall(r'^FAULT (\d+) (\d+)$',trace,re.M)))
    if case.startswith("burst01"):
        if ids.get("1")!="1825123456789" or (case!="burst01-loss" and ids.get("2")!="2144654321987"):
            raise AssertionError((case,trace,log))
    elif ids.get("1")!="1624555555555":
        raise AssertionError((case,trace,log))
    for n in range(1,attempts+1):
        expected.append(f"restart {n} {ids.get(str(n))}")
        if n<=confirmed:
            expected.append(f"confirm {n} {ids.get(str(n))}")
    sent=re.findall('^STORE (.+)$',trace,re.M)
    final=re.search(r'END (\d+) (\d+) (\d+)',trace)
    rejected=confirmed<3 and case!="burst01"
    if case=="burst01":
        t={f"{op}{n}":int(at) for at,op,n in re.findall(r'^CLOCK (\d+) (confirm|restart) (\d+)',trace,re.M)}
        sec=10**9
        gap=t["restart2"]-t["restart1"]
        if not (t["confirm1"]==t["restart1"]+141*sec and 600*sec<=gap<=620*sec
                and "WAIT crash=2" in log and t["confirm2"]-t["restart2"]>=130*sec):
            raise AssertionError((case,trace,log))
        print(f"Burst simulation | assuming continued service | first confirmation +141s | second attempt +{gap/sec:.0f}s from first return")
    if (code or shell.returncode!=int(rejected) or sent!=["arm-managed",*expected]
            or not final or int(final[1])!=attempts or int(final[3])!=int(case=="timeout")
            or log.count("CONFIRMED crash=")!=confirmed or ("LIMIT_REACHED" in log)!=(confirmed==3)
            or ("STOP " in log)!=rejected):
        raise AssertionError((case,trace,log))

if __name__=='__main__':
    cc=runpy.run_path(str(TEST/'run.py'))
    source=cc['model'](BASE/'src')+(TEST/'protocol.c').read_text()
    script=(BASE/'helper/core.sh').read_text()+SH
    scenarios=[('normal',3,3),('slept',3,3),('wifi',3,3),('rapid',1,0),
               ('fault-parked',0,0),('timeout',2,1),('lost-reply',1,0),('no_sim',2,1),
               ('burst01',2,2),('burst01-sleep',1,0),('burst01-loss',1,0)]
    with tempfile.TemporaryDirectory() as td:
        exe=cc['build'](source,td,['-Wno-unused-function'])
        for case in scenarios:
            check(exe,script,*case)
    print(f"PASS  {len(scenarios)} controller-to-C protocol simulations with real policy callbacks")
