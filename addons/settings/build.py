#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the settings add-on: small overlays and the Magisk zip around them.

    build.py --out DIR

Needs a JDK 17 or newer. See addons/apk.py for the tools it fetches.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apk

if __name__ == "__main__":
    raise SystemExit(apk.main(__doc__, HERE, "pdx256-settings", {
        "screen": "system/product/overlay/Pdx256Screen.apk",
        "screen-start": "system/product/overlay/Pdx256ScreenStart.apk",
        "wifi": "system/product/overlay/Pdx256Wifi.apk",
        "lenses": "system/product/overlay/Pdx256Lenses.apk",
        "values": "system/product/overlay/Pdx256Values.apk",
        "switches": "system/product/overlay/Pdx256Switches.apk",
        "calls": "system/system_ext/overlay/Pdx256VoLteCarrierOverlay.apk",
    }))
