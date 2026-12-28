#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The add-on's scripts in every shell at hand, and its values.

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
import xml.etree.ElementTree as ElementTree
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULE = HERE / "module"
SHELLS = {name: [path] for name in ("mksh", "dash") if (path := shutil.which(name))}
if "MAGISK_BUSYBOX" in os.environ:
    SHELLS["magisk"] = [os.environ["MAGISK_BUSYBOX"], "ash"]
elif busybox := shutil.which("busybox"):
    SHELLS["busybox"] = [busybox, "ash"]
OVERLAYS = ("system/product/overlay/Pdx256Screen.apk", "system/system_ext/overlay/Pdx256VoLteCarrierOverlay.apk")
COPY = "system/product/etc/displayconfig/display_port_147.xml"
TABLE = "vendor/etc/displayconfig/display_id_147.xml"
LINEAGE = "system/framework/org.lineageos.platform-res.apk"
OLD = 1199145600  # 1 January 2008, the date of all files in the zip
POINT = "    <point>\n      <value>%s</value>\n      <nits>%s</nits>\n    </point>\n"


def table(*points: tuple[str, str]) -> str:
    return "<screenBrightnessMap>\n" + "".join(POINT % point for point in points) + "</screenBrightnessMap>\n"


SONYS = table(("0.0013", "1.0"), ("0.6464", "800.0"), ("1.0", "1500.0"))


class Phone:
    """Runs the add-on's scripts as Magisk does and reads the files it reads. `root` is the phone's /."""

    def __init__(self, base: Path, shell: list[str]) -> None:
        self.module, self.shell, self.up, self.root = base / "add on", shell, base / "up", base / "root"
        shutil.copytree(MODULE, self.module)
        for name in OVERLAYS:
            (self.module / name).parent.mkdir(parents=True)
            (self.module / name).write_text("a package")
            os.utime(self.module / name, (OLD, OLD))
        self.put(LINEAGE, "")
        self.put(TABLE, SONYS)
        self.names = "[ro.product.vendor.device]: [pdx256]"
        self.tools = base / "bin"
        self.tools.mkdir()
        self.path = {"PATH": f"{self.tools}:/usr/bin:/bin", "ASH_STANDALONE": "1"}

    def put(self, name: str, text: str) -> None:
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(text)

    def has(self, name: str) -> bool:
        return (self.module / name).exists()

    def run(self, script: str) -> subprocess.Popen[bytes]:
        (self.tools / "getprop").write_text(
            f'#!/bin/sh\n[ "$1" = sys.boot_completed ] && cat "{self.up}" 2>/dev/null\n')
        (self.tools / "getprop").chmod(0o755)
        return subprocess.Popen([*self.shell, self.module / script], env=self.path, cwd="/")

    def begin(self) -> bool:
        """The early part of a start. True if the add-on is in use in it."""
        self.up.unlink(missing_ok=True)
        if self.has("disable"):
            return False
        assert self.run("post-fs-data.sh").wait(5) == 0
        return not self.has("disable") and not self.has("skip_mount")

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

    def install(self) -> tuple[bool, str]:
        """Read customize.sh into a shell, as Magisk's installer does. True if it went through."""
        script = re.sub(r"(?<=[\s=])/(?=(vendor|system|product|data)/)", f"{self.root}/", (MODULE / "customize.sh").read_text())
        assert script.count(str(self.root)) == 4
        (self.root / "customize.sh").write_text(script)
        (self.tools / "getprop").write_text(f"#!/bin/sh\necho '{self.names}'\n")
        (self.tools / "getprop").chmod(0o755)
        installer = ('ui_print() { echo "$1"; }; abort() { echo "$1"; exit 1; }; '
                     'set_perm_recursive() { echo "rights: $*"; }; '
                     f'MODPATH="{self.module}"; . "{self.root}/customize.sh"')
        done = subprocess.run([*self.shell, "-c", installer], env=self.path, cwd="/",
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        return done.returncode == 0, done.stdout


class ShellTests(unittest.TestCase):
    def phones(self):
        self.assertTrue(SHELLS, "needs mksh, dash, busybox or MAGISK_BUSYBOX")
        for name, shell in SHELLS.items():
            with self.subTest(shell=name), tempfile.TemporaryDirectory() as folder:
                yield Phone(Path(folder), shell)


class StartTests(ShellTests):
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

    def test_a_wrong_value_never_breaks_two_starts_in_a_row(self) -> None:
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


class InstallTests(ShellTests):
    def refused(self, phone: Phone, why: str) -> None:
        done, said = phone.install()
        self.assertFalse(done)
        self.assertIn(why, said)
        self.assertFalse(phone.has(COPY))
        self.assertNotIn("From the next restart", said)

    def test_it_copies_the_table_and_a_second_time_does_the_same(self) -> None:
        for phone in self.phones():
            for _ in range(2):
                done, said = phone.install()
                self.assertTrue(done, said)
                self.assertEqual(SONYS, (phone.module / COPY).read_text())
                self.assertIn(f"rights: {phone.module}/system/product/etc 0 0 0755 0644\n", said)
                self.assertIn("Adaptive brightness", said)

    def test_android_sees_the_apps_as_new(self) -> None:
        for phone in self.phones():
            phone.install()
            for name in OVERLAYS:
                self.assertGreater((phone.module / name).stat().st_mtime, time.time() - 60)

    def test_it_does_not_promise_too_much_on_finished_images(self) -> None:
        for phone in self.phones():
            self.assertIn("switches itself off", phone.install()[1])
            phone.put("product/overlay/Pdx256Screen.apk", "")
            said = phone.install()[1]
            self.assertIn("built in", said)
            self.assertNotIn("switches itself off", said)
            phone.put("data/adb/modules/pdx256-settings/module.prop", "")
            self.assertIn("switches itself off", phone.install()[1], "the file there is the add-on's own")

    def test_it_is_for_this_phone_with_lineageos_only(self) -> None:
        for phone in self.phones():
            phone.names = "[ro.product.vendor.device]: [pdx245]"
            self.refused(phone, "for the Xperia 1 VII")
            phone.names = "[ro.product.system.model]: [XQ-FS72]"
            (phone.root / LINEAGE).unlink()
            self.refused(phone, "for LineageOS")

    def test_a_table_that_does_not_fit_the_values_stops_it(self) -> None:
        for phone in self.phones():
            for other in (table(("0.002", "1.0"), ("1.0", "1500.0")), table(("0.0013", "1.0"), ("0.98", "1500.0")), ""):
                phone.put(TABLE, other)
                self.refused(phone, "Sony's table")
            (phone.root / TABLE).unlink()
            self.refused(phone, "Sony's table")


def values(folder: str) -> dict[str, str | list[str]]:
    found = {}
    for path in sorted((HERE / folder / "res/values").glob("*.xml")):
        for entry in ElementTree.parse(path).getroot():
            found[entry.get("name")] = [item.text for item in entry] if len(entry) else entry.text
    return found


def properties() -> dict[str, str]:
    return dict(line.split("=", 1) for line in (MODULE / "system.prop").read_text().splitlines())


class ValueTests(unittest.TestCase):
    def test_the_installer_looks_for_the_ends_of_the_overlay(self) -> None:
        """If these part, Android does not start: its display code refuses a range outside the table."""
        mine, script = values("screen"), (MODULE / "customize.sh").read_text()
        ends = [mine[f"config_screenBrightnessSetting{end}Float"] for end in ("Minimum", "Maximum")]
        self.assertEqual(["0.0013", "1.0"], ends)
        self.assertEqual(ends, [end.replace("\\", "") for end in re.findall(r"<value>([\d.\\]+)</value>", script)])

    def test_more_light_never_means_a_darker_screen(self) -> None:
        lux, nits = (list(map(float, values("screen")[f"config_autoBrightness{name}"]))
                     for name in ("Levels", "DisplayValuesNits"))
        self.assertEqual(len(lux) + 1, len(nits), "Android drops automatic brightness otherwise")
        self.assertEqual(sorted(set(lux)), lux)
        self.assertEqual(sorted(set(nits)), nits)
        self.assertTrue(1 <= nits[0] and nits[-1] <= 1500, "what Sony's table covers")

    def test_the_loudness_warning_counts_in_the_new_steps(self) -> None:
        steps, warning = int(properties()["ro.config.media_vol_steps"]), int(values("values")["config_safe_media_volume_index"])
        self.assertTrue(steps / 2 <= warning <= steps * 2 / 3, f"{warning} of {steps}; the build has 10 of 15")

    def test_the_smooth_display_switch_starts_as_on(self) -> None:
        self.assertEqual("true", values("switches")["config_show_smooth_display"])
        self.assertEqual("120", values("values")["config_defaultPeakRefreshRate"], "the screen's highest rate")

    def test_the_strength_that_is_set_is_one_the_settings_offer(self) -> None:
        levels = int(values("switches")["config_vibration_supported_intensity_levels"])
        strengths = {int(value) for name, value in values("values").items() if name.endswith("Intensity")}
        self.assertEqual({levels}, strengths)

    def test_the_power_profile_is_complete(self) -> None:
        profile = ElementTree.parse(HERE / "values/res/xml/power_profile.xml").getroot()
        found = {entry.get("name"): [float(value.text) for value in entry] if entry.tag == "array" else float(entry.text)
                 for entry in profile}
        self.assertEqual(5000, found["battery.capacity"])
        self.assertEqual([6, 2], found["cpu.clusters.cores"])
        for cluster, top in enumerate((3532800, 4320000)):
            speeds, power = (found[f"cpu.core_{name}.cluster{cluster}"] for name in ("speeds", "power"))
            self.assertEqual((top, len(speeds)), (speeds[-1], len(power)))
            self.assertEqual((sorted(speeds), sorted(power)), (speeds, power))
        for name in ("ambient.on.display0", "screen.on.display0", "screen.full.display0", "wifi.on", "wifi.active",
                     "wifi.scan", "bluetooth.on", "bluetooth.active", "audio", "video", "camera.avg", "camera.flashlight",
                     "radio.active", "radio.scanning", "cpu.active", "cpu.idle", "cpu.suspend",
                     "wifi.controller.rx", "modem.controller.rx", "bluetooth.controller.rx"):
            self.assertGreater(found[name], 0, name)

    def test_the_country_lists_are_what_the_driver_reads(self) -> None:
        """The vendor's script takes a list as one word. Sony allows no 6 GHz in the US."""
        six, seven = (properties()[f"ro.vendor.sony.wlan.{kind}_cc_list"] for kind in ("6e", "11be"))
        for countries in (six, seven):
            self.assertRegex(countries, r"\A[A-Z]{2}(,[A-Z]{2})*\Z")
            self.assertEqual(len(set(countries.split(","))), len(countries.split(",")))
        self.assertEqual({"US"}, set(seven.split(",")) - set(six.split(",")))

    def test_every_carrier_gets_calls_over_lte_and_nothing_else(self) -> None:
        carrier, = ElementTree.parse(HERE / "calls/res/xml/vendor.xml").getroot()
        self.assertEqual({}, carrier.attrib, "a filter would leave carriers out")
        self.assertEqual([{"name": "carrier_volte_available_bool", "value": "true"}], [entry.attrib for entry in carrier])
        self.assertEqual("1", properties()["persist.dbg.volte_avail_ovr"])

    def test_left_out_on_purpose(self) -> None:
        """A screen that wakes by itself, the clock on the sleeping screen, and calls over Wi-Fi."""
        names = [name for folder in HERE.iterdir() if (folder / "res/values").is_dir() for name in values(folder.name)]
        self.assertGreater(len(names), 30)
        for name in names:
            self.assertNotRegex(name.lower(), "doze|unplug|always|wake|wfc|wlan_")


if __name__ == "__main__":
    unittest.main()
