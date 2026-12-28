#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Build the camera button add-on: the key handler, its overlay and the Magisk zip.

    build.py --out DIR

Needs a JDK 17 or newer. See addons/apk.py for the tools it fetches.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import apk

if __name__ == "__main__":
    raise SystemExit(apk.main(__doc__, HERE, "pdx256-camera-button", {
        "app": "system/product/app/Pdx256CameraButton/Pdx256CameraButton.apk",
        "overlay": "system/product/overlay/Pdx256CameraButtonOverlay.apk",
    }))
