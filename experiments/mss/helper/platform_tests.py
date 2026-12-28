#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Linux worker integration tests with a disposable tree and fake system applets.
No ADB, physical device, root, real sleep, global sync or privileged commands.
"""
import fcntl
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile

FIRST = '11111111-1111-4111-8111-111111111111'
NEXT = '22222222-2222-4222-8222-222222222222'
BOOT = b'synthetic v1.5 R2 boot image for offline tests'
KID = hashlib.sha1(b'synthetic build note for tests').hexdigest()
NOTE = bytes.fromhex('040000001400000003000000474e5500'+KID)
ENABLED = 'v1.5 1\n'

# Fake dd receives the actual request on stdin with the appropriate output
# attribute in a disposable root. Model only the controller-facing contract.
TOOLS = r'''#!/bin/sh
set -eu
D="$R/data/adb/xperia-mss-v15"
M="$R/sys/class/remoteproc/$NODE"
U="$R/proc/uptime"
bad() { echo "unexpected $0 $*" >>"$R/bad"; exit 88; }
clock() { read -r up rest <"$U"; now=${up%%.*}; }
load() { read -r phase event stamp parked launched <"$R/state"; }
save() { echo "$phase $event $stamp $parked $launched" >"$R/state"; }
spent() {
    echo "v1.5 gate=spent crash=$event park_ns=$stamp wait_s=0 used=1 result=0 starts=$event confirmed=$1"
}
case "${0##*/}" in
    busybox)
        op=$1; shift
        case "$op" in
            timeout) [ "$1 $2" = "10 $R/system/bin/settings" ] || bad "$@"; shift; exec "$@" ;;
            id) [ "$*" = -u ] || bad "$@"; echo 0 ;;
            stat)
                case "$2" in
                    %u:%a) echo "0:$(/usr/bin/stat -c %a "$3")" ;;
                    %s) exec /usr/bin/stat "$@" ;;
                    *) bad "$@" ;;
                esac ;;
            od|tr|awk|readlink|sha256sum|cat|mktemp) exec "/usr/bin/$op" "$@" ;;
            mv|mkdir|rm|rmdir)
                for path in "$@"; do
                    case "$path" in "$R"/*|-*|700) ;; *) bad "$@" ;; esac
                done
                exec "/usr/bin/$op" "$@" ;;
            sync)
                load
                mark=none
                if [ -d "$D/inflight" ]; then
                    [ -s "$D/inflight/token" ] || bad "incomplete transaction"
                    mark="$phase.$event"
                fi
                echo "flush $mark" >>"$R/trace"
                case "$CASE:$mark" in
                    cancel_arm:fresh.0|cancel_restart:park.1) : >"$D/cancel" ;;
                    lost_owner:fresh.0) /usr/bin/rm "$R/proc/42/fd/7" ;;
                    sync_fail:park.1) exit 1 ;;
                    cancel_confirm:started.1) : >"$D/cancel" ;;
                esac ;;
            sleep)
                clock; load
                now=$((now+$1))
                [ "$now" -lt 5000 ] || bad 'unbounded waiting'
                case "$phase" in
                    armed|confirmed)
                        [ "$event" -lt 3 ] || bad 'watch continued past cap'
                        [ ! -e "$D/inflight" ] || bad 'unfinished reservation'
                        event=$((event+1))
                        # Model a reading immediately after the next crash. First park
                        # has fractional seconds. Second is 217s after MODEM_UP.
                        # Third tests spacing from the *second* return.
                        case "$event" in
                            1) parked=$((now-1)); stamp=${parked}555555555 ;;
                            2|3)
                                age=217
                                if [ "$event" = 3 ]; then age=161; fi
                                if [ "$CASE" = late_park ]; then age=650; fi
                                parked=$((launched+age))
                                [ "$now" -le "$parked" ] || bad 'late stability confirmation'
                                now=$parked
                                stamp=${parked}000000000 ;;
                        esac
                        echo "park $event $now" >>"$R/timeline"
                        phase=park
                        echo offline >"$M/state"
                        echo "parked votes=1 crashes=$event" >"$M/xperia_mss"
                        save ;;
                    started)
                        [ -d "$D/inflight" ] || bad 'transaction cleared too early'
                        case "$CASE" in
                            cancel_stable) : >"$D/cancel" ;;
                            early_fault)
                                echo offline >"$M/state"
                                echo 'parked votes=1 crashes=2' >"$M/xperia_mss"
                                echo "v1.5 gate=spent crash=2 park_ns=${now}000000000 wait_s=60 used=1 result=0 starts=1 confirmed=0" >"$M/xperia_mss_retry" ;;
                        esac ;;
                esac
                if [ "$phase" = park ]; then
                    gate=cooldown; left=$((parked+60-now))
                    if [ "$event" = 1 ]; then left=$((left+1)); fi
                    if [ "$event" -gt 1 ]; then
                        gap=$((launched+600-now))
                        if [ "$gap" -gt "$left" ]; then left=$gap; fi
                    fi
                    if [ "$left" -le 0 ]; then gate=ready; left=0; fi
                    if [ "${CASE%_gap}" != "$CASE" ] && [ "$event" = 2 ] && [ "$((now-parked))" -ge 130 ] &&
                        [ "$left" -gt 0 ] && [ ! -e "$R/interrupted" ]; then
                        case "$CASE" in
                            cancel_gap) : >"$D/cancel" ;;
                            owner_gap) /usr/bin/rm "$R/proc/42/fd/7" ;;
                            flight_gap) : >"$R/flight" ;;
                            call_gap) : >"$R/call" ;;
                        esac
                        echo "$now $left" >"$R/interrupted"
                    fi
                    echo "gate $event $now $left" >>"$R/timeline"
                    ns=$stamp
                    case "$CASE" in
                        extra_fault) gate=extra-fault ;;
                        changed_park) if [ "$left" = 0 ]; then ns=${parked}555555556; fi ;;
                        stale_boot) if [ "$left" = 0 ]; then now=$((parked-1)); fi ;;
                    esac
                    echo "v1.5 gate=$gate crash=$event park_ns=$ns wait_s=$left used=0 result=0 starts=$((event-1)) confirmed=0" >"$M/xperia_mss_retry"
                fi
                echo "$now.00 0.00" >"$U" ;;
            *) bad "$@" ;;
        esac ;;
    flock) exec /usr/bin/flock "$@" ;;
    mv) [ "$1" = -f ] && [ "${2#"$R/"}" != "$2" ] && [ "${3#"$R/"}" != "$3" ] || bad "$@"
        exec /usr/bin/mv "$@" ;;
    date) echo "2000-01-01 00:00:00 +0000" ;;
    pidof) [ "$*" = pm-service ] || bad "$@"; echo 42 ;;
    settings)
        case "$*" in
            'get global boot_count') echo "$COUNT" ;;
            'get global airplane_mode_on') if [ "$CASE" = flight ] || [ -e "$R/flight" ]; then echo 1; else echo 0; fi ;;
            *) bad "$@" ;;
        esac ;;
    getprop)
        case "$*" in
            ro.product.model) if [ "$CASE" = model ]; then echo OTHER; else echo XQ-FS72; fi ;;
            ro.semc.version.sw_revision) echo 71.1.A.2.265 ;;
            ro.boot.slot_suffix) if [ "$CASE" = slot ]; then echo _b; else echo _a; fi ;;
            sys.boot_completed) echo 1 ;;
            sys.powerctl) if [ "$CASE" = shutdown ]; then echo reboot; else echo ''; fi ;;
            *) bad "$@" ;;
        esac ;;
    dumpsys)
        load
        case "$*" in
            '-t 6 isub')
                if [ "$phase" = park ]; then
                    echo 'mSimState[0]=NOT_READY'
                    echo 'defaultDataSubId=-1'
                    echo 'activeDataSubId=-1'
                else
                    echo 'mSimState[0]=LOADED'
                    echo 'Logical SIM slot 0: subId=1'
                    echo 'defaultDataSubId=1'
                    echo 'activeDataSubId=1'
                fi
                echo 'mSimState[1]=ABSENT'
                echo 'areAllSubscriptionsLoaded=true'
                echo 'private-field=DO_NOT_LOG' ;;
            '-t 6 telephony.registry')
                echo 'Phone Id=0'
                if [ -e "$R/call" ]; then echo 'mCallState=2'; else echo 'mCallState=0'; fi
                if [ "$phase" = park ]; then
                    echo 'mServiceState={mVoiceRegState=1(OUT_OF_SERVICE), mDataRegState=1(OUT_OF_SERVICE)}'
                    echo 'mDataConnectionState=0'
                else
                    echo 'mServiceState={mVoiceRegState=0(IN_SERVICE), mDataRegState=0(IN_SERVICE)}'
                    echo 'mDataConnectionState=2'
                fi
                if [ "$phase" = started ]; then
                    clock
                    echo "sample $event $now" >>"$R/timeline"
                fi
                echo 'Phone Id=1'
                echo 'mCallState=0'
                echo 'mDataConnectionState=-1' ;;
            *) bad "$@" ;;
        esac ;;
    toybox)
        clock; load
        IFS= read -r req || bad "$@"
        [ "$*" = "dd bs=$((${#req}+1)) count=1" ] || bad "$@"
        if IFS= read -r more; then bad "$@"; fi
        [ -s "$D/inflight/token" ] && [ -d "$D/session/arm.once" ] || bad 'missing reservation'
        echo "send $req" >>"$R/trace"
        case "$req" in
            arm-managed)
                [ "$phase" = fresh ] || bad 'duplicate arm'
                phase=armed; save
                echo 'armed votes=1 crashes=0'
                echo 'v1.5 arm=already-active arm-managed=already-active close=1 opens=1 starter=1 managed=1 draining=0' >"$M/xperia_mss_diag"
                if [ "$CASE" = failed_arm ]; then exit 1; fi ;;
            "restart $event $stamp")
                [ "$phase" = park ] && [ "$event" -le 3 ] && [ $((now-parked)) -ge 96 ] || bad "invalid start $req"
                [ "$event" = 1 ] || [ "$((now-launched))" -ge 600 ] || bad "short return spacing $req"
                [ -d "$D/session/restart.$event.once" ] || bad 'missing incident reservation'
                echo "start $event $now" >>"$R/timeline"
                launched=$now; phase=started; save
                spent 0
                echo "armed votes=1 crashes=$event" >"$M/xperia_mss"
                echo running >"$M/state"
                if [ "$CASE" = uncertain ]; then exit 1; fi ;;
            "confirm $event $stamp")
                [ "$phase" = started ] && [ $((now-launched)) -ge 130 ] || bad "early confirmation $req"
                [ "$(/usr/bin/grep -c "^sample $event " "$R/timeline")" -ge 6 ] || bad "too few samples $req"
                echo "confirm $event $now" >>"$R/timeline"
                phase=confirmed; save
                spent 1
                if [ "$CASE" = failed_confirm ]; then exit 1; fi ;;
            *) bad "$req" ;;
        esac ;;
    nohup) echo "$*" >"$R/launch" ;;
    *) bad "$@" ;;
esac
'''


def rewrite(source):
    source = source.replace('#!/system/bin/sh','#!/bin/sh')
    source = source.replace('export PATH=/system/bin:/system/xbin', 'export PATH="$R/system/bin"')
    source = re.sub(r'^([A-Z0-9_]+)=(/(?:system|data|proc|sys|dev|storage)\b.*)$',
                    r'\1="$R\2"', source, flags=re.M)
    source = source.replace('"/dev/$node"', '"$R/dev/$node"')
    source = source.replace('/system/bin/nohup', '"$R/system/bin/nohup"')
    source = source.replace('/system/bin/setsid', '"$R/system/bin/setsid"')
    if re.search(r'(?<![a-zA-Z0-9_$])/(?:data|proc|sys|dev/block|system|storage)\b', source):
        raise AssertionError('unmapped path in offline code')
    return source


def worker_source(folder, bound=True):
    source = '\n'.join((folder / f'{name}.sh').read_text()
                       for name in ('platform', 'radio', 'core', 'entry'))
    if '@BOOTSHA@' not in source or '@KID@' not in source:
        raise AssertionError('the lab requires unbound worker source')
    if bound:
        source = source.replace('@BOOTSHA@', hashlib.sha256(BOOT).hexdigest()).replace('@KID@',KID)
    return rewrite(source) + '\nworker\n'


def boot(root, label='normal', node='remoteproc4', bid=FIRST):
    def file(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            path.write_text(data)
        else:
            path.write_bytes(data)

    file('proc/sys/kernel/random/boot_id', bid+'\n')
    file('proc/uptime', '1600.00 0.00\n')
    file('dev/block/by-name/boot_a', BOOT + (b'changed' if label=='image' else b''))
    file('sys/kernel/notes', {'missing_note': b'nothing', 'duplicate_note': NOTE*2,
                              'wrong_note': NOTE[:-1]+b'X'}.get(label, NOTE))
    file('proc/42/comm', 'pm-service\n')
    fd = root / 'proc/42/fd/7'
    fd.parent.mkdir(exist_ok=True)
    fd.unlink(missing_ok=True)
    fd.symlink_to(root / 'dev' / ('remoteproc3' if label=='wrong_fd' else node))
    for nd in (root / 'sys/class/remoteproc').glob('remoteproc*'):
        for p in nd.iterdir():
            p.unlink()
        nd.rmdir()
    for key, val in {
        'name': '4080000.remoteproc-mss', 'state': 'running', 'recovery': 'enabled',
        'firmware': 'modem.mdt', 'xperia_mss': 'stock votes=1 crashes=0',
        'xperia_mss_diag': 'v1.5 arm=shutdown-on-close arm-managed=ready close=1 opens=1 starter=1 managed=0 draining=0',
        'xperia_mss_retry': 'v1.5 gate=no-park crash=0 park_ns=0 wait_s=0 used=0 result=0 starts=0 confirmed=0',
    }.items():
        file('sys/class/remoteproc/'+node+'/'+key, val+'\n')
    if label=='ambiguous':
        file('sys/class/remoteproc/remoteproc3/name', '4080000.remoteproc-mss\n')
    file('trace', '')
    file('timeline', '')
    file('state', 'fresh 0 0 0 0\n')


def fixture(root, label):
    applets = root/'tools'
    applets.write_text(TOOLS)
    applets.chmod(0o700)
    for app in ('flock','date','mv','pidof','settings','getprop','dumpsys','toybox','busybox','nohup'):
        dst = root / ('data/adb/magisk' if app=='busybox' else 'system/bin') / app
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(applets)
    private = root/'data/adb/xperia-mss-v15'
    private.mkdir(mode=0o700)
    if label=='permissions':
        private.chmod(0o755)
    (private/'lease').touch()
    shared = root/'storage/emulated/0/Documents/XperiaModem'
    shared.mkdir(parents=True)
    (shared/'.xperia-modem-v1').touch()
    (shared/'events.txt').write_text('v2 recorder\n')
    if label!='disabled':
        (private/'enabled').write_text(ENABLED if label!='malformed' else ENABLED+'unexpected\n')
    if label=='cancel':
        (private/'cancel').touch()
    if label=='prior_v14':
        (private.parent/'xperia-mss-v14').mkdir()
    if label=='prior_hook':
        (private.parent/'service.d').mkdir()
        (private.parent/'service.d/91-xperia-mss-v14.sh').touch()
    if label=='prior_panic':
        (private/'inflight').mkdir()
        (private/'inflight/token').write_text('previous interrupted attempt\n')
    if label=='public_link':
        (shared/'mss-v15-501.txt').symlink_to(shared/'events.txt')
    boot(root,label)
    return private,shared


def hook_checks(folder, root, private, shell):
    # A mock nohup logs its arguments only. Wait in the fixture shell so every
    # mock is finished before checking the log or discarding the temporary tree.
    hook = rewrite((folder/'hook.sh.in').read_text())
    if '@DIGEST@' not in hook or ' &\nexit 0' not in hook:
        raise AssertionError('unexpected launcher template')
    hook = hook.replace(' &\nexit 0',' &\nwait\nexit 0')
    watch = private/'watch.sh'
    watch.write_bytes(b'fixture only, never executed\n')
    ok = hook.replace('@DIGEST@',hashlib.sha256(watch.read_bytes()).hexdigest())
    started = root/'launch'
    expected = f'{root}/system/bin/setsid {root}/data/adb/magisk/busybox ash {watch}\n'
    def invoke(text, status, launch=False):
        p = subprocess.run([shell],input=text,text=True,env={'R':str(root),'NODE':'remoteproc4'},cwd=root,
                           timeout=5,capture_output=True)
        result = started.read_text() if started.exists() else ''
        started.unlink(missing_ok=True)
        if p.returncode!=status or result!=(expected if launch else '') or p.stdout or p.stderr:
            raise AssertionError(('launcher',p,result))
    invoke(hook,1)
    invoke(ok,0,True)
    (private/'cancel').touch()
    invoke(ok,0)
    (private/'cancel').unlink()
    watch.write_bytes(b'unexpected content')
    invoke(ok,1)
    return 4


def run(folder: Path, shell='/bin/sh'):
    source = worker_source(folder)
    # Each scenario specifies the exact number of requests reaching the fake dd
    # and whether the interlock must still be held when the worker returns.
    abort = {'unbound','permissions','malformed','disabled','cancel','locked','prior_panic',
             'prior_v14','prior_hook'}
    before = {'model','slot','image','missing_note','wrong_note','duplicate_note','wrong_fd',
              'shutdown','ambiguous','flight'}
    specs = {key:(0,key=='prior_panic') for key in sorted(abort|before)}
    specs.update({
        'normal':(7,False), 'public_link':(1,False), 'changed_park':(1,False),
        'stale_boot':(1,False), 'extra_fault':(1,False),
        'failed_arm':(1,True), 'cancel_arm':(0,True), 'lost_owner':(0,True),
        'sync_fail':(1,True), 'cancel_restart':(1,True), 'early_fault':(2,True),
        'cancel_stable':(2,True), 'uncertain':(2,True), 'failed_confirm':(3,True),
        'late_park':(7,False), 'cancel_gap':(3,False), 'owner_gap':(3,False),
        'flight_gap':(3,False), 'call_gap':(3,False),
    })
    launches = checks = 0
    for label,(sends,interlock) in specs.items():
        with tempfile.TemporaryDirectory(prefix='mss15-worker-') as temp:
            root = Path(temp).resolve()
            private, shared = fixture(root, label)
            if label=='normal':
                checks=hook_checks(folder,root,private,shell)
            def check(ok, reason):
                if not ok:
                    raise AssertionError(f'{label} -- {reason}')

            def invoke(case, later=False):
                nonlocal launches
                env={'R':str(root),'CASE':case,'NODE':'remoteproc2' if later else 'remoteproc4',
                     'COUNT':'502' if later else '501'}
                p = subprocess.run([shell], input=worker_source(folder,False) if case=='unbound' else source,
                                   cwd=root,text=True,capture_output=True,timeout=90,env=env)
                launches+=1
                if (root/'bad').exists():
                    raise AssertionError((label,case,(root/'bad').read_text()))
                check(not p.stdout and not p.stderr, f'unexpected worker output {p.stdout} {p.stderr}')
                check((shared/'events.txt').read_text()=='v2 recorder\n','v2 recorder modified')
                log=(private/'events').read_text() if (private/'events').exists() else ''
                check('DO_NOT_LOG' not in log,'raw subscription output leaked')
                return p.returncode,(root/'trace').read_text().splitlines(),log

            with (private/'lease').open('r+') as handle:
                if label=='locked':
                    fcntl.flock(handle,fcntl.LOCK_EX)
                rc,trace,log=invoke('extra_fault' if label=='public_link' else label)
            requests=[line for line in trace if line.startswith('send ')]
            check(len(requests)==sends,f'expected {sends} sends, got {trace} {log[-300:]}')
            success=label in ('normal','late_park')
            check(rc==(0 if success else 1),f'unexpected exit {rc} {log[-300:]}')
            check((private/'inflight').is_dir()==interlock,'interrupted marker state')
            check((private/'session').exists()==(label not in abort),'unexpected boot claim')
            if label=='public_link':
                check((shared/'mss-v15-501.txt').is_symlink(),'public symlink was replaced')
            if requests:
                check(trace[:3]==['flush none','flush fresh.0','send arm-managed'],
                      'arm sent before durable reservation')
            if sends>=2:
                check(trace[3:5]==['flush none','flush park.1'],'missing flushed restart reservation')
            if label.endswith('_gap'):
                check((root/'interrupted').exists(),'did not reach long wait interruption')
                t, left=map(int,(root/'interrupted').read_text().split())
                check(0<left<383 and 'PARKED crash=2 ' in log and 'STOP ' in log,
                      'guard did not stop during spacing wait')
                check(not (private/'session/restart.2.once').exists(),'reserved blocked second incident')
                finish=int((root/'proc/uptime').read_text().split('.')[0])
                check(finish==t,'interruption missed at next guard')
            if success:
                expected=['flush none','flush fresh.0','send arm-managed','flush none']
                timeline=(root/'timeline').read_text().splitlines()
                def times(op,event):
                    return [int(row.split()[2]) for row in timeline if row.startswith(f'{op} {event} ')]
                previous=0
                for i in range(1,4):
                    req=requests[2*i-1]
                    check(req.startswith(f'send restart {i} '),f'wrong incident ID {req}')
                    expected.extend([f'flush park.{i}',req,req.replace('restart','confirm'),'flush none'])
                    check(log.count(f'CONFIRMED crash={i} ')==1,f'incorrect confirmation {i}')
                    start,=times('start',i)
                    confirmed,=times('confirm',i)
                    parked,=times('park',i)
                    samples=times('sample',i)
                    check([t-start for t in samples]==[0,10,40,70,100,130],
                          f'incorrect stability samples for {i}: {samples}')
                    check(confirmed-samples[1]==120,'wrong service confirmation interval')
                    if i>1:
                        gap=650 if label=='late_park' else (217 if i==2 else 161)
                        check(parked-previous==gap,'unexpected park time')
                        left=max(60,600-gap)
                        check(f'gate {i} {parked} {left}' in timeline,'wrong kernel cooldown')
                        spacing=max(0,601-gap)
                        check(f'WAIT crash={i} park_s=91 spacing_s={spacing} kernel_s={left}' in log,
                              'incorrect hold times in worker status')
                        deadline=max(previous+600,parked+90)
                        check(deadline<=start<=deadline+15,'late or early repeat start')
                    previous=start
                check(trace==expected,'mismatched restart and confirmation sequence')
                check('LIMIT_REACHED crash=3' in log and 'STOP ' not in log,'missing cap')
                check((shared/'mss-v15-501.txt').read_text()==log,'missing public mirror')
            if label=='normal':
                check(invoke('normal')==(1,trace,log),'duplicate worker altered this boot')
                # A clean next boot can start again without recreating the opt-in.
                # Change remoteproc index to match the variation seen on this phone.
                boot(root,node='remoteproc2',bid=NEXT)
                rc2,trace2,log2=invoke('uncertain',later=True)
                check(rc2==1 and len(trace2)==6 and trace2[:5]==expected[:5]
                      and trace2[5].startswith('send restart 1 '),'next boot did not regain first attempt')
                check((private/'previous').read_text()==log,'lost previous private events')
                check((shared/'mss-v15-501.txt').read_text()==log,'changed earlier shared log')
                check((shared/'mss-v15-502.txt').read_text()==log2,'missing new shared log')
                check((private/'inflight/token').read_text().startswith(NEXT+' restart 1 '),
                      'new request not keyed to new boot')
            if interlock:
                # A later ordinary boot, even with valid opt-in restored and the
                # cancel marker gone, must not issue a command after uncertainty.
                (private/'cancel').unlink(missing_ok=True)
                token=(private/'inflight/token').read_bytes()
                boot(root,node='remoteproc2',bid=NEXT)
                check(invoke('normal',later=True)==(1,[],log),'in-flight operation replayed')
                check((private/'inflight/token').read_bytes()==token,'interlock was altered')
    print(f'PASS  {len(specs)} offline worker scenarios ({launches} invocations) and {checks} launcher checks')


if __name__=='__main__':
    run(Path(__file__).resolve().parent)
