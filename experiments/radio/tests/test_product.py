# SPDX-License-Identifier: GPL-2.0-only
"""Keep public source references consistent without private inputs or Android."""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

RADIO = Path(__file__).resolve().parents[1]
ROOT = RADIO.parents[1]
TREE = ROOT / 'device/sony/pdx256_r42'
NS = '{http://schemas.android.com/apk/res/android}'


class Product(unittest.TestCase):
    def test_guest_scope(self):
        text = (TREE / 'lineage_pdx256_r42.mk').read_text()
        self.assertEqual(set(re.findall(r'^PRODUCT_BUILD_(\w+) := true$', text, re.M)),
                         {'SYSTEM_IMAGE','SYSTEM_EXT_IMAGE','PRODUCT_IMAGE'})
        for image in ('BOOT', 'INIT_BOOT', 'VENDOR_BOOT', 'RECOVERY', 'VENDOR', 'USERDATA'):
            self.assertIn(f'PRODUCT_BUILD_{image}_IMAGE := false', text)

    def test_no_vbmeta_that_the_bootloader_refuses(self):
        for makefile in TREE.glob('*.mk'):
            for line in makefile.read_text().splitlines():
                if not line.lstrip().startswith('#'):
                    self.assertNotRegex(line, 'disabled_flag|disable-ver', makefile.name)

    def test_properties(self):
        lines = [line for line in (TREE / 'product.prop').read_text().splitlines()
                 if line and not line.startswith('#')]
        names = [line.partition('=')[0] for line in lines]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(re.fullmatch(r'[a-z0-9_.]+=\S.*\S|[a-z0-9_.]+=\S', line) for line in lines))
        # All four processors, and never in a Make file, which would cut the value at its spaces.
        self.assertIn('persist.vendor.ssr.restart_level=mss adsp cdsp spss', lines)
        for makefile in TREE.glob('*.mk'):
            self.assertNotIn('ssr.restart_level', makefile.read_text())

    def test_copied_files_exist(self):
        copies = re.findall(r'(\S+):\$\(TARGET_COPY_OUT_PRODUCT\)/(\S+)', (TREE / 'device.mk').read_text())
        self.assertEqual([target for _, target in copies], ['etc/init/pdx256.rc', 'usr/keylayout/gpio-keys.kl'])
        for source, _ in copies:
            self.assertTrue((ROOT / source).is_file(), source)

    def test_private_modules(self):
        bp = (ROOT / 'vendor/pdx256_private_r45/Android.bp').read_text()
        modules = re.findall(r'name: "([^"]+)"', bp)
        targets = re.findall(r'pdx256_ims45_\w+', (TREE / 'device.mk').read_text())
        self.assertEqual(len(set(modules)), 6)
        self.assertCountEqual(modules, targets)

    def test_matrix(self):
        matrix = ET.parse(TREE/'framework_matrix.xml').getroot()
        self.assertEqual(matrix.get('type'), 'framework')
        hals = matrix.findall('hal')
        self.assertEqual(len(hals), 17)
        self.assertTrue(all(h.get('format') == 'aidl' and h.get('optional') == 'true' for h in hals))

    def test_voice_only(self):
        rro = RADIO/'overlay'
        manifest = ET.parse(rro/'AndroidManifest.xml').getroot()
        self.assertEqual(manifest.find('overlay').get(NS+'targetPackage'), 'com.android.phone')
        self.assertEqual(manifest.find('application').get(NS+'hasCode'), 'false')
        name = 'config_ims_mmtel_package'
        item, = ET.parse(rro/'res/xml/overlays.xml').getroot()
        self.assertEqual(item.attrib, {'target':'string/'+name, 'value':'@string/'+name})
        string, = ET.parse(rro/'res/values/config.xml').getroot()
        self.assertEqual((string.get('name'), string.text), (name, 'org.codeaurora.ims'))
