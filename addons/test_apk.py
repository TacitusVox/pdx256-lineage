#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The builder that the add-ons share, tried with the camera button.

Needs what a build needs: a JDK 17 or newer, and the network the first time.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import apk

BUILD = HERE / "camera-button/build.py"


def build(out: Path, *words: object, **options: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-I", BUILD, "--out", out, *words],
                          capture_output=True, text=True, **options)


class ToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.program = apk.fetch_tools(apk.CACHE)["aapt2"].read_bytes()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tools = Path(temporary.name)
        for name in apk.TOOLS:
            (self.tools / name).symlink_to(apk.CACHE / name)

    def test_aapt2_is_always_the_one_from_the_checked_jar(self) -> None:
        aapt2 = self.tools / "aapt2"
        for before in (None, self.program[:1_000_000], b"#!/bin/sh\n", self.program):
            if before is not None:
                aapt2.write_bytes(before)
                aapt2.chmod(0o644)
            self.assertEqual(aapt2, apk.fetch_tools(self.tools)["aapt2"])
            self.assertEqual(self.program, aapt2.read_bytes())
            self.assertTrue(os.access(aapt2, os.X_OK))
            self.assertEqual({*apk.TOOLS, "aapt2"}, set(os.listdir(self.tools)))

    def test_everyday_trouble_is_one_line(self) -> None:
        empty = self.tools / "empty"
        empty.mkdir()
        (self.tools / "r8.jar").unlink()
        without_network = {"https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"}
        for tools, more, expected in ((apk.CACHE, {"PATH": str(empty)}, "keytool is not installed"),
                                      (self.tools, without_network, "refused")):
            done = build(empty / "out", "--tools", tools, env={**os.environ, **more})
            self.assertEqual(1, done.returncode)
            self.assertRegex(done.stderr, rf"\ASTOP \| .*{expected}.*\n\Z")
            self.assertFalse((empty / "out").exists())


class BuildTests(unittest.TestCase):
    def test_two_builds_differ_in_the_signatures_only(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            zips = []
            for name in ("one", "two"):
                done = build(Path(folder) / name)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(2, done.stdout.count("signed with v2 and v3, "), done.stdout)
                zips.append(zipfile.ZipFile(next((Path(folder) / name).iterdir())))
            one, two = zips
            described = [[(entry.filename, entry.date_time, entry.external_attr) for entry in bundle.infolist()]
                         for bundle in zips]
            self.assertEqual(*described)
            for name in one.namelist():
                if not name.endswith(".apk"):
                    self.assertEqual(one.read(name), two.read(name), name)
                    continue
                self.assertNotEqual(one.read(name), two.read(name), "each build has its own key")
                first, second = (zipfile.ZipFile(BytesIO(bundle.read(name))) for bundle in zips)
                self.assertEqual(first.namelist(), second.namelist())
                for inside in first.namelist():
                    self.assertEqual(first.read(inside), second.read(inside), f"{name}: {inside}")


if __name__ == "__main__":
    unittest.main()
