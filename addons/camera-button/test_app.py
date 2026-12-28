#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Run the key handler and its page in Robolectric, a simulated Android on the PC.

    test_app.py [--tools DIR]

Needs a JDK 21 or newer and Maven, which fetches Robolectric once.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import simulator

if __name__ == "__main__":
    raise SystemExit(simulator.main(__doc__, HERE / "app"))
