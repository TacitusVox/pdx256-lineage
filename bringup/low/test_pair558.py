# SPDX-License-Identifier: Apache-2.0
"""Compile the generated controller and real telephony sources against one simulated store."""
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

import assets554
import settings554 as ui
import test_settings554 as uit
from host.check import STUBS, TELE


def _source(name):
    archive = getattr(globals().get('__loader__'), 'archive', None)
    if archive:
        with zipfile.ZipFile(archive) as z:
            return z.read('host/' + name)
    return (Path(__file__).resolve().parent / 'host' / name).read_bytes()


def _shared_stubs():
    # Keep telephony's real observer simulation for both Settings and the monitors.
    stubs = dict(STUBS)
    for name, body in uit._STUBS.items():
        if not name.startswith('check.'):
            stubs.setdefault(name, body)
    stubs['android.content.Context'] = stubs['android.content.Context'].replace(
        'public final ContentResolver resolver=new ContentResolver();', """
        public final ContentResolver resolver;
        public Context() { this(new ContentResolver()); }
        public Context(ContentResolver r) { resolver = r; }
        public final android.os.UserManager users = new android.os.UserManager();
        public int getUserId() { return 0; }
        """).replace('for(Object s:services.values())', """
        if (cls == android.os.UserManager.class) return cls.cast(users);
        for (Object s : services.values())""")
    stubs['android.provider.Settings'] = stubs['android.provider.Settings'].replace(
        'public static String getString(', """
        public static int writes;
        public static boolean putInt(android.content.ContentResolver r, String k, int value) {
            if (!"pdx256_low30_enabled".equals(k)) throw new AssertionError("wrong preference key");
            if (value < 0 || value > 2) throw new AssertionError("wrong preference value");
            writes++;
            r.set(k, value);
            return true;
        }
        public static String getString(""")
    return stubs


class IntegrationTest(unittest.TestCase):
    def test_shared_setting_to_both_monitors(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='pdx558-pair-'))).resolve()
        project = uit.fixture(work / 'rom')
        ui.stage(work / 'rom', work / 'overlay')
        files = [project / ui.INPUTS[5], work / 'overlay' / ui.OUTPUTS[2]]
        for name, body in _shared_stubs().items():
            path = work / 'stubs' / (name.replace('.', '/') + '.java')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('package ' + name.rpartition('.')[0] + ';\n' + body + '\n',
                            encoding='utf-8')
            files.append(path)
        for name, body in {**assets554.telephony(), 'Exercise.java': _source('Exercise.java'),
                           'Integration.java': _source('Integration.java')}.items():
            path = work / name
            path.write_bytes(body)
            files.append(path)
        classes = work / 'classes'
        classes.mkdir()
        subprocess.run(['java', '-XX:TieredStopAtLevel=1', '-m', 'jdk.compiler/com.sun.tools.javac.Main',
                        '-source', '17', '-target', '17', '-Xlint:-options', '-encoding', 'UTF-8',
                        '-proc:none', '-classpath', classes, '-sourcepath', classes, '-d', classes,
                        *files], cwd=work, check=True, timeout=90)
        subprocess.run(['java', '-ea', '-cp', classes, TELE + '.Integration'],
                       cwd=work, check=True, timeout=45)


if __name__ == '__main__':
    unittest.main()
