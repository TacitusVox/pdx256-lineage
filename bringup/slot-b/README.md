# Slot B starts: two repairs, Google apps, and a fastboot package

Tools and notes from 22 and 23 December 2026. The R5.71 installation of LineageOS 23.2 on slot B looped. With the repairs below it starts, and it starts on a freshly formatted data partition too. **Experimental: one XQ-FS72 on Sony TW 71.1.A.2.265. The test phone has a modem fault that restarts it, and after the clean install it restarted often; whether that is the phone alone is not established.**

Everything here runs on the PC. No tool talks to the phone, creates a key or stores a passphrase.

| Tool | What it does |
| --- | --- |
| [b_policy_fix.py](tools/b_policy_fix.py), [policy_gate.py](tools/policy_gate.py) | The start loop: `/odm/etc/selinux/precompiled_sepolicy` had been compiled from trimmed sources. Replaces that one file with the policy init would compile itself, and re-signs `vbmeta_b`. A second command adds one missing privileged-permission entry. |
| [b_fastboot_pkg.py](tools/b_fastboot_pkg.py) | Collects the images of slot B, repairs included, into a folder with a flash script for fastbootd that checks the phone's layout before it writes. |
| [b_gapps.py](tools/b_gapps.py) | Puts a MindTheGapps package into `product` and `system_ext` on the PC, because the sealed images are exactly full, and checks the privileged-permission lists first. |
| [b_sign_app.py](tools/b_sign_app.py) | `QtiTelephonyService.apk` had kept the signature of Android's public test key. Gives it the build's platform signature so that `com.qti.phone` gets its role. |
| [release_pkg.py](tools/release_pkg.py) | Packs the tested image set, or a recovery image, into zips with a README that says what was and was not tested. |
| [bt_props.sh](tools/bt_props.sh) | Sets the Bluetooth device class and classic profile properties the build lacks (needs root). |
| [mss_recovery.sh](tools/mss_recovery.sh) | Switches the modem's remoteproc recovery on (needs root). |

## Notes

- [Why slot B looped, and the small repair](docs/lineage-b-bootloop.md)
- [First start of the repaired slot B](docs/b-first-start.md)

The notes were written beside a private record. Links that leave this folder (`../port/…`, `review-findings.md`) point to material that is not published here.

## What a clean install showed

After all images were written again and the data partition was formatted from [the project's TeamWin recovery](https://github.com/TacitusVox/pdx256-twrp/tree/main/bringup/stage1), LineageOS started and encrypted the new filesystem. The earlier network block and the Bluetooth settings crash, both caused by data inherited from Sony's system, are gone with that data. Still open: Bluetooth classic pairing needs the properties above; call audio is untested; the restarts.

## Tests

~~~bash
python3 -I tools/test_policy_gate.py
python3 -I tools/test_release_pkg.py
~~~

The other four test files rebuild images with files of the R5.59, R5.71 and R5.76 kits (`ext546.py`, `avbtool.py` and others) and expect them under `port/` beside `tools/`, as in the private record. They do not run from this folder alone.
