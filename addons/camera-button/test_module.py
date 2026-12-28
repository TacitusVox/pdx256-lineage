#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The add-on's scripts, in every shell at hand.

MAGISK_BUSYBOX=/path names Magisk's own busybox; with it the scripts run in
the shell they get on the phone.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parent / "module"
APP = "system/product/app/Pdx256CameraButton/Pdx256CameraButton.apk"
OVERLAY = "system/product/overlay/Pdx256CameraButtonOverlay.apk"
OLD = 1199145600  # 1 January 2008, the date of all files in the zip
SHELLS = {name: [path] for name in ("mksh", "dash") if (path := shutil.which(name))}
if "MAGISK_BUSYBOX" in os.environ:
    SHELLS["magisk"] = [os.environ["MAGISK_BUSYBOX"], "ash"]
elif busybox := shutil.which("busybox"):
    SHELLS["busybox"] = [busybox, "ash"]


class Phone:
    """Starts the add-on's scripts as Magisk does and reads the files it reads."""

    def __init__(self, base: Path, shell: list[str]) -> None:
        self.module, self.shell, self.up = base / "add on", shell, base / "up"
        self.root = base / "root"
        self.root.mkdir()
        shutil.copytree(MODULE, self.module)
        for name in (APP, OVERLAY):
            (self.module / name).parent.mkdir(parents=True)
            (self.module / name).write_text("a package")
            os.utime(self.module / name, (OLD, OLD))
        tools = base / "bin"
        tools.mkdir()
        (tools / "getprop").write_text(
            f'#!/bin/sh\n[ $# = 0 ] && echo "[ro.product.vendor.device]: [pdx256]"\n'
            f'[ "$1" = sys.boot_completed ] && cat "{self.up}" 2>/dev/null\n')
        (tools / "getprop").chmod(0o755)
        self.path = {"PATH": f"{tools}:/usr/bin:/bin", "ASH_STANDALONE": "1"}

    def has(self, name: str) -> bool:
        return (self.module / name).exists()

    def run(self, script: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen([*self.shell, self.module / script], env=self.path, cwd="/")

    def begin(self) -> bool:
        """The early part of a start. True if the add-on is in use in it."""
        self.up.unlink(missing_ok=True)
        if self.has("disable"):
            return False
        assert self.run("post-fs-data.sh").wait(5) == 0
        assert self.has(APP) and not self.has("skip_mount"), "Android would forget the app's switch"
        return self.has(OVERLAY) and not self.has("disable")

    def finish(self) -> None:
        self.up.write_text("1\n")
        if not self.has("disable"):
            assert self.run("service.sh").wait(5) == 0

    def told(self) -> str:
        """What the Magisk app shows in front of the add-on's own description."""
        ours, shown = (MODULE / "module.prop").read_text(), (self.module / "module.prop").read_text()
        head, about = ours.split("description=")
        assert shown.startswith(head + "description=") and shown.endswith(about), shown
        return shown[len(head + "description="):len(shown) - len(about)]

    def install(self) -> str:
        """Read customize.sh into a shell, as Magisk's installer does. The phone's folders are in `root`."""
        script = re.sub(r'(?<=[\s"])/(?=(data|product|odm|system/framework)/)', f"{self.root}/",
                        (MODULE / "customize.sh").read_text())
        (self.root / "customize.sh").write_text(script)
        installer = ('ui_print() { echo "$1"; }; abort() { echo "$1"; exit 1; }; '
                     f'MODPATH="{self.module}"; . "{self.root}/customize.sh"')
        return subprocess.run([*self.shell, "-c", installer], env=self.path, cwd="/", check=True,
                              stdout=subprocess.PIPE, text=True).stdout

    def put(self, name: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("key 766 CAMERA\n")
        return path


@unittest.skipUnless(SHELLS, "needs mksh, dash, busybox or MAGISK_BUSYBOX")
class ScriptTests(unittest.TestCase):
    def phones(self):
        for name, shell in SHELLS.items():
            with self.subTest(shell=name), tempfile.TemporaryDirectory() as folder:
                yield Phone(Path(folder), shell)

    def test_an_update_is_read_anew(self) -> None:
        for phone in self.phones():
            phone.put("system/framework/org.lineageos.platform-res.apk")
            cache = "data/system/package_cache/0123abcd"
            old = phone.put(f"{cache}/Pdx256CameraButton-16-1234567")
            others = [phone.put(f"{cache}/{name}-16-1234567")
                      for name in ("Pdx256CameraButtonOverlay.apk", "Pdx256ModemSwitch", "SystemUI")]
            phone.install()
            self.assertFalse(old.exists(), "the app's folder will be dated 1971")
            self.assertTrue(all(path.exists() for path in others))
            for name in (APP, OVERLAY):
                self.assertGreater((phone.module / name).stat().st_mtime, time.time() - 60)
            old.unlink(missing_ok=True)
            phone.install()  # nothing to forget the first time

    def test_the_installer_does_not_promise_too_much(self) -> None:
        for phone in self.phones():
            phone.put("system/framework/org.lineageos.platform-res.apk")
            said = phone.install()
            self.assertIn("switches itself off", said)
            self.assertIn("does not know the button yet", said)
            phone.put("product/usr/keylayout/gpio-keys.kl")
            phone.put("product/app/Pdx256CameraButton/Pdx256CameraButton.apk")
            said = phone.install()
            self.assertIn("built in", said)
            self.assertNotIn("switches itself off", said)
            self.assertNotIn("does not know the button yet", said)
            phone.put("data/adb/modules/pdx256-camera-button/module.prop")
            said = phone.install()
            self.assertIn("switches itself off", said, "the app there is the add-on's own")
            self.assertNotIn("built in", said)

    def test_good_starts_leave_no_record(self) -> None:
        for phone in self.phones():
            for _ in range(3):
                self.assertTrue(phone.begin())
                phone.finish()
                self.assertFalse(phone.has("starting"))

    def test_the_record_stays_until_android_is_up(self) -> None:
        for phone in self.phones():
            phone.begin()
            service = phone.run("service.sh")
            self.addCleanup(service.kill)  # it waits for good if something is wrong
            time.sleep(0.5)
            self.assertIsNone(service.poll())
            self.assertTrue(phone.has("starting"))
            phone.up.write_text("1\n")
            self.assertEqual(0, service.wait(5))
            self.assertFalse(phone.has("starting"))

    def test_one_broken_start_costs_one_start_without_it(self) -> None:
        for phone in self.phones():
            for _ in range(3):
                self.assertTrue(phone.begin())
                self.assertFalse(phone.begin())
                phone.finish()
                self.assertTrue(phone.begin())
                phone.finish()

    def test_a_faulty_handler_never_breaks_two_starts_in_a_row(self) -> None:
        for phone in self.phones():
            used = []
            for _ in range(6):
                used.append(phone.begin())
                if not used[-1]:
                    phone.finish()
            self.assertEqual([True, False, True, False, False, False], used)
            self.assertTrue(phone.has("disable"))
            (phone.module / "disable").unlink()
            self.assertTrue(phone.begin(), "the owner can turn it on again")

    def test_the_magisk_app_says_when_it_is_not_in_use(self) -> None:
        """Otherwise a start without the add-on looks like an add-on that does not work."""
        for phone in self.phones():
            for _ in range(2):  # the modem cuts a start off
                self.assertTrue(phone.begin())
                self.assertEqual("", phone.told())
                self.assertFalse(phone.begin())
                # Still true if Magisk's safe mode then switches the add-on off.
                self.assertRegex(phone.told(), r"\A\[Not in use now, .* switched on here, the next restart .*\] \Z")
                phone.finish()
                self.assertTrue(phone.begin())
                self.assertEqual("", phone.told())
                phone.finish()
            phone.begin()
            phone.begin()
            phone.finish()
            phone.begin()
            self.assertFalse(phone.begin())
            self.assertRegex(phone.told(), r"\A\[It switched itself off: .*\] \Z")
            (phone.module / "disable").unlink()
            self.assertTrue(phone.begin())
            self.assertEqual("", phone.told())

    def test_it_can_be_switched_off_and_on_while_it_sits_out(self) -> None:
        for phone in self.phones():
            phone.begin()
            self.assertFalse(phone.begin())
            phone.finish()
            (phone.module / "disable").touch()
            self.assertFalse(phone.begin())
            (phone.module / "disable").unlink()
            self.assertTrue(phone.begin())


if __name__ == "__main__":
    unittest.main()
