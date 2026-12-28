# SPDX-License-Identifier: GPL-2.0-only
"""Runs an add-on's app/test/AppTest.java in Robolectric, a simulated Android on the PC.

Needs a JDK 21 or newer and Maven, which fetches Robolectric once.
"""
from __future__ import annotations

import argparse
import re
import tempfile
import zipfile
from pathlib import Path

import apk

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>
<groupId>local</groupId><artifactId>local</artifactId><version>1</version><packaging>pom</packaging>
<repositories><repository><id>google</id><url>https://dl.google.com/dl/android/maven2</url></repository></repositories>
<dependencies>
<dependency><groupId>org.robolectric</groupId><artifactId>robolectric</artifactId><version>4.18.1</version></dependency>
<dependency><groupId>junit</groupId><artifactId>junit</artifactId><version>4.13.2</version></dependency>
</dependencies></project>
"""


def libraries(folder: Path) -> list[Path]:
    """Robolectric and what it needs; Android archives are unpacked to their classes."""
    folder.mkdir(parents=True, exist_ok=True)
    if not list(folder.glob("robolectric-*.jar")):
        (folder / "pom.xml").write_text(POM)
        apk.run(["mvn", "-q", "-B", "-f", folder / "pom.xml", "dependency:copy-dependencies",
                 f"-DoutputDirectory={folder}"])
    for archive in folder.glob("*.aar"):
        classes = archive.with_suffix(".classes.jar")
        if not classes.is_file():
            with zipfile.ZipFile(archive) as bundle:
                classes.write_bytes(bundle.read("classes.jar"))
    return sorted(folder.glob("*.jar"))


def main(about: str, app: Path) -> int:
    parser = argparse.ArgumentParser(
        description=about, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--tools", type=Path, default=apk.CACHE)
    options = parser.parse_args()
    name = re.search(r'package="([^"]+)"', (app / "AndroidManifest.xml").read_text())[1]
    try:
        tools = apk.fetch_tools(options.tools)
        jars = [*libraries(options.tools / "robolectric"), tools["android-all.jar"]]
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            classes, package = work / "classes", work / "res.apk"
            settings = classes / "com/android/tools"
            settings.mkdir(parents=True)
            (settings / "test_config.properties").write_text(
                f"android_resource_apk={package}\n"
                f"android_merged_manifest={app / 'AndroidManifest.xml'}\n"
                f"android_custom_package={name}\n")
            generated = apk.link(app, tools, work, package)
            folders = [app / "src", app / "stubs", app / "test", generated]
            apk.compile_java(folders, jars, classes, "-nowarn")
            print(apk.run(["java", "-cp", ":".join(map(str, [classes, *jars])),
                           "org.junit.runner.JUnitCore", f"{name}.AppTest"]))
    except (apk.Stop, OSError) as failed:
        print(failed)
        return 1
    return 0
