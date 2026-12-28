#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""check_images.py finds every kind of overlay that would do nothing or keep Android from starting.

The packages are small ones that aapt2 makes here. The images are a list in memory.
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import apk
import check_images

TOOLS = {name: apk.CACHE / name for name in ("aapt2", "android-all.jar")}
MANIFEST = ('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.example.{}">'
            '<uses-sdk android:minSdkVersion="34" android:targetSdkVersion="36" /><application />{}</manifest>')
OVERLAY = '<overlay android:targetPackage="org.example.app" android:priority="{}" android:isStatic="{}" {} />'
APP = '<bool name="open">false</bool><bool name="shut">false</bool><integer name="steps">5</integer>'
GROUP = ('<overlayable name="Group"><policy type="product"><item type="bool" name="open" /></policy>'
         '<policy type="vendor"><item type="integer" name="steps" /></policy></overlayable>')
END = '<item name="config_screenBrightnessSetting{}Float" format="float" type="dimen">{}</item>'
SONYS = (b"<displayConfiguration><screenBrightnessMap><point><value>0.0013</value></point>"
         b"<point><value>1.0</value></point></screenBrightnessMap></displayConfiguration>")


class FakeImages:
    def __init__(self, files: dict[tuple[str, str], bytes]) -> None:
        self.files = files

    def names(self, part: str, folder: str) -> list[str]:
        return [path.removeprefix(f"{folder}/") for its_part, path in self.files
                if its_part == part and path.startswith(f"{folder}/")]

    def read(self, part: str, path: str) -> bytes:
        return self.files.get((part, path), b"")


@unittest.skipUnless(all(path.is_file() for path in TOOLS.values()), "needs the tools that build.py fetches")
class CheckTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        check_images.TARGETS["org.example.app"] = ("system", "/app/App.apk")
        self.addCleanup(check_images.TARGETS.pop, "org.example.app")

    def build(self, manifest: str, values: str, **more: str) -> bytes:
        source = Path(tempfile.mkdtemp(dir=self.work))
        files = {"AndroidManifest.xml": manifest, "res/values/values.xml": f"<resources>{values}</resources>"}
        for name, text in {**files, **{f"res/xml/{name}.xml": text for name, text in more.items()}}.items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(text)
        apk.link(source, TOOLS, source / "work", source / "out.apk")
        return (source / "out.apk").read_bytes()

    def overlay(self, values: str, priority: int = 600, static: str = "true", more: str = "", **files: str) -> bytes:
        return self.build(MANIFEST.format("overlay", OVERLAY.format(priority, static, more)), values, **files)

    def faults(self, overlay: bytes, app: str = APP, others: dict[tuple[str, str], bytes] | None = None) -> str:
        images = FakeImages({("system", "/app/App.apk"): self.build(MANIFEST.format("app", ""), app), **(others or {})})
        return self.run_check(check_images.check_values, images, "system/product/overlay/New.apk", overlay)

    def run_check(self, check, images: FakeImages, place: str, package: bytes) -> str:
        with zipfile.ZipFile(io.BytesIO(), "w") as bundle, contextlib.redirect_stdout(io.StringIO()):
            bundle.writestr(place, package)
            return "\n".join(check(images, TOOLS, bundle, self.work))

    def test_a_fitting_overlay_passes(self) -> None:
        mine = self.overlay('<bool name="open">true</bool>')
        self.assertEqual("", self.faults(mine))
        self.assertEqual("", self.faults(mine, others={
            ("product", "/overlay/New.apk"): mine,  # the finished images hold the same file
            ("vendor", "/overlay/Sony.apk"): self.overlay('<bool name="open">false</bool>', priority=999)}))

    def test_a_name_or_kind_the_app_does_not_have(self) -> None:
        self.assertIn("bool/gone: the app has no such value", self.faults(self.overlay('<bool name="gone">true</bool>')))
        self.assertIn("bool/steps: the app has no such value", self.faults(self.overlay('<bool name="steps">true</bool>')))
        low = '<item name="low" format="float" type="dimen">0.5</item>'
        self.assertIn("dimen/low: the app has a number there", self.faults(self.overlay('<dimen name="low">1dp</dimen>'), low))

    def test_what_the_app_does_not_open(self) -> None:
        self.assertIn("belongs to the group Group", self.faults(self.overlay('<bool name="open">true</bool>'), APP + GROUP))
        found = self.faults(self.overlay(APP.replace("false", "true"), more='android:targetName="Group"'), APP + GROUP)
        self.assertIn("bool/shut: the app does not let it be changed", found)
        self.assertIn("integer/steps: product may not change it", found)
        self.assertNotIn("bool/open", found)

    def test_an_overlay_that_comes_later(self) -> None:
        """The later one here has its value under another name, and a list that says what it is for."""
        renamed = '<overlay><item target="bool/open" value="@bool/other" /></overlay>'
        later = self.overlay('<bool name="other">false</bool>', 1, more='android:resourcesMap="@xml/map"', map=renamed)
        mine = self.overlay('<bool name="open">true</bool>')
        self.assertIn("bool/open: system_ext/overlay/Old.apk changes it afterwards",
                      self.faults(mine, others={("system_ext", "/overlay/Old.apk"): later}))
        for priority in (600, 601):  # with the same priority the name of the file decides
            others = {("product", "/overlay/A.apk"): self.overlay('<bool name="open">false</bool>', priority)}
            self.assertIn("product/overlay/A.apk changes it afterwards", self.faults(mine, others=others))

    def test_an_overlay_that_stays_off(self) -> None:
        self.assertIn("is not static", self.faults(self.overlay('<bool name="open">true</bool>', static="false")))

    def test_the_ends_of_the_screen(self) -> None:
        def screen(lowest: str, highest: str, **files: bytes) -> str:
            images = FakeImages({("vendor", check_images.TABLE): files.get("vendor", SONYS),
                                 ("product", check_images.COPY): files.get("product", b"")})
            mine = self.overlay(END.format("Minimum", lowest) + END.format("Maximum", highest))
            return self.run_check(check_images.check_screen, images, "system/product/overlay/Pdx256Screen.apk", mine)
        self.assertEqual("", screen("0.0013", "1.0", product=SONYS))
        self.assertIn("would not start", screen("0.0012", "1.0"))
        self.assertIn("would not start", screen("0.0013", "1.01"))
        self.assertIn("has no", screen("0.0013", "1.0", vendor=b""))
        self.assertIn("is not the vendor image's table", screen("0.0013", "1.0", product=SONYS + b"\n"))


if __name__ == "__main__":
    unittest.main()
