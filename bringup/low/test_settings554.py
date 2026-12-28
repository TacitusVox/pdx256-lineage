# SPDX-License-Identifier: Apache-2.0
"""Run python3 -B -m unittest discover -s . -p test_settings554.py here with JDK 17+."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

if __package__:
    from . import settings554 as s
else:
    import settings554 as s

_SCREEN = """<?xml version="1.0" encoding="UTF-8"?>
<!-- retain this comment -->
<PreferenceScreen xmlns:android="http://schemas.android.com/apk/res/android"
    xmlns:settings="http://schemas.android.com/apk/res-auto"
    android:key="network_provider_and_internet_screen">
    <Preference android:key="existing" settings:controller="app.Original" />
</PreferenceScreen>
"""
_BASE = """public abstract class BasePreferenceController {
    public static final int AVAILABLE_UNSEARCHABLE=1, DISABLED_FOR_USER=4, UNSUPPORTED_ON_DEVICE=3;
    protected final android.content.Context mContext;
    public final String key;
    public BasePreferenceController(android.content.Context c,String k) { mContext=c; key=k; }
    public String getPreferenceKey() { return key; }
    public void updateState(androidx.preference.Preference preference) {}
    public abstract int getAvailabilityStatus();
    public abstract int getSliceHighlightMenuRes();
    public boolean isSliceable() { return true; }
    public final boolean isAvailable() { return getAvailabilityStatus()==AVAILABLE_UNSEARCHABLE; }
}"""


def fixture(top: Path) -> Path:
    """Create a new synthetic project with just the input files stage() requires."""
    project = Path(top) / s.PROJECT
    inputs = {
        s.SCREEN: _SCREEN,
        'AndroidManifest.xml': """<manifest xmlns:android="http://schemas.android.com/apk/res/android">
          <uses-permission android:name="android.permission.WRITE_SECURE_SETTINGS"/>
        </manifest>""",
        'Android.bp': """android_library { name: "Settings-core", srcs: ["src/**/*.java"],
            resource_dirs: ["res"] }
          android_app { name: "Settings", static_libs: ["Settings-core"],
            optimize: { proguard_flags_files: ["proguard.flags"] } }""",
        'proguard.flags': '-keep class * extends com.android.settings.core.BasePreferenceController { *; }',
        s.NETWORK + 'NetworkDashboardFragment.java':
            'int getPreferenceScreenResId() { return R.xml.network_provider_internet; }',
        s.NETWORK + 'NetworkDashboardScreen.kt': 'override fun hasCompleteHierarchy() = false',
        'src/com/android/settings/core/BasePreferenceController.java':
            'package com.android.settings.core;\n' + _BASE,
    }
    for name, body in inputs.items():
        file = project / name
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open('x', encoding='utf-8') as handle:
            handle.write(body)
    return project


_STUBS = {
    'android.os.Build': """public class Build {
        public static String PRODUCT="lineage_pdx256_r42",DEVICE="pdx256_r42",MODEL="XQ-FS72";
    }""",
    'android.os.UserHandle': """public class UserHandle {
        public static final int USER_SYSTEM=0;
        public static int user;
        public static int myUserId() { return user; }
    }""",
    'android.os.UserManager': """public class UserManager {
        public static final String DISALLOW_CONFIG_MOBILE_NETWORKS="no_config_mobile_networks";
        public boolean blocked, admin=true, error;
        public boolean isAdminUser() { return admin; }
        public boolean hasUserRestriction(String name) {
            if (!DISALLOW_CONFIG_MOBILE_NETWORKS.equals(name)) throw new AssertionError(name);
            if (error) throw new SecurityException();
            return blocked;
        }
    }""",
    'android.content.ContentResolver': """public class ContentResolver {
        public boolean reject, refuse, failRead, stale;
        public int writes;
        public String value;
    }""",
    'android.content.Context': """public class Context {
        public final ContentResolver resolver=new ContentResolver();
        public android.os.UserManager users=new android.os.UserManager();
        public int user;
        public int getUserId() { return user; }
        public <T> T getSystemService(Class<T> c) { return c.cast(users); }
        public ContentResolver getContentResolver() { return resolver; }
    }""",
    'android.provider.Settings': """import android.content.ContentResolver;
    public class Settings {
        public static class Global {
            static void verify(String key) {
                if (!"pdx256_low30_enabled".equals(key)) throw new AssertionError(key);
            }
            public static String getString(ContentResolver r,String key) {
                verify(key);
                if (r.failRead) throw new SecurityException();
                return r.value;
            }
            public static boolean putInt(ContentResolver r,String key,int value) {
                verify(key);
                r.writes++;
                if (r.refuse) throw new SecurityException();
                if (r.reject) return false;
                if (!r.stale) r.value=String.valueOf(value);
                return true;
            }
        }
    }""",
    'androidx.preference.Preference': """public class Preference {
        public interface OnPreferenceChangeListener {
            boolean onPreferenceChange(Preference preference, Object newValue);
        }
        public String key="pdx256_low30_enabled";
        public int summary;
        public String getKey() { return key; }
        public void setSummary(int id) { summary=id; }
    }""",
    'androidx.preference.ListPreference': """public class ListPreference extends Preference {
        public String value;
        public void setValue(String v) { value=v; }
    }""",
    'com.android.settings.R': """public class R {
        public static class string {
            public static final int menu_key_network=9, pdx256_low30_stock_summary=10,
                pdx256_low30_delay_summary=11, pdx256_low30_suppress_summary=12;
        }
    }""",
    'check.Exercise': """import android.os.Build;
    import android.os.UserHandle;
    import androidx.preference.Preference;
    import androidx.preference.ListPreference;
    import com.android.settings.network.Pdx256Low30PreferenceController;
    public class Exercise {
        static void denied(Pdx256Low30PreferenceController ctl,android.content.ContentResolver r) {
            int writes=r.writes;
            assert !ctl.isAvailable();
            var list=new ListPreference();
            ctl.updateState(list);
            assert list.value==null && list.summary==0;
            for (String value : new String[]{"0", "1", "2"}) {
                assert !ctl.onPreferenceChange(list,value);
            }
            assert r.writes==writes;
        }
        static void selected(ListPreference list, String value) {
            assert value.equals(list.value);
            assert list.summary==10+Integer.parseInt(value);
        }
        public static void main(String[] args) {
            var c=new android.content.Context();
            var r=c.resolver;
            var p=new Pdx256Low30PreferenceController(c);
            var list=new ListPreference();
            assert p.isAvailable() && !p.isSliceable();
            assert p.key.equals("pdx256_low30_enabled");
            p.updateState(list);
            selected(list,"0");
            assert r.writes==0 && r.value==null;
            for (String expected : new String[]{"0","1","2"}) {
                r.value=expected;
                p.updateState(list);
                selected(list,expected);
            }
            for (var invalid : new String[]{"01"," 1","true","3","+2"," 2","02","1 ","","-1"}) {
                r.value=invalid;
                p.updateState(list);
                selected(list,"0");
                assert !p.onPreferenceChange(list,invalid);
            }
            assert !p.onPreferenceChange(list,null);
            assert !p.onPreferenceChange(list,Boolean.TRUE);
            assert !p.onPreferenceChange(list,Integer.valueOf(2));
            assert !p.onPreferenceChange(new Preference(),"2");
            assert !p.onPreferenceChange(null,"1");
            list.key="other";
            assert !p.onPreferenceChange(list,"2");
            list.key=p.key;
            assert r.writes==0;
            for (String value : new String[]{"1","2","0","2","1","0"}) {
                int writes=r.writes;
                assert p.onPreferenceChange(list,value);
                selected(list,value);
                assert r.value.equals(value) && r.writes==writes+1;
                var other=new ListPreference();
                new Pdx256Low30PreferenceController(c).updateState(other);
                selected(other,value);
                assert r.writes==writes+1;
            }
            r.stale=true;
            assert !p.onPreferenceChange(list,"1");
            r.stale=false;
            r.reject=true;
            assert !p.onPreferenceChange(list,"2");
            r.reject=false;
            r.refuse=true;
            assert !p.onPreferenceChange(list,"1");
            r.refuse=false;
            selected(list,"0");
            r.failRead=true;
            assert !p.onPreferenceChange(list,"2");
            p.updateState(list);
            selected(list,"0");
            r.failRead=false;
            p.updateState(list);
            selected(list,"2");
            c.users.blocked=true; denied(p,r); c.users.blocked=false;
            c.users.error=true; denied(p,r); c.users.error=false;
            c.users.admin=false; denied(p,r); c.users.admin=true;
            c.user=10; denied(p,r); c.user=0;
            UserHandle.user=10; denied(p,r); UserHandle.user=0;
            Build.PRODUCT="other"; denied(p,r); Build.PRODUCT="lineage_pdx256_r42";
            Build.DEVICE="other"; denied(p,r); Build.DEVICE="pdx256_r42";
            Build.MODEL="other"; denied(p,r); Build.MODEL="XQ-FS72";
            assert p.isAvailable();
            c.users=null; denied(p,r);
        }
    }""",
}


class Settings554Test(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.top = self.tmp / 'rom'
        self.project = fixture(self.top)
        self.out = self.tmp / 'overlay'

    def test_overlay(self):
        original = {k: (self.project / k).read_bytes() for k in s.INPUTS}
        self.out.mkdir()
        report = s.stage(self.top, self.out)
        self.assertNotIn(str(self.tmp), json.dumps(report))
        self.assertFalse(report['default_on'])
        self.assertEqual('stock', report['default_mode'])
        self.assertEqual(report['values'], {'0':'stock','1':'delay','2':'suppress'})
        files = {p.relative_to(self.out).as_posix() for p in self.out.rglob('*') if p.is_file()}
        self.assertEqual(files, set(s.OUTPUTS))
        self.assertEqual(original, {k: (self.project / k).read_bytes() for k in s.INPUTS})
        for k in files:
            digest = hashlib.sha256((self.out / k).read_bytes()).hexdigest()
            self.assertEqual(report['output_sha256'][k], digest)
        xml = (self.out / s.SCREEN).read_text()
        self.assertIn('retain this comment', xml)
        existing, low = ET.fromstring(xml)
        self.assertEqual(existing.get(s._ANDROID + 'key'), 'existing')
        self.assertEqual(low.tag, 'androidx.preference.ListPreference')
        self.assertEqual(low.get(s._APP + 'controller'), s.CONTROLLER)
        self.assertEqual(low.get(s._APP + 'isPreferenceVisible'), 'false')
        self.assertEqual(low.get(s._ANDROID + 'title'), '@string/pdx256_low30_title')
        self.assertEqual(low.get(s._ANDROID + 'entries'), '@array/pdx256_low30_entries')
        self.assertEqual(low.get(s._ANDROID + 'entryValues'), '@array/pdx256_low30_values')
        self.assertEqual(low.get(s._ANDROID + 'key'), 'pdx256_low30_enabled')
        self.assertEqual(low.get(s._ANDROID + 'persistent'), 'false')
        strings = ET.parse(self.out / 'res/values/pdx256_low30.xml')
        text = {el.get('name'): el.text for el in strings.findall('string')}
        self.assertEqual(text['pdx256_low30_title'], 'Modem LOW hint')
        self.assertEqual(report['visible_title'], text['pdx256_low30_title'])
        entries = strings.find("string-array[@name='pdx256_low30_entries']")
        values = strings.find("string-array[@name='pdx256_low30_values']")
        self.assertEqual([x.text for x in values], ['0','1','2'])
        self.assertEqual(values.get('translatable'), 'false')
        keys = [el.text.removeprefix('@string/') for el in entries]
        self.assertEqual([text[k] for k in keys], ['Stock','30-second delay','Suppress LOW'])
        for k in keys:
            self.assertTrue(text[k+'_summary'].startswith(text[k]))

    def test_reject_collisions(self):
        for path in [self.project, self.project / 'new', self.top]:
            with self.assertRaises(ValueError):
                s.stage(self.top, path)
        self.assertFalse((self.project / 'new').exists())
        with self.assertRaises(TypeError):
            s.stage(self.top, self.out, 'false')
        with self.assertRaises(ValueError):
            s.stage(self.top, self.out, True)
        s.stage(self.top, self.out)
        with self.assertRaises(ValueError):
            s.stage(self.top, self.out)
        (self.project / s.OUTPUTS[2]).write_text('occupied')
        with self.assertRaises(ValueError):
            s.stage(self.top, self.tmp / 'other')

    def test_unrecognized_inputs(self):
        for name, body in [
            ('AndroidManifest.xml', '<manifest/>'),
            ('Android.bp', ''),
            (s.SCREEN, _SCREEN.replace('existing', s.KEY)),
            (s.SCREEN, '<PreferenceScreen/>'),
            (s.INPUTS[3], 'return R.xml.other;'),
            (s.INPUTS[4], 'override fun hasCompleteHierarchy() = true'),
            (s.INPUTS[5], 'class AnotherController {}'),
            (s.INPUTS[6], '# -keep class * extends com.android.settings.core.BasePreferenceController { *; }'),
        ]:
            with self.subTest(name=name):
                f = self.project / name
                original = f.read_bytes()
                f.write_text(body)
                with self.assertRaises(ValueError):
                    s.stage(self.top, self.out)
                self.assertFalse(self.out.exists())
                f.write_bytes(original)

    def test_controller(self):
        # The Java launcher can include the compiler module even without a javac binary.
        compile_cmd = ['javac'] if shutil.which('javac') else [
            'java', '-m', 'jdk.compiler/com.sun.tools.javac.Main']
        stubs = self.tmp / 'stubs'
        for cls, body in _STUBS.items():
            name = stubs / (cls.replace('.', '/') + '.java')
            name.parent.mkdir(parents=True, exist_ok=True)
            name.write_text('package ' + cls.rpartition('.')[0] + ';\n' + body)
        overlay = self.out
        s.stage(self.top, overlay)
        classes = self.tmp / 'classes'
        subprocess.run([*compile_cmd, '-source', '17', '-target', '17', '-Xlint:-options',
                        '-proc:none', '-d', classes, *stubs.rglob('*.java'),
                        self.project / s.INPUTS[5], overlay / s.OUTPUTS[2]],
                       check=True, timeout=60)
        subprocess.run(['java', '-ea', '-cp', classes, 'check.Exercise'], check=True, timeout=30)


if __name__ == '__main__':
    unittest.main()
