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
