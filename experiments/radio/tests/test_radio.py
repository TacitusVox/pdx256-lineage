# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic checks for the optional framework radio integration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

import check_radio as check

RADIO = Path(__file__).resolve().parents[1]
NS = '{http://schemas.android.com/apk/res/android}'


class Source(unittest.TestCase):
    def test_overlays(self):
        recipe = (RADIO / 'radio.mk').read_text()
        for relative, name, target, resource, value in (
            ('overlay', 'Pdx256ImsMmTelOverlay', 'com.android.phone',
             'string/config_ims_mmtel_package', '@string/config_ims_mmtel_package'),
            ('volte', 'Pdx256VoLteFrameworkOverlay', 'android',
             'bool/config_device_volte_available', '@bool/config_device_volte_available'),
            ('volte/carrier', 'Pdx256VoLteCarrierOverlay', 'com.android.carrierconfig',
             'xml/vendor', '@xml/pdx256_volte'),
        ):
            tree = RADIO / relative
            manifest = ET.parse(tree / 'AndroidManifest.xml').getroot()
            self.assertEqual(manifest.find('application').get(NS+'hasCode'), 'false')
            self.assertEqual(manifest.find('overlay').get(NS+'targetPackage'), target)
            self.assertEqual(manifest.find('overlay').get(NS+'isStatic'), 'true')
            self.assertIn(f'name: "{name}"', (tree / 'Android.bp').read_text())
            self.assertIn(name, recipe)
            item, = ET.parse(tree / 'res/xml/overlays.xml').getroot()
            self.assertEqual(item.attrib, {'target': resource, 'value': value})
        flag, = ET.parse(RADIO / 'volte/res/values/config.xml').getroot()
        self.assertEqual((flag.tag, flag.get('name'), flag.text),
                         ('bool', 'config_device_volte_available', 'true'))

    def test_scope(self):
        root = ET.parse(RADIO / 'volte/carrier/res/xml/pdx256_volte.xml').getroot()
        self.assertEqual(root.tag, 'carrier_config_list')
        config, = root
        self.assertEqual(config.tag, 'carrier_config')
        self.assertEqual(config.attrib, {})     # an entry with a carrier would hold for that carrier only
        rule, = config
        self.assertEqual(rule.tag, 'boolean')
        self.assertEqual(rule.attrib, {'name': 'carrier_volte_available_bool', 'value': 'true'})
        recipe = (RADIO / 'radio.mk').read_text()
        gate = 'ifeq ($(PDX256_EMPTY_VENDOR_CARRIER_CONFIG_VERIFIED),true)'
        self.assertIn(gate + '\nPRODUCT_PACKAGES += Pdx256VoLteCarrierOverlay\nendif', recipe)
        for key, value in {**check.PROPERTIES, 'persist.dbg.volte_avail_ovr': '1'}.items():
            self.assertIn(f'{key}={value}', recipe)
        for name in ('persist.dbg.wfc_avail_ovr', 'persist.dbg.vt_avail_ovr'):
            self.assertNotIn(name, recipe)
        for module in ('qtiaudiohalvendorextn', 'libaudiohalvendorextn'):
            self.assertIn(module, recipe)
        for makefile in (RADIO.parents[1] / 'device/sony/pdx256_r42').glob('*.mk'):
            self.assertNotIn('radio.mk', makefile.read_text())


class Layout(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def put(self, path, value):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(value)

    def test_carrier_source(self):
        vendor = 'res/xml/vendor.xml'
        empty = '<carrier_config_list/>'
        self.put(vendor, empty)
        check.carrier_config(self.root)
        self.put(vendor, '<carrier_config_list><carrier_config/></carrier_config_list>')
        with self.assertRaises(ValueError):
            check.carrier_config(self.root)
        self.put(vendor, empty)
        self.put('res/xml-en/vendor.xml', empty)
        with self.assertRaises(ValueError):
            check.carrier_config(self.root)
        (self.root / 'res/xml-en/vendor.xml').unlink()
        check.carrier_config(self.root)

    def fixture(self):
        for path in check.FILES:
            self.put(path, 'fixture')
        for short, package, types in [('ims', check.IMS, ('FULL', 'SYSTEM')),
                                      ('qti-audio', check.QTI, ('SYSTEM',))]:
            rules = ''.join(f'<install-in user-type="{t}"/>' for t in types)
            self.put(f'etc/sysconfig/pdx256-{short}-users.xml',
                     f'<config><install-in-user-type package="{package}">{rules}</install-in-user-type></config>')
        grants = ''.join(f'<permission name="{p}"/>' for p in check.GRANTS)
        self.put('etc/permissions/pdx256-ims-privapp.xml',
                 f'<permissions><privapp-permissions package="{check.IMS}">{grants}</privapp-permissions></permissions>')
        self.put('etc/init/qtiaudiohalvendorextn.rc', '\n'.join(check.SERVICE))
        self.put('etc/build.prop', 'ro.telephony.default_network=26\nro.audio.ihaladaptervendorextension_enabled=true\n')

    def test_complete(self):
        self.fixture()
        check.system_ext(self.root)

    def test_reject_changes(self):
        for path, text in (
            ('etc/build.prop', 'ro.telephony.default_network=26\n'),
            ('etc/init/qtiaudiohalvendorextn.rc', 'user root\n'),
            ('etc/sysconfig/pdx256-qti-audio-users.xml', '<config/>'),
            ('etc/permissions/pdx256-ims-privapp.xml', '<permissions/>'),
            ('lib64/libaudiohalvendorextn.so', ''),
        ):
            with self.subTest(path=path):
                self.fixture()
                with (self.root / path).open('a' if path == 'etc/build.prop' else 'w') as file:
                    file.write(text)
                with self.assertRaises((ValueError, ET.ParseError)):
                    check.system_ext(self.root)

    def test_the_list_may_name_the_telephony_service(self):
        block = ('<privapp-permissions package="{}"><permission name="android.permission.{}"/>'
                 '</privapp-permissions></permissions>').format
        name = 'etc/permissions/pdx256-ims-privapp.xml'
        self.fixture()
        text = (self.root / name).read_text()
        self.put(name, text.replace('</permissions>', block(check.QTI, 'MODIFY_AUDIO_ROUTING')))
        check.system_ext(self.root)
        for package, permission in ((check.QTI, 'MODIFY_PHONE_STATE'), ('org.example', 'MODIFY_AUDIO_ROUTING'),
                                    (check.IMS, 'MODIFY_AUDIO_ROUTING')):
            with self.subTest(package=package, permission=permission):
                self.put(name, text.replace('</permissions>', block(package, permission)))
                with self.assertRaises(ValueError):
                    check.system_ext(self.root)

    def test_qti_privileged_rejected(self):
        self.fixture()
        self.put('etc/permissions/pdx256-qti-audio-privapp.xml', '<permissions/>')
        with self.assertRaises(ValueError):
            check.system_ext(self.root)
