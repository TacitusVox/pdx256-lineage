# LineageOS for the Sony Xperia 1 VII

Unofficial LineageOS 23.2 (Android 16) for the model **XQ-FS72**, code name `pdx256`, as a zip for a recovery.
Experimental, made by one person with one phone.

**Download:** [Releases page](https://github.com/TacitusVox/pdx256-lineage/releases). TWRP and OrangeFox:
[pdx256-twrp](https://github.com/TacitusVox/pdx256-twrp).

> [!WARNING]
> - **Only for Sony's firmware 71.1.A.2.265, which is Android 16.** Sony has had Android 17 for this model since
>   October 2026, and nobody has tried to go back from there. In a recovery the installer refuses every other version
>   of Sony's Android. `flash.sh`, the way from a PC, cannot see the version: it asks you. So look at it yourself.
> - **Do not rely on this phone in an emergency.** Emergency calls were never tried.
> - **Do not use the package of 23 December 2026**, if you still have it. It can leave the phone unable to start.
>   [What is wrong with it](#what-is-wrong-with-the-package-of-23-december-2026)

## Install

**The guide is README.txt in the zip.** On the Releases page it lies beside the zip, and its name ends with
`README.txt`. Read it before you begin: it says what to save, what to remove first, and what to do if something goes
wrong. In short:

1. The phone has to be [what the zip needs](#what-it-needs).
2. Then the zip:
   - **TWRP and this project's LineageOS are on the phone already:** Advanced > ADB Sideload, and `adb sideload` with the
     zip on the PC. Your data stays.
   - **Sony's Android is on the phone:** unpack the zip on a PC and run its `flash.sh`, and write TWRP only after it
     has said DONE. In this order, because TWRP was never started with Sony's kernel. **Nobody has installed it this
     way on a phone yet.** Please say in an [issue](https://github.com/TacitusVox/pdx256-lineage/issues) how it went.
3. Google apps, if you want them: [MindTheGapps](https://github.com/MindTheGapps/16.0.0-arm64/releases) for Android 16,
   in the recovery right after the zip, before the first start. Press Back after the zip, not Reboot System.
4. If another Android was on the phone before, last of all: Wipe > Format Data. It erases the phone.

## Does it work?

What was seen on the test phone up to 28 December 2026, and what nobody has tried. The modem of the test phone has a
fault, so it cannot tell how well calls and mobile data work on a healthy one.

| Part | State |
|---|---|
| Installation with TWRP by ADB sideload, over an earlier build of this project | works, with MindTheGapps after it, and with a start image that has Magisk 31.1 in it and was put together on a PC. The way through the Magisk app was not tried on a phone |
| Installation with OrangeFox, from an SD card, or from Sony's Android | not tried on a phone. Only `flash.sh check`, which looks and writes nothing, was |
| Screen, touch, fingerprint, speakers, microphone, vibration, rotation, flashlight, SD card, USB file transfer, Wi-Fi | work |
| Headphone jack, Bluetooth with a watch | work. If a watch can control the phone, the screen may light up every few seconds. Switch off "Input device" on its page in the Bluetooth settings. Pairing the watch again switches it on again |
| Bluetooth headphones, hands-free sets, keyboards | not tried |
| Camera button | a quick press takes a screenshot, holding it opens the camera, and in the camera app it is the shutter |
| Photos | work, with a button for each of the three lenses on the back. There are no photo effects: choosing one closed the app at every start, until its storage was cleared |
| Video | the picture turned white at times on the test phone, under Sony's Android too. Whether other phones do that is not known |
| Brightness | automatic, with Sony's own curve. With kept data switch it on once: Settings > Display > Adaptive brightness |
| A crash of the modem | restarts the modem alone. With an add-on that did the same, the test phone came through 72 of 79 recorded crashes. In the other 7 the whole phone restarted |
| Calls, text messages (SMS), mobile data | work on the test phone with one carrier, as long as its modem runs. Not tried on a phone with a healthy modem |
| Picture messages (MMS) | not tried |
| Calls over LTE | offered with every carrier, tried with one |
| **Emergency calls** | **never tried. Do not rely on this phone for them** |
| Wi-Fi calling, eSIM | do not work |
| Wi-Fi in detail | set to show each network an address of its own, which was checked on a PC only. Wi-Fi 7, 6 GHz and a hotspot with 5 GHz are switched on and were not tried |
| NFC, wireless charging, the microphone of a headset | not tried |
| Always-on display, lighting up for notifications, charging limit, wireless display (Miracast) | missing |
| Apps that ask Google whether the phone is unchanged, such as banking apps | may refuse to run |
| The encrypted data in the recovery | the recoveries cannot open it: no backup of it, and no files from it |
| PIN in the first set-up | the step repeats without end. Skip it and set the PIN later in Settings |
| Google apps | not included. There is room for them, and MindTheGapps installs after the zip |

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

Its name is `lineage-23.2-pdx256-experimental-20261223`, in two parts. It was taken down on 25 December.

**Step 6 of its README.txt is `fastboot set_active b`.** The package fills only a part of slot B. The bootloader, the
modem, `init_boot`, `vendor_boot` and `dtbo` are not in it, and nothing checks whether yours are there. A phone that is
switched to such a slot may not start at all. Besides, every crash of the modem restarts the whole phone, and it does not
check Sony's firmware.

- **You have written it and not run step 6:** stay on the slot you are on, and do not switch.
- **It runs from slot B, and slot B had Sony's firmware 71.1.A.2.265 when you wrote it:** the new zip goes over it like
  any other. It writes to the slot that runs, and your data stays. If slot B had another version, ask first in an
  [issue](https://github.com/TacitusVox/pdx256-lineage/issues). The zip does not notice that.
- **You have run step 6 on a phone that ran from slot A, and it does not start:** switch it off with volume up and power,
  until it has vibrated three times. Then hold volume up and plug in the cable. If the light turns blue, fastboot still
  works: try `fastboot set_active a`. If Sony's Android does not start then either, take the way back below.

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
| [addons](addons) | the camera button, and what else LineageOS has to know about this phone |
| [rom](rom) | the installer in the zip |
| [kernel](kernel) | the kernel: everything it was built from, and how to build it. The zip has the same one as the package of 23 December |
| [experiments/mss](experiments/mss) | the four changed kernel files and the experiment they belong to |
| [docs/boot-loop.md](docs/boot-loop.md) | why LineageOS did not start at first, and the two repairs. **Read it before you build** |
| [docs/extract-firmware.md](docs/extract-firmware.md) | a tool that takes the needed files out of Sony's firmware |
| [tools/policy_gate.py](tools/policy_gate.py) | checks finished images for the first cause of the boot loop |

### How the images were made

- `system`, `system_ext` and `product` are LineageOS 23.2 with `device/`, `experiments/radio` and `bringup` in it. The
  commits of all 1164 projects are in [docs/build-manifest.xml](docs/build-manifest.xml), which is the file
  `/product/etc/build-manifest.xml` of the images. For the same sources, copy it to `.repo/manifests/` of a LineageOS
  tree and run `repo init -m build-manifest.xml` (not tried here).
- The repairs came later. They were put into the finished images on a PC: the settings of the table below, everything
  in [addons](addons) but the modem switch, two more entries in `/product/etc/init/pdx256.rc`, and room for Google
  apps. README.txt lists them.
- For calls the images also hold seven files of Sony and Qualcomm: `ims.apk`, `QtiTelephonyService.apk`, two libraries
  and three JAR files.
- `vendor`, `odm`, `vendor_dlkm`, `system_dlkm`, `vendor_boot` and `dtbo` come from Sony's firmware 71.1.A.2.265. In
  `system`, `system_ext`, `vendor` and `odm`, text files of the security policy are shortened ones.
  [Do not build on the partitions of this zip](docs/boot-loop.md).
- `init_boot` is Sony's with a list of partitions added, `fstab.qcom`. It tells Android not to compare `system`,
  `system_ext` and `product` with their signed tables. Otherwise it would undo what a package like MindTheGapps
  changes.
- `boot` is [Google's kernel with three additions](kernel).
- `vbmeta` and `vbmeta_system` carry a signature of this project's private key.

### What the tree can do

With the missing files in place, these two commands build LineageOS's half. Nobody has done that from this
repository yet. `brunch` and `m bacon` stop, because this product has no `boot` and no `vendor`.

```
lunch lineage_pdx256_r42-bp4a-user
m systemimage systemextimage productimage
```

These repairs are in the tree and in the images of the zip. **No image has been built from this tree with them yet:**

| Fault | Repair |
|---|---|
| Bluetooth, headphone jack | properties in [product.prop](device/sony/pdx256_r42/product.prop) |
| Camera button does nothing | [gpio-keys.kl](device/sony/pdx256_r42/keylayout/gpio-keys.kl) names its full press |
| A crash of the modem restarts the phone | `persist.vendor.ssr.restart_level` in product.prop, and [pdx256.rc](device/sony/pdx256_r42/init/pdx256.rc) |
| Camera app closes after a photo effect | `ro.camerax.extensions.enabled=false` in product.prop hides the effects |
| No room for Google apps | reserved sizes in [BoardConfig.mk](device/sony/pdx256_r42/BoardConfig.mk) |
| Calls over LTE with few carriers | [experiments/radio](experiments/radio) |

The rest is in [addons](addons) and not in the tree yet: the screenshot and the buzz of the camera button, automatic
brightness, the buttons for the lenses, the Wi-Fi settings, battery, vibration, volume and the switch for the smooth
display. Three repairs are in the images only, as a few lines in `/product/etc/init/pdx256.rc`: two helper programs of
the vendor are stopped, with Google apps the phone knows Google's key server, and text messages arrive.
[The page on calls and mobile data](experiments/radio#text-messages) says how. Still open: eSIM and Wi-Fi calling.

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

The tests of the installer and of the add-ons are named in [rom](rom#tests) and [addons](addons#tests).

## Licences

Everything in this repository is under **GPL-2.0-only** ([text](COPYING)), the pages too, except:

| Files | Licence |
|---|---|
| `device/` without the key map below, `bringup/low/` without `assets554.py`, `experiments/radio/radio.mk`, `kernel/trusted-key.patch` | Apache-2.0 ([text](LICENSE-Apache-2.0)) |
| `rom/` | MIT ([text](rom/licenses/MIT.txt)). `NOTICE.txt` and the texts in `licenses/` belong to others |
| `device/sony/pdx256_r42/keylayout/gpio-keys.kl` | BSD-3-Clause, from a file of The Linux Foundation. The text is in it |
| `kernel/manifest.xml`, `kernel/xperia_factory_gki.pem`, `docs/build-manifest.xml` | made from Google's and LineageOS's public data. This project claims nothing in them |

The source of LineageOS is at <https://github.com/LineageOS>, branch `lineage-23.2`, and for the parts that LineageOS
takes over unchanged at <https://android.googlesource.com>. The exact commit of every project is in
[docs/build-manifest.xml](docs/build-manifest.xml). The projects with `remote="aosp"` in that file are at Google's
address. This project belongs neither to LineageOS nor to Sony.
