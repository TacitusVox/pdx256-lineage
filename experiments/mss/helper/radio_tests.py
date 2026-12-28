# SPDX-License-Identifier: GPL-2.0-only
"""Host-side radio.sh fixtures. Run python3 -I radio_tests.py on Linux."""
from pathlib import Path
import os
import subprocess

BASE = Path(__file__).resolve().parent
SUB = """  Active modem count=2
  Logical SIM slot sub id mapping:
    Logical SIM slot 0: subId=1
     ICCID:
       slot 0: 133333333333
       slot 1: null
  defaultVoiceSubId=1
  defaultDataSubId=1
  activeDataSubId=1
  areAllSubscriptionsLoaded=true
  mSimState[0]=LOADED
  mSimState[1]=ABSENT
  All subscriptions:
    [SubscriptionInfo simSlotIndex=-1 areUiccApplicationsEnabled=0]
"""
REG = """  last known state:
    Phone Id=0
      mCallState=0
      mServiceState={mVoiceRegState=0(IN_SERVICE), mDataRegState=0(IN_SERVICE), mCellIdentity=133333333333}
      mDataConnectionState=2
    Phone Id=1
      mCallState=0
      mServiceState={mVoiceRegState=1(OUT_OF_SERVICE), mDataRegState=1(OUT_OF_SERVICE)}
      mDataConnectionState=-1
   mActiveDataSubId=1
   mRadioPowerState=1
   local logs:
    Phone Id=0
    mCallState=1
    mDataConnectionState=3
"""
SCRIPT = r"""
set -eu
bb() { "$@"; }
run_sys() {
    case "$*" in
        'dumpsys -t 6 isub') printf '%s' "$TEST_SUB"; return "$SUB_EXIT";;
        'dumpsys -t 6 telephony.registry') printf '%s' "$TEST_REG"; return "$REG_EXIT";;
        *) exit 1;;
    esac
}
. ./radio.sh
r_sim=LOADED r_voice=0 r_map=1 r_calls=idle r_isub_ok=yes
radio
printf '%s\n' "$r_sim $r_other $r_loaded $r_map $r_default $r_active $r_voice $r_data $r_conn $r_calls $r_isub_ok"
"""
GOOD = 'LOADED ABSENT true 1 1 1 0 0 2 idle'
UNKNOWN = 'UNKNOWN UNKNOWN unknown -1 -1 -1 x x x unknown'


def test_radio(shell='sh'):
    count = 0

    def check(expected=GOOD, sub=SUB, reg=REG, sc=0, rc=0, ok="yes"):
        nonlocal count
        env = dict(os.environ, TEST_SUB=sub, TEST_REG=reg, SUB_EXIT=str(sc), REG_EXIT=str(rc))
        proc = subprocess.run([shell, '-c', SCRIPT], cwd=BASE, check=True, capture_output=True,
                              text=True, timeout=5, env=env)
        expected += ' '+ok
        assert proc.stderr == '' and proc.stdout == expected+'\n', (count, proc.stdout, proc.stderr, expected)
        count += 1

    check()
    check(UNKNOWN, '', '', ok="no")
    check(UNKNOWN, sc=1, rc=1, ok="no")
    check(UNKNOWN.replace('x x x unknown', '0 0 2 idle'), sc=1, ok="no")
    check(GOOD.replace('0 0 2 idle', 'x x x unknown'), rc=1)
    check(GOOD.replace('2 idle', '0 idle'), reg=REG.replace('mDataConnectionState=2', 'mDataConnectionState=0'))
    check(GOOD.replace('idle', 'unknown'), reg=REG.replace('mCallState=0', '', 1))
    check(GOOD.replace('idle', 'unknown'), reg=REG.replace('mCallState=0', 'mCallState=0\nmCallState=0', 1))
    check(GOOD.replace('idle', 'busy'), reg=REG.replace('mCallState=0', 'mCallState=1', 1))
    check(GOOD.replace('idle', 'busy'), reg=REG.replace('Phone Id=1\n      mCallState=0', 'Phone Id=1\n      mCallState=2'))
    check(GOOD.replace('idle', 'unknown'), reg=REG.replace('mCallState=0', 'mCallState=00'))
    check(GOOD.replace('0 0 2 idle', 'x x x unknown'), reg=REG.replace('Phone Id=1', 'Phone Id=0'))
    check(GOOD.replace('0 0 2 idle', 'x x x unknown'), reg=REG.split('Phone Id=1')[0])
    check(GOOD.replace('0 0 2 idle', 'x x 2 idle'), reg=REG.replace('mServiceState=', 'mServiceState=null\n mServiceState=', 1))
    check(GOOD.replace('1 1 1', '-1 1 -1'), sub=SUB+'Logical SIM slot 0: subId=2\nactiveDataSubId=1', ok="no")
    check(GOOD.replace('1 1 1', '-1 1 1'), sub=SUB.replace('subId=1', 'subId=133333333333'), ok="no")
    check(GOOD.replace('LOADED', 'UNKNOWN'), sub=SUB.replace('LOADED', 'SECRET'), ok="no")
    check(GOOD.replace('LOADED', 'UNKNOWN'), sub=SUB.replace('LOADED', '$(echo test)'), ok="no")
    check(GOOD.replace('0 0 2', 'x 0 2'), reg=REG.replace('mVoiceRegState=0', 'mVoiceRegState=00'))
    check(GOOD.replace('1 1 1', '49 49 49'), sub=SUB.replace('Id=1', 'Id=49'))
    check(UNKNOWN, sub=SUB+'@SUB_OK@', ok="no")
    check(UNKNOWN, reg=REG+'@REG_OK@', ok="no")
    check('NOT_READY ABSENT true -1 -1 -1 1 1 0 idle',
          sub=SUB.replace('Logical SIM slot 0: subId=1', '').replace('Id=1','Id=-1').replace('LOADED','NOT_READY'),
          reg=REG.replace('0(IN_SERVICE)','1(OUT_OF_SERVICE)').replace('mDataConnectionState=2','mDataConnectionState=0'))
    parked = SUB.replace('Logical SIM slot 0: subId=1', '').replace('Id=1','Id=-1')
    partial = GOOD.replace('1 1 1', '-1 -1 -1')
    check(partial, sub=parked)
    check(partial, sub=parked+'Logical SIM slot 0: subId=-1')
    check(partial, sub=parked+'Logical SIM slot 0: subId=bad', ok='no')
    check(partial, sub=parked.replace('activeDataSubId=-1',''), ok='no')
    check(partial, sub=parked.replace('defaultDataSubId=-1',''), ok='no')
    check(partial.replace('LOADED','UNKNOWN'), sub=parked.replace('LOADED','UNKNOWN'))
    check(partial.replace('LOADED','UNKNOWN'), sub=parked.replace('LOADED','INVALID'), ok='no')
    check(partial.replace('LOADED','UNKNOWN'), sub=parked.replace('mSimState[0]=LOADED',''), ok='no')
    check(partial.replace('ABSENT','UNKNOWN'), sub=parked.replace('mSimState[1]=ABSENT',''), ok='no')
    check(GOOD.replace('LOADED','UNKNOWN'), sub=SUB+'mSimState[0]=LOADED', ok='no')
    check(GOOD.replace('ABSENT','UNKNOWN'), sub=SUB+'mSimState[1]=ABSENT', ok='no')
    check(GOOD.replace('1 1 1','-1 1 1'), sub=SUB+'Logical SIM slot 0: subId=1', ok='no')
    check(GOOD.replace('1 1 1','1 -1 1'), sub=SUB+'defaultDataSubId=1', ok='no')
    check(GOOD.replace('1 1 1','1 1 -1'), sub=SUB+'activeDataSubId=1', ok='no')
    for junk in ('-2','+1','00','1 1',' 1','1.0','1x','','NaN','999999999999'):
        check(partial, sub=parked.replace('activeDataSubId=-1','activeDataSubId='+junk), ok='no')
        check(partial, sub=parked.replace('defaultDataSubId=-1','defaultDataSubId='+junk), ok='no')
        check(partial, sub=parked+'Logical SIM slot 0: subId='+junk, ok='no')
    for extra in ('Logical SIM slot 0 : subId=1', 'Logical SIM slot  0: subId=1',
                  'Logical SIM slot 0: subId =1', 'Logical SIM slot 1: subId=2',
                  'mSimState [0]=UNKNOWN', 'mSimState[1] =ABSENT', 'defaultDataSubId =1',
                  'activeDataSubId =1', 'activeDataSub Id=1', 'activeDataSubID=1'):
        check(GOOD, sub=SUB+extra, ok='no')
    return count


if __name__ == '__main__':
    for shell in ('sh', 'bash'):
        print('PASS', shell, test_radio(shell), 'radio fixtures')
