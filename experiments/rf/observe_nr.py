#!/usr/bin/env python3
"""Take six read-only Android snapshots on the sole USB ADB device."""
import os
import re
import subprocess
import sys
import time


class Stop(Exception):
    """A check failed. Do not pool results across runs."""


def need(ok, message):
    if not ok:
        raise Stop(message)


def adb(*args, script=''):
    # Use the local server. Never print the serial, raw dumps, or ADB errors.
    env = os.environ.copy()
    for key in ('ANDROID_SERIAL', 'ANDROID_TRANSPORT_ID', 'ADB_TRACE',
                'ADB_SERVER_SOCKET', 'ANDROID_ADB_SERVER_ADDRESS', 'ANDROID_ADB_SERVER_PORT'):
        env.pop(key, None)
    try:
        result = subprocess.run(['adb', *args], env=env, input=script.encode('ascii'),
                                capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop('ADB unavailable or timed out. Check the cable and authorization.') from None
    need(result.returncode == 0 and len(result.stdout) < 16384,
         'ADB read failed. Connect one authorized USB device.')
    return result.stdout.decode('ascii', 'replace').strip()


def target():
    """Let adb -d select USB. Bind shell commands to its unique transport."""
    serial = adb('-d', 'get-serialno')
    error = 'Expected one authorized USB device and a unique transport ID.'
    need(serial not in ('unknown', '????????????') and re.fullmatch(r'[!-~]{1,256}', serial), error)
    rows = [line.split() for line in adb('devices', '-l').splitlines() if line.strip()]
    matches = [row for row in rows if row[0] == serial]
    need(len(matches) == 1 and matches[0][1:2] == ['device'], error)
    ids = [part for part in matches[0] if part.startswith('transport_id:')]
    need(len(ids) == 1 and re.fullmatch(r'transport_id:[1-9][0-9]*', ids[0]), error)
    need(sum(row.count(ids[0]) for row in rows) == 1, error)
    return serial, ids[0].split(':')[1]


def read(device, script):
    return adb('-t', device[1], 'shell', '-T', 'sh -s', script=script)


# Run both filters on the phone. Only enum values, small band numbers and
# delimiters leave the device. NetworkRegistrationInfo's nrState can be masked.
# Each physical channel begins with mConnectionStatus, including unknown roles.
_FIELDS = (
    r'^BEGIN0$|^END0$|mServiceState=|mPhysicalChannelConfigs=|mTelephonyDisplayInfo=|'
    r'mDataConnectionState=(-1|[0-5])$|NetworkRegistrationInfo\{|'
    r'domain=(CS_PS|PS|CS)|transportType=(WWAN|WLAN)|'
    r'registrationState=(HOME|ROAMING|NOT_REG_SEARCHING|NOT_REG_OR_SEARCHING|DENIED|EMERGENCY|UNKNOWN)|'
    r'accessNetworkTechnology=(LTE_CA|LTE|NR|IWLAN|HSPAP|HSPA|UMTS|EDGE|GSM|GPRS|UNKNOWN)|'
    r'nrState=(CONNECTED|RESTRICTED|NOT_RESTRICTED|NONE|\*+)|'
    r'(isDcNrRestricted|isNrAvailable|isEnDcAvailable)[[:space:]]*=[[:space:]]*(true|false)|'
    r'overrideNetwork=(NR_NSA_MMWAVE|NR_NSA|NR_ADVANCED|LTE_CA|LTE_ADV_PRO|NONE|UNKNOWN)|'
    r'mConnectionStatus=((PrimaryServing|SecondaryServing)[,}])?|'
    r'mNetworkType=(LTE_CA|LTE|NR)[,}]|mBand=[0-9]{1,3}[,}]'
)
_SCRIPT = r"""
export PATH=/system/bin
export LC_ALL=C
dumpsys -t 5 telephony.registry 2>/dev/null | sed -n -E '
/^[[:space:]]*Phone Id=0[[:space:]]*$/ {
    s/.*/BEGIN0/p
    b
}
/^[[:space:]]*(Phone Id=|mPhoneCapability=|local logs:|listen logs:|registrations:)/ {
    s/.*/END0/p
    q
}
/^[[:space:]]*(mServiceState|mPhysicalChannelConfigs|mTelephonyDisplayInfo|mDataConnectionState)=/p
' | grep -E -o '""" + _FIELDS + "'\n"


def _field(tokens, name, allowed):
    values = [v[len(name)+1:] for v in tokens if v.startswith(name + '=')]
    return values[0] if len(values) == 1 and values[0] in allowed else '?'


def _parts(rows, prefix):
    points = [i for i, row in enumerate(rows) if row.startswith(prefix)] + [len(rows)]
    return [rows[i:j] for i, j in zip(points, points[1:])]


def _parse(filtered):
    bad = 'Phone 0 registration snapshot unavailable or ambiguous.'
    need(0 < len(filtered) < 16384, bad)
    rows = [re.sub(r'[ \t]', '', row).rstrip(',}') for row in filtered.splitlines()]
    need(rows[0] == 'BEGIN0' and rows[-1] == 'END0'
               and rows.count('BEGIN0') == rows.count('END0') == 1, bad)
    markers = ('mServiceState=', 'mPhysicalChannelConfigs=', 'mTelephonyDisplayInfo=')
    sections = {}
    field = None
    for row in rows[1:-1]:
        if row in markers:
            need(row not in sections, bad)
            field = row
            sections[field] = []
        elif row.startswith('mDataConnectionState='):
            field = None
        elif field is not None:
            sections[field].append(row)
    need('mServiceState=' in sections, bad)
    regs = [entry for entry in _parts(sections['mServiceState='], 'NetworkRegistrationInfo{')
            if _field(entry, 'domain', ('PS', 'CS_PS')) != '?'
            and _field(entry, 'transportType', ('WWAN',)) == 'WWAN']
    # Handle absent or conflicting WWAN entries conservatively.
    reg = regs[0] if len(regs) == 1 else []
    packet = _field(reg, 'accessNetworkTechnology',
                    ('LTE_CA', 'LTE', 'NR', 'IWLAN', 'HSPAP', 'HSPA', 'UMTS', 'EDGE', 'GSM', 'GPRS', 'UNKNOWN'))
    status = _field(reg, 'registrationState', ('HOME', 'ROAMING', 'NOT_REG_SEARCHING',
                    'NOT_REG_OR_SEARCHING', 'DENIED', 'EMERGENCY', 'UNKNOWN'))
    state = _field(reg, 'nrState', ('CONNECTED', 'NOT_RESTRICTED', 'RESTRICTED', 'NONE'))
    if state == '?' and any(re.fullmatch(r'nrState=\*+', v) for v in reg):
        state = 'masked'
    channels = {'lte_primary': [], 'nr_primary': [], 'nr_secondary': []}
    for ch in _parts(sections.get('mPhysicalChannelConfigs=', []), 'mConnectionStatus='):
        role = _field(ch, 'mConnectionStatus', ('PrimaryServing', 'SecondaryServing'))
        rat = _field(ch, 'mNetworkType', ('LTE_CA', 'LTE', 'NR'))
        if role == '?' or rat == '?':
            continue
        group = ('nr_' if rat == 'NR' else 'lte_') + ('primary' if role == 'PrimaryServing' else 'secondary')
        if group not in channels:
            continue
        fields = [v[6:] for v in ch if v.startswith('mBand=')]
        band = fields[0] if len(fields) == 1 and re.fullmatch(r'[1-9][0-9]{0,2}', fields[0]) else '?'
        if band not in channels[group]:
            channels[group].append(band)
    if status not in ('HOME', 'ROAMING'):
        mode = 'no registration evidence' if status in ('?', 'UNKNOWN') else 'unregistered'
    elif packet in ('LTE', 'LTE_CA'):
        if channels['nr_primary']:
            mode = 'conflicting readings'
        elif channels['nr_secondary']:
            mode = 'NSA secondary reported'
        elif state == 'CONNECTED':
            mode = 'NSA state reported'
        else:
            mode = 'LTE, no NR connection seen'
    elif packet == 'NR':
        mode = 'conflicting readings' if channels['lte_primary'] else 'NR registration'
    else:
        mode = 'other or unknown'
    result = dict(channels, packet=packet, registration=status, nr_state=state, mode=mode,
                  data=_field(rows, 'mDataConnectionState', ('-1', '0', '1', '2', '3', '4', '5')),
                  display=_field(sections.get('mTelephonyDisplayInfo=', []), 'overrideNetwork',
                                 ('NR_NSA_MMWAVE', 'NR_NSA', 'NR_ADVANCED', 'LTE_CA', 'LTE_ADV_PRO', 'NONE', 'UNKNOWN')))
    for key in ('isEnDcAvailable', 'isNrAvailable', 'isDcNrRestricted'):
        result[key] = _field(reg, key, ('true', 'false'))
    return result


def describe(s):
    """Format only the prefiltered values. Omitted bands are unknown."""
    def bands(key, code):
        return ','.join(code + b for b in s[key]) or '-'
    return (f"PS0={s['registration']}/{s['packet']} data={s['data']} | {s['mode']} | "
            f"LTE-P={bands('lte_primary', 'B')} NR-P={bands('nr_primary', 'n')} "
            f"NR-S={bands('nr_secondary', 'n')} state={s['nr_state']} | "
            f"EN-DC={s['isEnDcAvailable']} NR-avail={s['isNrAvailable']} "
            f"DC-restricted={s['isDcNrRestricted']} display={s['display']}")


# Emit fixed indicators instead of system build strings or SIM and network codes.
_CONTEXT = r"""
export LC_ALL=C
export PATH=/system/bin
[ "$(getprop sys.boot_completed)" = 1 ] || exit 10
count=$(settings get global boot_count 2>/dev/null) || exit 11
read -r seconds rest < /proc/uptime || exit 12
if [ -n "$(getprop ro.lineage.version)" ]; then guest=present; else guest=blank; fi
case "$(getprop ro.gsid.image_running)" in
    1|true|on|yes) dsu=yes;;
    0|false|off|no) dsu=no;;
    *) dsu=unknown;;
esac
case "$(getprop ro.build.display.id)" in
    '71.1.A.2.265 release-keys'|'71.1.A.2.265') sony=yes;;
    '') sony=unknown;;
    *) sony=no;;
esac
ss=$(getprop gsm.sim.state)
case "${ss%%,*}" in
    LOADED) loaded=yes;;
    ''|UNKNOWN) loaded=unknown;;
    *) loaded=no;;
esac
case "$(settings get global wifi_on 2>/dev/null)" in
    0) wifi=off;;
    1) wifi=on;;
    *) wifi=unknown;;
esac
printf 'OBS %s %s %s %s %s %s %s\n' "$count" "$seconds" "$guest" "$dsu" "$sony" "$loaded" "$wifi"
"""


def _context(device):
    line = read(device, _CONTEXT)
    m = re.fullmatch(r'OBS ([0-9]{1,9}) ([0-9]{1,10}(?:\.[0-9]{1,6})?) '
                     r'(present|blank) (yes|no|unknown) (yes|no|unknown) '
                     r'(yes|no|unknown) (on|off|unknown)', line)
    need(m, 'Missing boot count, uptime or OS indicators. No sample accepted.')
    return int(m[1]), float(m[2]), m.group(3, 4, 5), m.group(6, 7)


def run():
    device = target()
    initial = _context(device)
    print('USB only | Android phone 0 | 6 snapshots | no root, changes or generated data traffic')
    print('Boot', initial[0], '| Lineage property=%s DSU=%s Sony .265 display=%s' % initial[2])
    print('Use the same location and similar cellular traffic for each run.')
    previous = initial[1]
    totals = {'NSA secondary reported': 0, 'NSA state reported': 0, 'NR registration': 0}
    for n in range(6):
        if n:
            time.sleep(5)
        before = _context(device)
        sample = _parse(read(device, _SCRIPT))
        after = _context(device)
        need(target() == device and
                   before[0] == after[0] == initial[0] and
                   before[2] == after[2] == initial[2] and
                   previous <= before[1] <= after[1],
                   'Boot or USB changed.')
        previous = after[1]
        flags = tuple(a if a == b else 'changed' for a, b in zip(before[3], after[3]))
        print(f'{n+1}/6 | uptime={int(previous)}s | SIM0 loaded=%s Wi-Fi setting=%s' % flags)
        print('  ' + describe(sample), flush=True)
        if sample['mode'] in totals:
            totals[sample['mode']] += 1
    print('Samples | ' + ' | '.join(f'{k}={v}' for k, v in totals.items()))
    print('NR-S is a secondary serving NR channel. The icon alone cannot establish attachment.')
    print('Android snapshots may be stale or masked. No evidence in this window is inconclusive.')


if __name__ == '__main__':
    if len(sys.argv) != 1:
        sys.exit('Usage: python3 -I observe_nr.py')
    try:
        run()
    except Stop as exc:
        sys.exit(f'STOP | {exc} Discard any partial run.')
