# LineageOS for the Sony Xperia 1 VII

Unofficial LineageOS 23.2 (Android 16) for the model **XQ-FS72**, code name `pdx256`. Experimental, made by
one person with one phone.

> [!WARNING]
> **There is nothing here yet that you should install.** The package of 23 December 2026 from the
> [Releases page](https://github.com/TacitusVox/pdx256-lineage/releases) can leave your phone unable to
> start. Its step `fastboot set_active b` is the dangerous one.
> [What is wrong with it](#what-is-wrong-with-the-package-of-23-december-2026)

A zip for TWRP and OrangeFox is in preparation. The recoveries themselves are in
[pdx256-twrp](https://github.com/TacitusVox/pdx256-twrp).

## Does it work?

LineageOS has been running on the test phone since 22 December 2026. The table says what was seen there up to
24 December, and what nobody has tried. The modem of the test phone has a fault, so it cannot tell much about
calls and mobile data.

| Part | State |
|---|---|
| Screen, touch, fingerprint, speakers, microphone, vibration, rotation, flashlight, SD card, USB file transfer, Wi-Fi | work |
| Photos | work. The camera app has a button for only one of the three lenses on the back. It closes, and keeps closing, once you choose a photo effect. Clearing its data helps |
| Video | the picture turned white at times on the test phone, under Sony's Android too. Whether other phones do that is not known |
| Headphone jack, camera button, pairing with a watch | do not work in the package. They worked after missing settings were added by hand |
| Bluetooth headphones, hands-free sets, keyboards | not tried. They cannot work in the package, because the same settings are missing |
| Brightness | by hand only, no automatic brightness. The right end of the slider is much brighter than Sony allows indoors |
| A crash of the modem | restarts the whole phone. That happens on every phone, because a setting is missing |
| Calls, SMS, mobile data | not tried on a phone with a healthy modem. In an early trial, mobile data worked and calls had sound in both directions, with one carrier |
| Calls over LTE | offered with few carriers. With any other, normal calls are not possible where 2G and 3G are switched off |
| **Emergency calls** | **never tried. Do not rely on this phone for them** |
| Wi-Fi calling, eSIM | do not work |
| NFC, wireless charging, the microphone of a headset | not tried |
| Wi-Fi in detail | networks see the real hardware address of the phone. The hotspot uses 2.4 GHz only. Wi-Fi 7 and 6 GHz probably stay off |
| PIN in the first set-up | the step repeats without end. Skip it and set the PIN later in Settings |
| Google apps | not included, and the images have no room for them |

## What it needs

This holds for every LineageOS from this project. The order matters.

1. **An Xperia 1 VII of the model XQ-FS72.** No other model was ever tried.
2. **Sony's firmware 71.1.A.2.265, before you unlock the bootloader.** Settings > About phone shows the
   version. LineageOS here runs on Sony's part of Android from exactly this version. Nobody has tried another
   one, older or newer. Sony gives a phone with an unlocked bootloader no more updates. The phone's own
   update may go past this version: Sony has had Android 17 for this model since October 2026. If you cannot
   get 71.1.A.2.265, stop here and leave the bootloader as it is. Nobody has tried to go back to it from a
   newer version.
3. **An unlocked bootloader.** Unlocking erases the phone. Remove the Google account and the screen lock in
   Sony's Android first, and once more before LineageOS goes on if you have set Sony's Android up again in
   between. Its theft protection can stay on otherwise, and LineageOS then takes no PIN and no app.
   [Sony's page](https://opendevices.sony.net/aosp-on-xperia-open-devices/get-started/unlock-bootloader)
   explains it.
4. **Sony's complete firmware for your phone on a PC**, and a program that can write it, before you begin.
   [The way back](#the-way-back-to-sonys-android) needs both.

## Never do this

- **Never switch to the slot that your phone does not run from**, with `fastboot set_active` and its letter.
  The phone has two sets of system partitions, A and B, and one of them can be empty or old, the bootloader
  included. A phone that is switched to such a slot may not start at all, not even into fastboot. Sony's own
  firmware package puts an Android into slot A only.
- **Never write `vbmeta` with `--disable-verity` or `--disable-verification`**, whatever a guide for other
  phones says. This bootloader refuses it, shows "Your device is corrupt" and marks the slot as unable to
  start. Way back: write the unchanged `vbmeta` of the same package to the same slot, then run
  `fastboot set_active` with the letter of that same slot.
- **Never lock the bootloader again** while anything but Sony's own firmware is on the phone. It would
  refuse to start.

## What is wrong with the package of 23 December 2026

Its name is `lineage-23.2-pdx256-experimental-20261223`, in two parts.

- **Step 6 of its README.txt is `fastboot set_active b`.** The package fills only a part of slot B. The
  bootloader, the modem, `init_boot`, `vendor_boot` and `dtbo` are not in it, and nothing checks whether
  yours are there. LineageOS's own instructions for the three Xperia 1 models before this one copy such
  partitions to the other slot first, because the phone can be lost without them.
- It writes to slot B, whatever slot your phone runs from. On a phone that runs from B it replaces the only
  system.
- It needs Sony's firmware 71.1.A.2.265 and does not check that.
- Every crash of the modem restarts the whole phone.
- `fastboot set_active a`, its way back, does not bring Sony's Android back. On the test phone Sony's Android
  did not start any more after LineageOS had used the data.
- Google apps cannot be added. The way that its README.txt names needs files that are not public.
- Its README.txt says that the kernel was built from Sony's source. It is [Google's kernel](kernel).

**If you have written it and not run step 6:** stay on the slot you are on, and do not switch.

**If you have run step 6 on a phone that ran from slot A, and it does not start:** switch it off with volume
up and power, until it has vibrated three times. Then hold volume up and plug in the cable. If the light turns
blue, fastboot still works: try `fastboot set_active a`. If Sony's Android does not start then either, take
the way back below.

## The way back to Sony's Android

Only Sony's complete firmware brings Sony's Android back. **It erases the phone, and nobody has gone this
way from LineageOS yet.** This is what is known:

- XperiFirm downloads the firmware and Newflasher writes it. Both are programs of other people, from the XDA
  forum.
- **Slot A has to be active before Newflasher starts.** Sony's package 71.1.A.2.265 holds an Android for
  slot A only, and Newflasher writes the rest to the slot that is active. The test phone was updated like
  this once while slot B was active, and did not start until it was on slot A.
- `fastboot getvar current-slot` shows the active slot. If your phone ran from slot A until you switched it,
  `fastboot set_active a` is right. In every other case slot A can be old or empty. Do not switch then, and
  ask first in an [issue](https://github.com/TacitusVox/pdx256-lineage/issues).
- If Newflasher asks whether to keep `userdata`, answer `n`. Sony's Android did not start with the data that
  LineageOS had used.
- If LineageOS still starts, first remove the Google account and the screen lock in its settings. Otherwise
  Sony's Android may let nobody in without that account.

## For builders

Here is the source of what is special to this phone, and some tools. There is no firmware here. **The images
cannot be built again from this repository alone**: files of Sony and Qualcomm are missing, and so are the
steps that joined the two halves and signed them.

| Folder | Content |
|---|---|
| [device/sony/pdx256_r42](device/sony/pdx256_r42) | the product for LineageOS's half: `system`, `system_ext` and `product` |
| [experiments/radio](experiments/radio) | calls and mobile data |
| [bringup](bringup) | the change to LineageOS's own code: a switch for the modem in Settings |
| [kernel](kernel) | the kernel: everything it was built from, and how to build it |
| [experiments/mss](experiments/mss) | the four changed kernel files and the experiment they belong to |
| [docs/boot-loop.md](docs/boot-loop.md) | why LineageOS did not start at first, and the two repairs. **Read it before you build** |
| [docs/extract-firmware.md](docs/extract-firmware.md) | a tool that takes the needed files out of Sony's firmware |
| [tools/policy_gate.py](tools/policy_gate.py) | checks finished images for the first cause of the boot loop |

### How the images were made

- `system`, `system_ext` and `product` are LineageOS 23.2 with the parts above. The commits of all 1164
  projects are in [docs/build-manifest.xml](docs/build-manifest.xml), which is the file
  `/product/etc/build-manifest.xml` of the images. For the same sources, copy it to `.repo/manifests/` of a
  LineageOS tree and run `repo init -m build-manifest.xml` (not tried here).
- For calls they also hold seven files of Sony and Qualcomm: `ims.apk`, `QtiTelephonyService.apk`, two
  libraries and three JAR files.
- `vendor`, `odm`, `vendor_dlkm` and `system_dlkm` come from Sony's firmware 71.1.A.2.265. In `vendor` and
  `odm`, files of the security policy were changed. [Do not build on these two](docs/boot-loop.md).
- `boot` is [Google's kernel with three additions](kernel).
- `vbmeta` and `vbmeta_system` carry a signature of this project's private key.

### What the tree can do

With the missing files in place, these two commands build LineageOS's half. Nobody has done that from this
repository yet. `brunch` and `m bacon` stop, because this product has no `boot` and no `vendor`.

```
lunch lineage_pdx256_r42-bp4a-user
m systemimage systemextimage productimage
```

These repairs are in the tree and not in the package of 23 December. **No image has been built from this tree
with them yet, and none with them has run on a phone:**

| Fault | Repair | Tried? |
|---|---|---|
| Bluetooth, headphone jack | properties in [product.prop](device/sony/pdx256_r42/product.prop) | yes, added by hand on the phone, with a watch and with headphones on a cable. The watch then lit the screen every few seconds, until "Input device" was switched off on its page in the Bluetooth settings |
| Camera button does nothing | [gpio-keys.kl](device/sony/pdx256_r42/keylayout/gpio-keys.kl) names its full press | yes, added by hand on the phone |
| A crash of the modem restarts the phone | `persist.vendor.ssr.restart_level` in product.prop, and [pdx256.rc](device/sony/pdx256_r42/init/pdx256.rc) | the property, by hand on the phone |
| Camera app closes after a photo effect | `ro.camerax.extensions.enabled=false` in product.prop hides the effects | no |
| No room for Google apps | reserved sizes in [BoardConfig.mk](device/sony/pdx256_r42/BoardConfig.mk) | no, only the sizes were calculated |
| Calls over LTE with few carriers | [experiments/radio](experiments/radio) | no, not with a second carrier |

Still open: automatic brightness, the other lenses in the camera app, a random Wi-Fi address and the 5 GHz
hotspot (each needs an overlay, and LineageOS's trees for the Xperia 1 VI show how), eSIM and Wi-Fi calling.

### Tests

They run on a Linux PC with Python 3.11 or later and need no phone.

```sh
python3 -IB . --self-test                  # firmware extractor. Needs liblz4
python3 -IB kernel/test_kernel.py          # needs patch
python3 -IB tools/test_policy_gate.py      # needs secilc and libsepol 3.4 or later
python3 -IB experiments/mss/check.py       # needs Git and a C compiler
PYTHONPATH=experiments/radio python3 -B -m unittest discover -s experiments/radio/tests
(cd bringup && python3 -B -m unittest discover -s low && python3 -IB low/host/check.py low/assets/tele)   # JDK 17+
```

## Licences

| Files | Licence |
|---|---|
| `kernel/README.md`, `kernel/test_kernel.py`, `experiments/mss/`, `tools/`, `bringup/low/assets554.py` | GPL-2.0-only ([text](experiments/mss/COPYING)) |
| `device/` without the key map below, the rest of `bringup/low/`, `experiments/radio/radio.mk`, `kernel/trusted-key.patch` | Apache-2.0 ([text](bringup/low/LICENSE-Apache-2.0)) |
| `device/sony/pdx256_r42/keylayout/gpio-keys.kl` | BSD-3-Clause, from a file of The Linux Foundation. The text is in it |
| `kernel/manifest.xml`, `kernel/xperia_factory_gki.pem`, `docs/build-manifest.xml` | made from Google's and LineageOS's public data. This project claims nothing in them |
| `__main__.py`, `pdx265/`, the rest of `experiments/radio/`, `vendor/`, the rest of `docs/` | not chosen yet |

The source of LineageOS is at <https://github.com/LineageOS>, branch `lineage-23.2`, with the exact commits in
[docs/build-manifest.xml](docs/build-manifest.xml). This project belongs neither to LineageOS nor to Sony.
