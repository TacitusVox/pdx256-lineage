# SPDX-License-Identifier: GPL-2.0-only
"""What the add-ons share: small signed Android packages and the Magisk zip around them.

Needs a JDK 17 or newer. Four public build tools are fetched once, checked
against their sums and kept in --tools. The packages are signed with a key made
for this one build and then thrown away: they are part of the add-on or of the
images and only ever replaced with them, which Android accepts from any key. So
there is no key to keep or to lose, and nobody can offer an update that installs
over them like an ordinary app. Two builds from the same sources differ in their
signatures only.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache/pdx256-build-tools"
GOOGLE = "https://dl.google.com/dl/android/maven2/com/android/tools"
CENTRAL = "https://repo1.maven.org/maven2"
TOOLS = {
    "aapt2.jar": (
        f"{GOOGLE}/build/aapt2/8.13.2-14304508/aapt2-8.13.2-14304508-linux.jar",
        "839609d6d776d6dd60a02aa577d97193ce3e650cf1deaabf062321e23bbd6bf6",
    ),
    "r8.jar": (f"{GOOGLE}/r8/8.13.25/r8-8.13.25.jar", "0d4f2f68c4fcbc9434eff122f41feb6fb1d98efd2faa530cec1abacab1cea03d"),
    "apksig.jar": (f"{GOOGLE}/build/apksig/8.13.2/apksig-8.13.2.jar", "c070ed1394629d74641aa0906f60b2ffa1ee77e6366a1f93437f59717b1aeb89"),
    "android-all.jar": (
        f"{CENTRAL}/org/robolectric/android-all/15-robolectric-14663667/"
        "android-all-15-robolectric-14663667.jar",
        "90aaed3b1f3cbbb75ead24d2a5841f32ddb97e84b7135f8dfe4ea495d06a26bb",
    ),
}


class Stop(Exception):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def run(command: list[object], **options: object) -> str:
    try:
        result = subprocess.run(
            [str(part) for part in command], text=True, capture_output=True, **options
        )
    except FileNotFoundError:
        raise Stop(f"{command[0]} is not installed. Building needs a JDK 17 or newer, "
                   "the tests of the apps need Maven (mvn) too.") from None
    if result.returncode:
        raise Stop(f"{Path(str(command[0])).name} failed:\n{result.stdout}{result.stderr}")
    return result.stdout


def fetch_tools(folder: Path) -> dict[str, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    found = {}
    for name, (address, wanted) in TOOLS.items():
        path = folder / name
        if not path.is_file():
            print(f"Fetching {name}")
            part = path.with_suffix(".part")
            with urllib.request.urlopen(address, timeout=120) as source, part.open("wb") as out:
                shutil.copyfileobj(source, out)
            part.rename(path)
        if sha256(path) != wanted:
            raise Stop(f"{path} is not the expected file. Delete it and run this again.")
        found[name] = path
    # The program from the checked jar, even if an earlier run was interrupted here.
    aapt2, part = folder / "aapt2", folder / "aapt2.part"
    with zipfile.ZipFile(found["aapt2.jar"]) as bundle:
        program = bundle.read("aapt2")
    if not aapt2.is_file() or aapt2.read_bytes() != program:
        part.write_bytes(program)
        part.replace(aapt2)
    aapt2.chmod(0o755)
    found["aapt2"] = aapt2
    return found


def link(source: Path, tools: dict[str, Path], work: Path, package: Path) -> Path:
    """Put the manifest and res/ into `package`. Returns the folder with the R class."""
    generated, resources = work / "generated", work / "resources.zip"
    generated.mkdir(parents=True)
    run([tools["aapt2"], "compile", "--dir", source / "res", "-o", resources])
    run([tools["aapt2"], "link", "-o", package, "-I", tools["android-all.jar"],
         "--java", generated, "--manifest", source / "AndroidManifest.xml", resources])
    return generated


def compile_java(folders: list[Path], classpath: list[Path], classes: Path, *flags: str) -> None:
    sources = [path for folder in folders for path in sorted(folder.glob("**/*.java"))]
    classes.mkdir(parents=True, exist_ok=True)
    run(["javac", *flags, "--release", "17", "-encoding", "UTF-8",
         "-classpath", ":".join(map(str, classpath)), "-d", classes, *sources])


def build_package(source: Path, tools: dict[str, Path], work: Path, key: tuple[Path, dict]) -> Path:
    """Build and sign one package from AndroidManifest.xml, res/ and, if it has code, src/.

    stubs/ holds stand-ins for classes that only the phone has. They are compiled
    against and never packed.
    """
    base, signed = work / "base.apk", work / "signed.apk"
    generated = link(source, tools, work, base)
    if (source / "src").is_dir():
        library, stubs = tools["android-all.jar"], work / "stubs"
        classes, dex = work / "classes", work / "dex"
        dex.mkdir()
        stubs.mkdir()
        if (source / "stubs").is_dir():
            compile_java([source / "stubs"], [library], stubs, "-nowarn")
        compile_java([source / "src", generated], [library, stubs], classes,
                     "-Xlint:all,-classfile", "-Werror")
        run(["java", "-cp", tools["r8.jar"], "com.android.tools.r8.D8", "--release",
             "--min-api", "34", "--lib", library, "--classpath", stubs, "--output", dex,
             *sorted(classes.glob("**/*.class"))])
        with zipfile.ZipFile(base, "a") as package:
            package.writestr(zipfile.ZipInfo("classes.dex", (2008, 1, 1, 0, 0, 0)),
                             (dex / "classes.dex").read_bytes())
    store, secret = key
    print(source.name, run(["java", "-cp", tools["apksig.jar"], HERE / "Sign.java",
                            store, "app", base, signed], env=secret).strip())
    return signed


def make_key(work: Path, name: str) -> tuple[Path, dict]:
    store, secret = work / "key.p12", {**os.environ, "STORE_PASSWORD": secrets.token_hex(16)}
    run(["keytool", "-genkeypair", "-keystore", store, "-storetype", "PKCS12",
         "-storepass:env", "STORE_PASSWORD", "-alias", "app", "-keyalg", "RSA",
         "-keysize", "3072", "-validity", "10000", "-dname", f"CN={name}"], env=secret)
    return store, secret


def pack(module: Path, packages: dict[str, Path], out: Path, name: str) -> Path:
    version = re.search(r"^version=(\S+)$", (module / "module.prop").read_text(), re.M)
    if version is None:
        raise Stop("module.prop has no version")
    files = {
        path.relative_to(module).as_posix(): path
        for path in module.glob("**/*") if path.is_file()
    } | packages
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}-v{version[1]}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        for inside, path in sorted(files.items()):
            entry = zipfile.ZipInfo(inside, (2008, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            started = path.name == "update-binary" or (
                path.suffix == ".sh" and path.name != "customize.sh")
            entry.external_attr = (0o100000 | (0o755 if started else 0o644)) << 16
            bundle.writestr(entry, path.read_bytes())
    return target


def main(about: str, here: Path, name: str, packages: dict[str, str]) -> int:
    """`packages` maps a folder beside the build script to the package's place in the zip."""
    parser = argparse.ArgumentParser(
        description=about, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tools", type=Path, default=CACHE)
    options = parser.parse_args()
    try:
        tools = fetch_tools(options.tools)
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            key = make_key(work, name)
            built = {place: build_package(here / folder, tools, work / folder, key)
                     for folder, place in packages.items()}
            target = pack(here / "module", built, options.out, name)
    except (Stop, OSError) as stop:
        print(f"STOP | {stop}", file=sys.stderr)
        return 1
    print(f"BUILT | {target} | {target.stat().st_size} bytes | sha256 {sha256(target)}")
    return 0
