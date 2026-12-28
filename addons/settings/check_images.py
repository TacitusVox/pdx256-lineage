#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Hold the settings add-on against the images it is for.

    check_images.py --zip pdx256-settings-v1.zip FOLDER [FOLDER ...]

A folder holds system_b.img, system_ext_b.img, product_b.img, vendor_b.img and
odm_b.img. With several folders the last one that has an image counts, so a set
of finished images can follow the ROM it was made from.

For every value of every overlay it asks what Android asks at the start:
- is the app the overlay is for on the images, with a value of that name and kind?
- does the app let an overlay from this partition change it?
- does another overlay on the images change the same value afterwards?
Then it compares the screen's limits with Sony's table for the screen, because
Android does not start when the lowest brightness lies below the table.

Prints one line per value. Needs debugfs (e2fsprogs) and aapt2, which
addons/apk.py fetches.
"""
from __future__ import annotations

import argparse
import io
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apk

# The order in which Android applies overlays: a later partition wins, and in
# one partition the higher priority (OverlayConfig.java).
PARTITIONS = {"system": "/system", "vendor": "", "odm": "", "product": "", "system_ext": ""}
TARGETS = {
    "android": ("system", "/framework/framework-res.apk"),
    "com.android.providers.settings": ("system", "/priv-app/SettingsProvider/SettingsProvider.apk"),
    "com.android.settings": ("system_ext", "/priv-app/Settings/Settings.apk"),
    "com.android.carrierconfig": ("system_ext", "/priv-app/CarrierConfig/CarrierConfig.apk"),
    "org.lineageos.aperture": ("product", "/app/Aperture/Aperture.apk"),
    "com.android.wifi.resources": ("system", "/apex/com.android.wifi.capex"),
}
TABLE = "/etc/displayconfig/display_id_147.xml"
COPY = "/etc/displayconfig/display_port_147.xml"


class Images:
    def __init__(self, folders: list[Path]) -> None:
        self.paths = {}
        for part in PARTITIONS:
            found = [path for folder in folders for name in (f"{part}_b.img", f"{part}.img")
                     if (path := folder / name).is_file()]
            if not found:
                raise apk.Stop(f"No image of {part} in {', '.join(map(str, folders))}.")
            self.paths[part] = found[-1]

    def ask(self, part: str, request: str) -> bytes:
        return debugfs(self.paths[part], request)

    def names(self, part: str, folder: str) -> list[str]:
        listing = self.ask(part, f"ls -p {PARTITIONS[part]}{folder}").decode()
        return [name for line in listing.splitlines() if line.count("/") > 5
                and (name := line.split("/")[5]) not in ("", ".", "..")]

    def read(self, part: str, path: str) -> bytes:
        return self.ask(part, f"cat {PARTITIONS[part]}{path}")


def debugfs(image: Path, request: str) -> bytes:
    return subprocess.run([shutil.which("debugfs") or "/usr/sbin/debugfs", "-R", request, str(image)],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout


class Package:
    """One Android package: its manifest and its table of values, both read with aapt2."""

    def __init__(self, aapt2: Path, path: Path, name: str) -> None:
        self.aapt2, self.path, self.name = aapt2, path, name

    def lines(self, *what: str):
        with subprocess.Popen([str(self.aapt2), "dump", *what, str(self.path)], text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            yield from process.stdout

    def manifest(self) -> dict[str, str]:
        wanted = "package|targetPackage|targetName|isStatic|priority|resourcesMap"
        found = {}
        for line in self.lines("xmltree", "--file", "AndroidManifest.xml"):
            if hit := re.match(rf'\s*A: (?:\S+:)?({wanted})(?:\(0x\w+\))?="?([^"\s]*)', line):
                found.setdefault(hit[1], hit[2])
        return found

    def values(self, wanted: set[str] | None = None, by_number: bool = False) -> dict[str, str]:
        """Name with kind -> its value without a condition such as a language or a carrier."""
        found, name = {}, None
        for line in self.lines("resources"):
            if hit := re.match(r"\s+resource (0x\w+) (\S+)", line):
                name = hit[1 if by_number else 2] if wanted is None or hit[2] in wanted else None
            elif name and (hit := re.match(r"\s+\(\) (.*)", line)):
                found[name] = hit[1]
            elif name and found.get(name, "").startswith("(array)") and re.match(r"\s+[\[\d\"@-]", line):
                found[name] += " " + line.strip()
        return found

    def changes(self) -> dict[str, str]:
        """What an overlay changes: the names in its list, if it brings one, or else its own names."""
        place = self.manifest().get("resourcesMap", "").removeprefix("@")
        if not place:
            return self.values()
        own = self.values(by_number=True)
        text = "".join(self.lines("xmltree", "--file", own[place].split()[1]))
        return {name: own.get(value, value) for name, value in re.findall(r'(?s)target="([^"]+)".*?value=@?"?([^\s"]+)', text)}

    def groups(self) -> dict[str, tuple[str, set[str]]]:
        """Value -> the group it may be changed through, and the partitions allowed to."""
        found, group, partitions = {}, "", set()
        for line in self.lines("overlayable"):
            if hit := re.match(r'name="([^"]*)"', line):
                group = hit[1]
            elif hit := re.match(r'\s+policies="([^"]*)"', line):
                partitions = set(hit[1].split("|"))
            elif line.strip():
                found[line.strip()] = (group, partitions)
        return found


def kind(value: str) -> str:
    """What a program that reads the value would get."""
    if value in ("true", "false"):
        return "switch"
    for start, name in (("(array)", "list"), ("(file)", "file"), ('"', "text")):
        if value.startswith(start):
            return name
    return "number" if re.fullmatch(r"-?[\d.]+(e[-+]?\d+)?", value) else "other"


def rank(part: str, manifest: dict[str, str]) -> tuple[int, int]:
    return list(PARTITIONS).index(part), int(manifest.get("priority", 0))


def overlays_on(images: Images, aapt2: Path, work: Path):
    """Every overlay on the images: its partition, path and manifest."""
    for part in PARTITIONS:
        for name in images.names(part, "/overlay"):
            inside = [f"/overlay/{name}"] if name.endswith(".apk") else [
                f"/overlay/{name}/{file}" for file in images.names(part, f"/overlay/{name}") if file.endswith(".apk")]
            if name in ("config", "partition_order.xml"):
                raise apk.Stop(f"{part}/overlay/{name} sets another order. This check does not know it.")
            for path in inside:
                copy = work / f"{part}{path.replace('/', '_')}"
                copy.write_bytes(images.read(part, path))
                yield part, path, Package(aapt2, copy, path)


def target(images: Images, aapt2: Path, work: Path, name: str) -> Package:
    if name not in TARGETS:
        raise apk.Stop(f"No image is known to hold {name}.")
    part, path = TARGETS[name]
    data = images.read(part, path)
    if path.endswith("capex"):  # the Wi-Fi module: an image in a zip in a zip
        module = zipfile.ZipFile(io.BytesIO(zipfile.ZipFile(io.BytesIO(data)).read("original_apex")))
        payload = work / "wifi.img"
        payload.write_bytes(module.read("apex_payload.img"))
        folder = re.search(r"ServiceWifiResources[^/]*", debugfs(payload, "ls -p /priv-app").decode())[0]
        data = debugfs(payload, f"cat /priv-app/{folder}/ServiceWifiResources.apk")
    if not data:
        raise apk.Stop(f"{part}{path} is not on the images.")
    copy = work / f"{name}.apk"
    copy.write_bytes(data)
    return Package(aapt2, copy, name)


def check_values(images: Images, tools: dict[str, Path], bundle: zipfile.ZipFile, work: Path) -> list[str]:
    aapt2, wrong = tools["aapt2"], []
    others = sorted(((rank(part, about := package.manifest()), f"{part}{path}", package, about["targetPackage"])
                     for part, path, package in overlays_on(images, aapt2, work)), key=lambda row: row[0])
    for inside in sorted(bundle.namelist()):
        if not inside.endswith(".apk"):
            continue
        part, path = inside.removeprefix("system/").split("/", 1)
        copy = work / f"new_{Path(path).name}"
        copy.write_bytes(bundle.read(inside))
        package = Package(aapt2, copy, path)
        about, mine = package.manifest(), package.changes()
        app = target(images, aapt2, work, about["targetPackage"])
        there, groups = app.values(set(mine)), app.groups()
        policy = {"system_ext": "system"}.get(part, part)
        today, rivals = dict(there), {}
        for its_rank, place, other, its_app in others:
            if its_app != about["targetPackage"] or place == f"{part}/{path}":
                continue
            for name, value in other.changes().items():
                today[name] = f"{value} by {place}"
                if its_rank >= rank(part, about):
                    rivals[name] = place
        print(f"{Path(path).name} for {about['targetPackage']}, priority {about['priority']}")
        if about.get("isStatic") != "true":
            wrong.append(f"{path} is not static, so it stays off.")
        for name, value in mine.items():
            group, partitions = groups.get(name, ("", set()))
            fault = ("the app has no such value" if name not in there
                     else f"the app has a {kind(there[name])} there" if kind(there[name]) != kind(value)
                     else "the app does not let it be changed" if groups and name not in groups
                     else f"it belongs to the group {group}" if groups and group != about.get("targetName")
                     else f"{part} may not change it" if groups and policy not in partitions
                     else f"{rivals[name]} changes it afterwards" if name in rivals else "")
            print(f"  {'WRONG' if fault else 'ok'} {name}: {today.get(name)} -> {value}{' | ' + fault if fault else ''}")
            if fault:
                wrong.append(f"{Path(path).name}, {name}: {fault}.")
    return wrong


def check_screen(images: Images, tools: dict[str, Path], bundle: zipfile.ZipFile, work: Path) -> list[str]:
    table = images.read("vendor", TABLE)
    if not table:
        return [f"The vendor image has no {TABLE}."]
    copy = work / "screen.apk"
    copy.write_bytes(bundle.read("system/product/overlay/Pdx256Screen.apk"))
    values = Package(tools["aapt2"], copy, "screen").values()
    try:
        lowest, highest = (float(values[f"dimen/config_screenBrightnessSetting{end}Float"]) for end in ("Minimum", "Maximum"))
    except (KeyError, ValueError):
        return ["The overlay has no lowest or no highest brightness that is a plain number."]
    points = [float(value.text) for value in ElementTree.fromstring(table).findall("screenBrightnessMap/point/value")]
    print(f"Sony's table goes from {points[0]} to {points[-1]}, the overlay from {lowest} to {highest}")
    wrong = []
    if lowest < points[0] or highest > points[-1]:
        wrong.append("The overlay goes beyond Sony's table. Android would not start.")
    if (there := images.read("product", COPY)) and there != table:
        wrong.append(f"product{COPY} is not the vendor image's table.")
    return wrong


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--tools", type=Path, default=apk.CACHE)
    parser.add_argument("folders", type=Path, nargs="+")
    options = parser.parse_args()
    try:
        tools, images = apk.fetch_tools(options.tools), Images(options.folders)
        with zipfile.ZipFile(options.zip) as bundle, tempfile.TemporaryDirectory() as temporary:
            wrong = [fault for check in (check_values, check_screen)
                     for fault in check(images, tools, bundle, Path(temporary))]
    except apk.Stop as stop:
        print(f"STOP | {stop}", file=sys.stderr)
        return 1
    print(*(f"WRONG | {fault}" for fault in wrong), sep="\n") if wrong else print("OK | every value fits these images")
    return bool(wrong)


if __name__ == "__main__":
    raise SystemExit(main())
