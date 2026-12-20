# SPDX-License-Identifier: GPL-2.0-only
"""Run only local, synthetic host tests. No Android device is used."""
from pathlib import Path
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parent
    for script, *args in (
        ("tests/diff_test.py",),
        ("tests/run.py", "src"),
        ("tests/threads.py",),
        ("tests/protocol.py",),
        ("helper/radio_tests.py",),
        ("helper/sim_tests.py",),
        ("helper/switch_tests.py",),
        ("helper/platform_tests.py",),
    ):
        print(f"Running {script}", flush=True)
        subprocess.run([sys.executable, "-IB", script, *args], cwd=root, check=True)


if __name__ == "__main__":
    main()
