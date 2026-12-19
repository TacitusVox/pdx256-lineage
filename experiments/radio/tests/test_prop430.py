"""Test the one-line guest build property change using synthetic inputs."""
import unittest
from prop430 import change, LIMIT


class BuildPropTest(unittest.TestCase):
    addition = b'ro.telephony.default_network=26\n'
    before = b'# Generated header\nro.system_ext.build.version.sdk=36\n'

    def reject(self, *samples):
        for i, data in enumerate(samples):
            with self.subTest(index=i):
                with self.assertRaises(ValueError) as error:
                    change(data)
                self.assertRegex(str(error.exception), r'^[a-z_]+$')

    def test_preserve_bytes(self):
        old = self.before + (
            '  # ro.telephony.default_network=9\n\n'
            '  ro.brand = Téléphone #x=1\n'
            'a-b.c:@d=\n'
            'ro.telephony.default_network_extra=42\n'
            'value=ro.telephony.default_network=3\n\n'
        ).encode()
        self.assertEqual(change(old), old + self.addition)
        self.assertEqual(change(old.rstrip(b'\n')), old.rstrip(b'\n') + b'\n' + self.addition)
        self.reject(change(old))

    def test_no_replacement(self):
        key = b'ro.telephony.default_network'
        self.reject(*(self.before + b'  ' + key + suffix for suffix in (
            b'=26', b'=9,9', b' = 0', b'=', b'?=9', b' ?= 9', b' ? = 9',
            b':=9', b'+=9', b'\t=9', b'=9\n' + key + b'=26'
        )))

    def test_reject_directives_and_ambiguous_syntax(self):
        self.reject(*(self.before + line for line in (
            b'import /vendor/build.prop', b' import /path=x', b'import foo bar.*',
            b'orphan', b'x y=1', b'x?=3', b'foo..bar=1', b'=0', b'foo.=1',
            b'x=1\nx = 1', b'x=1\nx=2', b'foo=\\', b'x=1\\  \ny=2',
            b' # comment\\\nx=2'
        )))

    def test_controls_and_encoding(self):
        self.reject(*(self.before + b'x=1' + char for char in (
            b'\0', b'\t', b'\r\n', b'\r', b'\x1b', b'\x7f', b'\xff', b'\xc2\x85',
            '\u2028'.encode(), '\u2029'.encode(), '\ufeff'.encode()
        )))

    def test_limits(self):
        exact = b'k=' + b'x' * (LIMIT - 3 - len(self.addition))
        self.assertEqual(len(change(exact)), LIMIT)
        self.reject(None, b'', bytearray(self.before), 'k=v', b'  \n\n', b'# only',
                    exact + b'x', b'k=' + b'x' * LIMIT)

    def test_diagnostics_do_not_repeat_contents(self):
        with self.assertRaises(ValueError) as cm:
            change(self.before + b'bad name=private')
        self.assertNotIn('private', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
