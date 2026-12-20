# SPDX-License-Identifier: Apache-2.0
import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lineage_mss as mss

HEADER = "------ KERNEL LOG (dmesg) ------"
FAULT = "<3>[   31.461234] remoteproc remoteproc4: handling crash #8 in 4080000.remoteproc-mss"
NAME = "bugreport-test-1.txt"


def report(lines, named=True, extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        if named:
            z.writestr("main_entry.txt", NAME + "\n")
        z.writestr(NAME, "\n".join(lines))
        if extra:
            z.writestr(extra, HEADER + "\n" + FAULT)
    stream.seek(0)
    return "\n".join(mss.summarize(stream))


class BugreportTest(unittest.TestCase):
    def test_current_only(self):
        result = report([
            HEADER, FAULT, FAULT,
            "<5>[ 31.5] 4080000.remoteproc-mss parked after crash #8, cellular unavailable",
            "<6>[ 131.01] managed MSS start #1 after crash #8",
            "<6>[ 133.00] remote processor 4080000.remoteproc-mss is now up",
            "------ 1.2s was the duration of 'KERNEL LOG (dmesg)' ------",
            FAULT.replace("#8", "#12"), "------ LAST KMSG ------", FAULT.replace("#8", "#13"),
        ], extra="FS/sys/fs/pstore/console-ramoops-0")
        self.assertIn("highest handled #=8", result)
        self.assertIn("parked=1 | managed starts=1 | up=1", result)
        self.assertIn("last=133.0", result)

    def test_other_processor_and_pstore(self):
        result = report([HEADER, FAULT.replace("-mss", "-adsp"), FAULT.replace("-mss", "-mss2"),
                         "------ LAST KMSG (/proc/last_kmsg) ------", FAULT], named=False)
        self.assertIn("handled lines=0", result)
        self.assertIn("highest handled #=unseen", result)

    def test_logcat_and_process(self):
        result = report([
            "------ PROCESSES AND THREADS (ps -A) ------", "root 132 magiskd",
            "root 333 /data/adb/magisk/busybox ash /data/adb/xperia-mss-v15/watch.sh",
            "------ KERNEL LOG (logcat -b kernel) ------", "--------- beginning of kernel",
            "12-19 18:03:14.010 root 0 0 E : crash detected in 4080000.remoteproc-mss: type fatal",
            "--------- beginning of main", FAULT, "------ RADIO LOG (logcat -b radio) ------",
            "12-19 18:03:15.101 RILJ: RIL_UNSOL_MODEM_RESTART hidden detail",
            "------ SYSTEM PROPERTIES (getprop) ------", "[ro.gsid.image_running]: [1]",
            "[ro.semc.version.sw_revision]: [71.1.A.2.265]", "[ro.lineage.version]: [hidden detail]"])
        self.assertIn("command visible=True", result)
        self.assertIn("sw_revision match=yes", result)
        self.assertIn("detected=1", result)
        self.assertIn("handled lines=0", result)
        self.assertIn("reset mentions=1", result)
        self.assertNotIn("hidden detail", result)

    def test_missing_data_is_unknown(self):
        result = report([HEADER, "dmesg: Permission denied", "------ RADIO LOG (logcat) ------"],
                        extra="bugreport-separate.txt")
        self.assertIn("kernel log unavailable", result)
        self.assertIn("Radio log unavailable", result)
        self.assertNotIn("handled lines=0", result)

    def test_ambiguous_and_unsupported_archives(self):
        with self.assertRaises(ValueError):
            report([HEADER], named=False, extra="bugreport-second.txt")
        with self.assertRaises(ValueError):
            report(["------ LAST KMSG ------", FAULT])
        with self.assertRaises(ValueError):
            report([HEADER, "x" * (mss.LINE_LIMIT + 1)])


if __name__ == "__main__":
    unittest.main()
