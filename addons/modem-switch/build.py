#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the modem switch add-on: the tile app and the Magisk zip around it.

    build.py --out DIR

Needs a JDK 17 or newer. See addons/apk.py for the tools it fetches.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apk

if __name__ == "__main__":
    raise SystemExit(apk.main(__doc__, HERE, "pdx256-modem-switch", {
        "app": "system/product/app/Pdx256ModemSwitch/Pdx256ModemSwitch.apk",
    }))
