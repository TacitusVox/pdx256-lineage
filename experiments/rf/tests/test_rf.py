"""Exercise both phone-side filters on synthetic privacy fixtures and the host parser."""
import contextlib
import io
from pathlib import Path
import shutil
import tempfile
import sys
import subprocess
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import observe_nr as radio
import compare_policy as policy

FILTER_SENTINEL = 'FILTER_SENTINEL-EXCLUDED'
INFO = ('NetworkRegistrationInfo{ domain=PS transportType=WWAN registrationState=HOME '
        'networkRegistrationState=HOME accessNetworkTechnology=LTE cellIdentity=' + FILTER_SENTINEL +
        ' dataSpecificInfo=DataSpecificRegistrationInfo{ isDcNrRestricted = false '
        'isNrAvailable = true isEnDcAvailable = true } nrState=**** rRplmn=' + FILTER_SENTINEL + '}')
LTE = '{mConnectionStatus=PrimaryServing,mNetworkType=LTE,mBand=66,mContextIds=[1, 3]}'
NR = '{mConnectionStatus=SecondaryServing,mNetworkType=NR,mPhysicalCellId=EXCLUDED,mBand=77}'
BAD = '  mPhysicalChannelConfigs=[' + NR.replace('77}', '5}') + ']'

def fixture(info=INFO, channels=LTE + ', ' + NR, display='NR_NSA'):
    return '\n'.join([
        'last known state:', '  Phone Id=0', '    mCallIncomingNumber='+FILTER_SENTINEL,
        '    mServiceState={mNetworkRegistrationInfos=[' +
        INFO.replace('domain=PS', 'domain=CS').replace('****', 'CONNECTED') +
        ', ' + INFO.replace('WWAN', 'WLAN').replace('****', 'CONNECTED') +
        ', ' + info + ']}', '    mDataConnectionState=2',
        '    mTelephonyDisplayInfo=TelephonyDisplayInfo {network=LTE, overrideNetwork=' + display + '}',
        '    mPhysicalChannelConfigs=[' + channels + ']',
        '  Phone Id=1', BAD, 'local logs:', BAD, FILTER_SENTINEL, ''])

def filtered(data):
    script = radio._SCRIPT.replace('export PATH=/system/bin', 'export PATH=/bin:/usr/bin').replace(
        'dumpsys -t 5 telephony.registry 2>/dev/null', 'cat')
    r = subprocess.run(['sh', '-c', script], input=data, capture_output=True, text=True, timeout=3)
    assert not r.stderr, r.stderr
    assert 'FILTER_SENTINEL' not in r.stdout and 'EXCLUDED' not in r.stdout
    return r.stdout.strip()


@unittest.skipUnless(all(shutil.which(cmd) for cmd in ('sh', 'sed', 'grep')), 'needs POSIX tools')
class Radio(unittest.TestCase):
    def parse(self, *args, **kwargs):
        return radio._parse(filtered(fixture(*args, **kwargs)))

    def test_5g(self):
        s = self.parse()
        self.assertEqual(s['registration'], 'HOME')
        self.assertEqual(s['lte_primary'], ['66'])
        self.assertEqual(s['nr_secondary'], ['77'])
        self.assertEqual(s['mode'], 'NSA secondary reported')
        self.assertEqual(s['data'], '2')
        self.assertEqual(s['isDcNrRestricted'], 'false')
        self.assertEqual(s['isEnDcAvailable'], 'true')
        self.assertEqual(s['isNrAvailable'], 'true')
        self.assertEqual(s['nr_state'], 'masked')
        self.assertIn('NR-S=n77', radio.describe(s))
        self.assertNotIn(FILTER_SENTINEL, str(s))

    def test_display_only(self):
        s = self.parse(channels=LTE)
        self.assertEqual(s['display'], 'NR_NSA')
        self.assertFalse(s['nr_secondary'])
        self.assertEqual(s['mode'], 'LTE, no NR connection seen')
        self.assertEqual(s['nr_state'], 'masked')

    def test_connected(self):
        s = self.parse(info=INFO.replace('****', 'CONNECTED'), channels='')
        self.assertEqual(s['mode'], 'NSA state reported')
        self.assertEqual(s['nr_secondary'], [])

    def test_out_of_service(self):
        s = self.parse(info=INFO.replace('registrationState=HOME', 'registrationState=DENIED'))
        self.assertEqual(s['mode'], 'unregistered')

    def test_roaming_multiple(self):
        s = self.parse(INFO.replace('HOME', 'ROAMING'), LTE + ', ' + NR + ', ' + NR.replace('77}', '5}'))
        self.assertEqual(s['nr_secondary'], ['77', '5'])
        self.assertEqual(s['registration'], 'ROAMING')

    def test_primary_nr(self):
        s = self.parse(INFO.replace('=LTE', '=NR'), NR.replace('Secondary', 'Primary'))
        self.assertEqual(s['mode'], 'NR registration')
        self.assertEqual(s['nr_primary'], ['77'])

    def test_conflicting(self):
        self.assertEqual(self.parse(channels=NR.replace('Secondary', 'Primary'))['mode'], 'conflicting readings')

    def test_bad_band(self):
        for b in ('0', '-1', '2147483647', 'FILTER_SENTINEL', '77junk'):
            s = self.parse(channels=NR.replace('77}', b+'}'))
            self.assertEqual(s['nr_secondary'], ['?'])

    def test_duplicate(self):
        self.assertEqual(self.parse(INFO + ', '+INFO)['mode'], 'no registration evidence')

    def test_ignore_other_roles(self):
        self.assertFalse(self.parse(channels=NR.replace('SecondaryServing', 'Unknown'))['nr_secondary'])
        self.assertFalse(self.parse(channels=NR.replace('=NR', '=LTE'))['nr_secondary'])

    def test_no_logs(self):
        r = fixture(channels=LTE).replace('  Phone Id=1\n'+BAD+'\n', '')
        self.assertEqual(radio._parse(filtered(r))['nr_secondary'], [])

    def test_ambiguous_or_missing(self):
        for data in (fixture().split('  Phone Id=1')[0], FILTER_SENTINEL,
                     fixture().replace('  Phone Id=0', '  Phone Id=1'), fixture().replace('mServiceState=', 'wrong='),
                     fixture().replace('  Phone Id=0', 'Phone Id=0\nPhone Id=0')):
            with self.assertRaises(radio.Stop) as exc:
                radio._parse(filtered(data))
            self.assertNotIn(FILTER_SENTINEL, str(exc.exception))


CONTEXT = 'OBS 1 111.0 present unknown no yes off'
DEVICE_LIST = 'List of devices attached\nSYNTHETIC device transport_id:4'
FILTERED = """BEGIN0
mServiceState=
NetworkRegistrationInfo{
domain=PS
transportType=WWAN
registrationState=HOME
accessNetworkTechnology=LTE
nrState=****
mPhysicalChannelConfigs=
mConnectionStatus=PrimaryServing,
mNetworkType=LTE,
mConnectionStatus=SecondaryServing,
mNetworkType=NR,
END0"""


class Transport(unittest.TestCase):
    def test_run(self):
        def fake(cmd, input, **kwargs):
            if cmd == ['adb', '-d', 'get-serialno']:
                out = 'SYNTHETIC'
            elif cmd == ['adb', 'devices', '-l']:
                out = DEVICE_LIST
            else:
                self.assertEqual(cmd, ['adb', '-t', '4', 'shell', '-T', 'sh -s'])
                out = {radio._CONTEXT: CONTEXT, radio._SCRIPT: FILTERED}[input.decode()]
            return subprocess.CompletedProcess(cmd, 0, out.encode(), b'')

        with patch.object(subprocess, 'run', side_effect=fake), patch.object(radio.time, 'sleep') as sleep:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                radio.run()
        result = output.getvalue()
        self.assertNotIn('SYNTHETIC', result)
        self.assertIn('NSA secondary reported=6', result)
        self.assertEqual(result.count('NR-S=n?'), 6)
        self.assertEqual([args[0] for args, _ in sleep.call_args_list], [5] * 5)

    def test_ambiguous_devices(self):
        for listing in ('', DEVICE_LIST.replace('device ', 'offline '),
                        DEVICE_LIST + '\nSYNTHETIC device transport_id:5',
                        DEVICE_LIST + '\nOTHER device transport_id:4'):
            with patch.object(radio, 'adb', side_effect=['SYNTHETIC', listing]), self.assertRaises(radio.Stop):
                radio.target()

    def test_switch_or_reboot(self):
        device = ('SYNTHETIC', '4')
        for current, context in [
            (('SYNTHETIC', '5'), CONTEXT),
            (('OTHER', '4'), CONTEXT),
            (device, CONTEXT.replace('OBS 1', 'OBS 2')),
            (device, CONTEXT.replace('111.0', '1.0')),
            (device, CONTEXT.replace('present', 'blank')),
        ]:
            with patch.object(radio, 'target', side_effect=[device, current]), patch.object(
                radio, 'read', side_effect=[CONTEXT, CONTEXT, FILTERED, context]
            ), contextlib.redirect_stdout(io.StringIO()) as output, self.assertRaises(radio.Stop):
                radio.run()
            self.assertNotIn('NR-S=', output.getvalue())


def synthetic_tree(bands=()):
    tree = policy.ET
    root = tree.Element('example')
    initial = tree.SubElement(root, 'initial')
    for number in range(20):
        tree.SubElement(initial, 'rf_band_list', name=f'example{number}')
    group = tree.SubElement(initial, 'rf_band_list', name=policy.TARGET)
    for radio_type, values in [('lte', (2, 4, 5, 12, 66)), ('nr5g_nsa', bands),
                               ('nr5g_sa', ()), ('nr5g_nrdc', ())]:
        node = tree.SubElement(group, radio_type + '_bands', base='none')
        if values:
            tree.SubElement(node, 'include').text = ' '.join(str(n - 1) for n in values)
    return tree.tostring(root)


class Policy(unittest.TestCase):
    def test_scope(self):
        stock = synthetic_tree()
        candidate = synthetic_tree((5, 77))
        policy.compare(stock, candidate)
        for changed in [stock, synthetic_tree((77, 5)), candidate.replace(b'example1"', b'other"')]:
            with self.assertRaises(ValueError):
                policy.compare(stock, changed)

    def test_reject_unrecognized_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'example'
            path.write_bytes(synthetic_tree())
            with self.assertRaises(ValueError):
                policy.read_local(path, policy.STOCK)


if __name__ == '__main__':
    unittest.main()
