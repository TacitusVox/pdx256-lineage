#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""The add-on's scripts against a stand-in phone.

The stand-in modem manager runs as another user, so a closed device node
refuses it as it does on the phone. MAGISK_BUSYBOX=/path names Magisk's own
busybox; with it the scripts run in the shell they get on the phone.
"""
from __future__ import annotations

import contextlib
import functools
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parent / "module"
MODEM = "4080000.remoteproc-mss"
NAMES = ["3000000.remoteproc-adsp", MODEM, "188101c.remoteproc-spss"]
NOBODY = 65534
# What "off" does about the radio service: two of the three run on this phone.
RADIO = ["setprop vendor.radio.qcril_pre_init_lock_held 1",
         "setprop ctl.restart vendor.qcrild", "setprop ctl.restart vendor.qcrild2"]
NOTICE = ("cmd activity broadcast --user 0 --async --include-stopped-packages "
          "-n org.pdx256.modemswitch/.Notice")
FIRST_TIME = ["cmd package grant --user 0 org.pdx256.modemswitch android.permission.POST_NOTIFICATIONS",
              "cmd statusbar add-tile org.pdx256.modemswitch/.ModemTile"]

# pm-service and the modem's driver in one. Its ways to be:
#   good      the modem runs until the manager is asked to end
#   slow      the same, but it takes a while to come up
#   dead      the modem never comes up
#   deaf      the manager does not end when it is asked to
#   crashing  the round this phone has recorded, at a tenth of the time; the
#             driver finishes a restart before it lets go of the modem
#   orphan    the same round with the unchanged driver: a manager that ends in the
#             middle of a restart leaves the modem running for nobody
MANAGER = f"""#!{sys.executable}
import ctypes, os, signal, sys, time
# Only now: the other user may not be allowed to read this Python.
os.setgroups([]); os.setgid({NOBODY}); os.setuid({NOBODY})
base, mode = sys.argv[1:]
state = base + "/class/remoteproc1/state"
asked = []
signal.signal(signal.SIGTERM, lambda *_: asked.append(True))

def put(word):
    with open(state, "w") as out: out.write(word + "\\n")

def told():
    with open(state) as line: return line.read().strip()

def phases():
    if mode == "slow": yield "offline", 1.0
    while mode in ("crashing", "orphan"):
        yield from (("running", 0.53), ("crashed", 0.345), ("offline", 0.139))
    yield "running", 1e9

def modem():
    held, crashes = True, 0
    for word, seconds in phases():
        if word == "crashed":
            crashes += 1
            with open(base + "/dmesg", "a") as log:
                print("remoteproc remoteproc1: handling crash", f"#{{crashes}} in {MODEM}", file=log)
        put(word)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.005)
            leave = held and asked and mode != "deaf"
            if word == "running" and (leave or told() == "stop"):
                return put("offline")
            if leave and mode == "orphan":
                if os.fork(): os._exit(0)
                held = False
                ctypes.CDLL(None).prctl(15, b"kernel")  # its name, or it would count as the manager
                with open(base + "/orphan", "w") as out: out.write(str(os.getpid()))

try:
    held = os.open(base + "/dev/remoteproc1", os.O_RDWR)
except PermissionError:
    pass
else:
    if mode != "dead": modem()
while not asked or mode == "deaf": time.sleep(0.02)
"""


def shells() -> dict[str, list[str]]:
    found = {name: [path] for name in ("mksh", "dash") if (path := shutil.which(name))}
    busybox = os.environ.get("MAGISK_BUSYBOX")
    if busybox:
        found["magisk"] = [busybox, "ash"]
    elif path := shutil.which("busybox"):
        found["busybox"] = [path, "ash"]
    return found


class Phone:
    """A folder with the parts of a phone that the scripts touch."""

    def __init__(self, base: Path, shell: list[str]) -> None:
        self.base, self.shell, self.mode, self.pace = base, shell, "good", 0.02
        self.process: subprocess.Popen[bytes] | None = None
        self.ended = False
        self.klog, self.flag, self.dmesg = base / "kmsg", base / "flag", base / "dmesg"
        self.tile, self.calls, self.properties = base / "tile", base / "calls", base / "properties"
        self.module = base / "module"
        # Two test runs side by side must not find each other's manager.
        self.manager = base / "bin" / f"pm-{secrets.token_hex(4)}"
        for folder in ("class", "dev", "bin", "tile", "properties"):
            (base / folder).mkdir()
        shutil.copytree(MODULE, self.module)
        for number, name in enumerate(NAMES):
            self.add(number, name)
        for path in (self.klog, self.flag, self.calls, self.dmesg):
            path.touch()
        for name, value in {"sys.boot_completed": "1", "init.svc.vendor.qcrild": "running",
                            "init.svc.vendor.qcrild2": "running"}.items():
            (self.properties / name).write_text(value + "\n")
        self.command("getprop", f'cat "{self.properties}/$1" 2>/dev/null')
        self.command("setprop", f'echo "setprop $*" >> {self.calls}')
        # A program may read what is meant for the loop around it.
        self.command("cmd", f'cat > /dev/null; echo "cmd $*" >> {self.calls}')
        self.command("dmesg-standin", f"cat {self.dmesg}")
        # For the shells without Magisk's own pidof. The phone's knows processes
        # by the name the kernel gives them.
        self.command("pidof", 'for p in /proc/[0-9]*; do read -r n < "$p/comm" || continue; '
                     '[ "$n" = "$1" ] && echo "${p#/proc/}"; done 2>/dev/null | tr "\\n" " "')
        self.manager.write_text(MANAGER)
        self.manager.chmod(0o755)
        subprocess.run(["chown", "-R", f"{NOBODY}:{NOBODY}", base], check=True)

    def add(self, number: int, name: str) -> None:
        entry = self.base / f"class/remoteproc{number}"
        entry.mkdir()
        for file, word in (("name", name), ("state", "offline"), ("recovery", "disabled")):
            (entry / file).write_text(word + "\n")
        self.open(number)

    def open(self, number: int) -> None:
        """The rights that Android gives the files at every start of the phone."""
        node = self.base / f"dev/remoteproc{number}"
        node.touch()
        node.chmod(0o640)
        (self.base / f"class/remoteproc{number}/state").chmod(0o660)

    def command(self, name: str, body: str) -> None:
        path = self.base / "bin" / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def environment(self) -> dict[str, str]:
        base = self.base
        return {
            "PATH": f"{base}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "ASH_STANDALONE": "1",
            "PDX256_CLASS": f"{base}/class",
            "PDX256_DEV": f"{base}/dev",
            "PDX256_FLAG": str(self.flag),
            "PDX256_KLOG": str(self.klog),
            "PDX256_TILE": str(self.tile),
            "PDX256_MANAGER": self.manager.name,
            "PDX256_DMESG": f"{base}/bin/dmesg-standin",
            "PDX256_CACHE": f"{base}/package_cache",
            "PDX256_PACE": str(self.pace),
        }

    def run(self, *words: str, script: str = "modem.sh") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*self.shell, self.module / script, *words], env=self.environment(),
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
        )

    @contextlib.contextmanager
    def beside(self, *words: str, script: str = "modem.sh"):
        """The same, at work while the test goes on. It is killed at the end."""
        process = subprocess.Popen([*self.shell, self.module / script, *words],
                                   env=self.environment(), start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        try:
            yield process
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()

    def spawn(self) -> None:
        self.process = subprocess.Popen([self.manager, self.base, self.mode])

    def init(self) -> None:
        """Android's init: start the manager, and again each time it ends."""

        def loop() -> None:
            while not self.ended:
                self.spawn()
                assert self.process is not None
                self.process.wait()

        self.loop = threading.Thread(target=loop, daemon=True)
        self.loop.start()
        time.sleep(0.25)

    def close(self) -> None:
        self.ended = True
        if self.process and self.process.poll() is None:
            self.process.kill()
        if hasattr(self, "loop"):
            self.loop.join(5)
        orphan = self.base / "orphan"
        if orphan.exists() and orphan.read_text():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(orphan.read_text()), signal.SIGKILL)

    def read(self, name: str) -> str:
        return (self.base / name).read_text().strip()

    def mode_of(self, number: int) -> tuple[int, int]:
        """The rights of the device node and of the state file."""
        return tuple((self.base / name).stat().st_mode & 0o7777
                     for name in (f"dev/remoteproc{number}", f"class/remoteproc{number}/state"))

    def modem(self) -> str:
        return self.read("class/remoteproc1/state")

    def until(self, test, seconds: float = 10) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.01)
        return bool(test())

    def stays(self, word: str, seconds: float) -> bool:
        return not self.until(lambda: self.modem() != word, seconds)

    def called(self) -> list[str]:
        """What the scripts asked of Android, without the notices to the app."""
        return [line for line in self.read("calls").splitlines() if line != NOTICE]


OPEN, CLOSED = (0o640, 0o660), (0, 0o640)


def on_each_phone(test=None, *, only: tuple[str, ...] = ()):
    """Run a test once in every shell found here, on a fresh stand-in phone."""
    if test is None:
        return functools.partial(on_each_phone, only=only)

    @functools.wraps(test)
    def wrapper(self) -> None:
        for name, shell in shells().items():
            if only and name not in only:
                continue
            with self.subTest(shell=name), tempfile.TemporaryDirectory() as folder:
                base = Path(folder)
                base.chmod(0o755)
                phone = Phone(base, shell)
                try:
                    test(self, phone)
                finally:
                    phone.close()

    return wrapper


@unittest.skipUnless(os.geteuid() == 0, "needs root to run the manager as another user")
class ModuleTests(unittest.TestCase):
    @on_each_phone
    def test_a_start_closes_only_the_modem(self, phone: Phone) -> None:
        result = phone.run(script="post-fs-data.sh")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual([phone.mode_of(n) for n in range(3)], [OPEN, CLOSED, OPEN])
        self.assertEqual(phone.read("class/remoteproc1/recovery"), "enabled")
        self.assertEqual(phone.read("class/remoteproc0/recovery"), "disabled")
        # It counts for every processor, so it is not set while the modem is off.
        self.assertEqual(phone.read("flag"), "")
        self.assertIn("start with the modem off, state offline", phone.read("kmsg"))
        # Magisk's guide: setprop at this stage can block the start.
        self.assertEqual(phone.read("calls"), "")
        phone.init()
        self.assertEqual(phone.modem(), "offline")

    @on_each_phone
    def test_a_late_modem_entry_is_waited_for(self, phone: Phone) -> None:
        entry, away = phone.base / "class/remoteproc1", phone.base / "away"
        entry.rename(away)
        timer = threading.Timer(0.6, lambda: away.rename(entry))
        timer.start()
        self.assertEqual(phone.run("start").returncode, 0)
        timer.join()
        self.assertEqual(phone.mode_of(1), CLOSED)

    @on_each_phone
    def test_a_phone_without_a_modem_entry_is_left_alone(self, phone: Phone) -> None:
        shutil.rmtree(phone.base / "class/remoteproc1")
        self.assertEqual(phone.run("start").returncode, 1)
        self.assertIn("nothing was changed", phone.read("kmsg"))
        self.assertEqual([phone.mode_of(n) for n in (0, 2)], [OPEN] * 2)
        self.assertEqual((phone.read("flag"), phone.read("calls")), ("", ""))
        result = phone.run("on")
        self.assertEqual(result.returncode, 1)
        self.assertIn("STOP", result.stdout)

    @on_each_phone
    def test_a_first_start_that_did_not_finish_ends_the_add_on(self, phone: Phone) -> None:
        described = (phone.module / "module.prop").read_text()

        def start() -> tuple[bool, bool]:
            phone.open(1)
            self.assertEqual(phone.run(script="post-fs-data.sh").returncode, 0)
            return phone.mode_of(1) == CLOSED, (phone.module / "disable").exists()

        self.assertEqual(start(), (True, False))
        self.assertEqual(start(), (False, True))
        # The modem runs in this start, so a fault of it must not end it as well.
        self.assertEqual((phone.mode_of(1), phone.read("flag")), (OPEN, "1"))
        self.assertIn("\ndescription=It switched itself off: the first start with it did not finish. "
                      "Switch it on here to try again. Every start", phone.read("module/module.prop"))
        self.assertIn("switched itself off", phone.read("kmsg"))
        # Somebody switches it on again in the Magisk app, and this time it works.
        (phone.module / "disable").unlink()
        self.assertEqual(start(), (True, False))
        self.assertEqual((phone.module / "module.prop").read_text(), described)
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until((phone.module / "works").exists))
        # From then on a start that ends early has some other reason.
        for _ in range(3):
            self.assertEqual(start(), (True, False))

    @on_each_phone
    def test_a_modem_that_was_faster_is_switched_off_later(self, phone: Phone) -> None:
        phone.init()
        phone.run("start")
        self.assertEqual((phone.modem(), phone.mode_of(1)), ("running", CLOSED))
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until(lambda: phone.modem() == "offline"))
            self.assertTrue(phone.until(lambda: phone.called()[:3] == RADIO))

    @on_each_phone
    def test_on_and_off_and_the_button(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        first = phone.process.pid
        result = phone.run("on")
        self.assertEqual((result.returncode, phone.modem()), (0, "running"), result.stdout)
        self.assertIn("until the next restart", result.stdout)
        self.assertEqual((phone.mode_of(1), phone.read("flag")), (OPEN, "1"))
        self.assertNotEqual(phone.process.pid, first)
        phone.dmesg.write_text(f"remoteproc remoteproc1: handling crash #2 in {MODEM}\n"
                               f"remoteproc remoteproc1: handling crash #3 in {MODEM}\n"
                               "remoteproc remoteproc0: handling crash #9 in 3000000.remoteproc-adsp\n")
        self.assertIn("Switch: on\nModem:  running", phone.run("status").stdout)
        self.assertIn("Crashes: 3 since", phone.run("status").stdout)
        second = phone.process.pid
        self.assertIn("on already", phone.run("on").stdout)
        self.assertEqual(phone.process.pid, second)
        self.assertEqual(phone.called(), [])
        result = phone.run("off")
        self.assertEqual((result.returncode, phone.modem()), (0, "offline"), result.stdout)
        self.assertIn("no emergency calls", result.stdout)
        self.assertEqual((phone.mode_of(1), phone.read("flag")), (CLOSED, "0"))
        self.assertEqual(phone.called(), RADIO)
        phone.run(script="action.sh")
        self.assertEqual(phone.modem(), "running")
        phone.run(script="action.sh")
        self.assertEqual(phone.modem(), "offline")
        self.assertEqual(phone.called(), [*RADIO, *RADIO])

    @on_each_phone
    def test_the_flag_stays_while_the_phone_shuts_down(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        phone.run("on")
        (phone.properties / "sys.shutdown.requested").write_text("0reboot\n")
        phone.run("off")
        self.assertEqual(phone.read("flag"), "1")

    @on_each_phone
    def test_a_modem_that_does_not_come_up_is_switched_off_again(self, phone: Phone) -> None:
        phone.mode = "dead"
        phone.run("start")
        phone.init()
        (phone.tile / "state").touch()
        result = phone.run("on")
        self.assertEqual(result.returncode, 1)
        self.assertIn("did not start (state: offline)", result.stdout)
        self.assertIn("Restart the phone", result.stdout)
        self.assertEqual((phone.mode_of(1), phone.read("flag")), (CLOSED, "0"))
        self.assertEqual(phone.called(), ["setprop ctl.restart vendor.per_proxy", *RADIO])
        self.assertEqual(phone.read("tile/state"), "off failed")
        # The button then tries again.
        phone.mode = "good"
        self.assertEqual(phone.run("toggle").returncode, 0)
        self.assertEqual((phone.modem(), phone.read("tile/state")), ("running", "on running 0"))

    @on_each_phone
    def test_a_manager_that_does_not_end_is_left_to_init(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        phone.mode = "deaf"
        self.assertEqual(phone.run("on").returncode, 0)
        self.assertEqual(phone.called(), [])
        # The driver ends the modem even so.
        self.assertEqual(phone.run("off").returncode, 0)
        self.assertEqual(phone.modem(), "offline")
        self.assertEqual(phone.called(), ["setprop ctl.restart vendor.per_mgr", *RADIO])

    @on_each_phone
    def test_off_in_every_moment_of_a_crashing_modem(self, phone: Phone) -> None:
        phone.pace = 0.05
        phone.run("start")
        phone.init()
        for phone.mode in ("crashing", "orphan"):
            for word in ("running", "crashed", "offline"):
                with self.subTest(modem=phone.mode, moment=word):
                    self.assertEqual(phone.run("on").returncode, 0)
                    self.assertTrue(phone.until(lambda: phone.modem() == word))
                    holder = phone.process.pid
                    result = phone.run("off")
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertTrue(phone.stays("offline", 1.2))
                    # A closed node does not stop one that has it open already.
                    self.assertNotEqual(phone.process.pid, holder)

    @on_each_phone
    def test_the_installer_warns_and_refuses_another_phone(self, phone: Phone) -> None:
        app = phone.base / "new/system/product/app/Pdx256ModemSwitch"
        app.mkdir(parents=True)
        package = app / "Pdx256ModemSwitch.apk"
        package.touch()
        os.utime(package, (1199145600, 1199145600))
        cache = phone.base / "package_cache/0123abcd"
        cache.mkdir(parents=True)
        mine, others = cache / "Pdx256ModemSwitch-16--1204", cache / "Pdx256CameraButton-16-77"
        # Magisk reads customize.sh into its own installer, which offers these two.
        script = ('ui_print() { echo "$1"; }; abort() { ui_print "$1"; exit 1; }; '
                  f'MODPATH={phone.base}/new; . {phone.module}/customize.sh')
        # The first is what this phone answers: Sony renames the vendor's entry.
        for device, vendor, code in (("pdx256_r42", "XQ-FS", 0), ("pdx256", "pdx256", 0),
                                     ("pdx234", "XQ-EC", 1)):
            for entry in (mine, others):
                entry.touch()
            phone.command("getprop", f"""case $1 in "") echo '[ro.product.device]: [{device}]'
echo '[ro.product.vendor.device]: [{vendor}]'; echo '[ro.build.type]: [user]' ;;
*) echo "{vendor}72" ;; esac""")
            result = subprocess.run([*phone.shell, "-c", script], env=phone.environment(),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual((result.returncode, result.stderr), (code, ""))
            self.assertEqual("NO EMERGENCY CALLS" in result.stdout, code == 0)
            # Android would go on with the old version's manifest.
            self.assertEqual((mine.exists(), others.exists()), (code == 1, True))
        self.assertGreater(package.stat().st_mtime, time.time() - 60)

    @on_each_phone(only=("magisk", "busybox"))
    def test_the_tile_is_added_and_served(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        want, look, state = (phone.tile / name for name in ("want", "look", "state"))
        told = lambda *words: phone.until(lambda: state.read_text() == " ".join(words) + "\n")
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until(lambda: phone.called() == FIRST_TIME))
            # This call makes the app create its files.
            self.assertTrue(phone.until(lambda: phone.read("calls").endswith(NOTICE)))
            # Left over from before a restart: neither is true any more.
            state.write_text("on busy\n")
            want.write_text("on\n")
            look.touch()
            self.assertTrue(told("off", "offline"))
            self.assertTrue(phone.until(lambda: phone.read("calls").endswith(NOTICE)))
            time.sleep(0.4)
            self.assertEqual(phone.modem(), "offline")
            # Somebody looks. The answer comes even if nothing has changed.
            state.write_text("off offline\n")
            before = state.stat().st_mtime_ns
            look.write_text("look\n")
            self.assertTrue(phone.until(lambda: state.stat().st_mtime_ns > before))
            self.assertTrue(told("off", "offline"))
            want.write_text("on\n")
            self.assertTrue(told("on", "busy"))
            self.assertTrue(told("on", "running", "0"))
            phone.dmesg.write_text(f"remoteproc remoteproc1: handling crash #12 in {MODEM}\n")
            self.assertTrue(told("on", "running", "12"))
            want.write_text("reboot; rm -rf /\n")
            time.sleep(0.4)
            self.assertEqual(phone.modem(), "running")
            want.write_text("off\n")
            self.assertTrue(told("off", "busy"))
            self.assertTrue(told("off", "offline"))
            self.assertEqual(phone.mode_of(1), CLOSED)
            self.assertEqual(phone.called(), [*FIRST_TIME, *RADIO])
            want.write_text("on\n")
            self.assertTrue(told("on", "running", "12"))
            # A fault it does not come back from: the add-on switches it off itself,
            # and says why until somebody switches again.
            (phone.base / "class/remoteproc1/state").write_text("offline\n")
            self.assertTrue(told("off", "failed"))
            self.assertEqual(phone.mode_of(1), CLOSED)
            self.assertIn("stopped by a fault and stayed away", phone.read("kmsg"))
            self.assertEqual(phone.called(), [*FIRST_TIME, *RADIO, *RADIO])
            look.write_text("look\n")
            time.sleep(0.4)
            self.assertEqual(state.read_text(), "off failed\n")
            self.assertTrue(phone.read("calls").endswith(NOTICE))
        # The next start: no second tile, and the failure is forgotten.
        with phone.beside(script="service.sh"):
            self.assertTrue(told("off", "offline"))
        self.assertEqual(phone.called(), [*FIRST_TIME, *RADIO, *RADIO])

    @on_each_phone
    def test_the_watcher_leaves_a_crashing_modem_on(self, phone: Phone) -> None:
        phone.pace = 0.05
        phone.run("start")
        phone.init()
        phone.mode = "crashing"
        (phone.tile / "state").touch()
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until(lambda: phone.called() == FIRST_TIME))
            self.assertEqual(phone.run("on").returncode, 0)
            self.assertFalse(phone.until(lambda: phone.mode_of(1) != OPEN, 8))
            # "On" is what it reads most of the time. The number tells the rest. The
            # script writes this file again and again, and for a moment it is empty.
            right = re.compile(r"on (running|crashed|offline) [4-9]").fullmatch
            self.assertTrue(phone.until(lambda: right(phone.read("tile/state")), 2))

    @on_each_phone
    def test_the_watcher_waits_for_the_button(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        phone.mode = "slow"
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until(lambda: phone.called() == FIRST_TIME))
            result = phone.run(script="action.sh")
            self.assertEqual((result.returncode, phone.modem()), (0, "running"), result.stdout)
            self.assertFalse(phone.until(lambda: phone.mode_of(1) != OPEN, 1))

    @on_each_phone
    def test_a_switch_that_is_killed_halfway_is_put_right(self, phone: Phone) -> None:
        phone.run("start")
        phone.init()
        phone.mode = "dead"
        state = phone.tile / "state"
        state.touch()
        with phone.beside("on"):
            self.assertTrue(phone.until(lambda: phone.mode_of(1) == OPEN))
        self.assertEqual(state.read_text(), "on busy\n")
        with phone.beside(script="service.sh"):
            self.assertTrue(phone.until(lambda: phone.mode_of(1) == CLOSED))
            self.assertTrue(phone.until(lambda: phone.read("flag") == "0"))

    @on_each_phone
    def test_without_a_word_it_says_what_it_can_do(self, phone: Phone) -> None:
        result = phone.run()
        self.assertEqual(result.returncode, 2)
        self.assertRegex(result.stdout, r"(?s)\Apdx256 modem switch.*"
                                        r"modem.sh status   show the state \(changes nothing\)\n\Z")

    def test_words_and_files_of_the_add_on(self) -> None:
        properties = dict(
            line.split("=", 1) for line in (MODULE / "module.prop").read_text().splitlines()
        )
        self.assertEqual(properties["id"], "pdx256-modem-switch")
        self.assertTrue(properties["versionCode"].isdigit())
        self.assertIn("emergency calls", properties["description"])
        manifest = (MODULE.parent / "app/AndroidManifest.xml").read_text()
        self.assertIn(f'android:versionCode="{properties["versionCode"]}"', manifest)
        self.assertEqual("setprop " + (MODULE / "system.prop").read_text().replace("=", " "),
                         RADIO[0] + "\n")
        for path in MODULE.glob("**/*"):
            if path.is_file():
                self.assertNotIn(b"\r", path.read_bytes(), path)
        self.assertFalse((MODULE / "install.sh").exists())


if __name__ == "__main__":
    unittest.main()
