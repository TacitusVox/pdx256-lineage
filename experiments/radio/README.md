# Calls and mobile data

What LineageOS needs on this phone to use Qualcomm's modem software for calls over LTE and for the
sound of calls. The files that belong to Sony and Qualcomm are not here.

## What is known

- In an early trial mobile data worked, and calls had sound in both directions: one phone, one carrier,
  LineageOS started as a guest beside Sony's Android (Dynamic System Updates).
- The images of 23 December 2026 contain all the parts below, except that their carrier entry holds for
  a single carrier and that `persist.dbg.volte_avail_ovr` is not set. So calls over LTE are offered with
  few carriers. The files here hold for every carrier. **That was not tried with a second carrier.**
- The modem of the test phone has a fault. Nobody has tried calls, SMS and data on a healthy phone.
- With the images of 23 December 2026 the phone sends text messages and receives none.
  [Below](#text-messages) is why.
- **Emergency calls were never tried.**
- Wi-Fi calling and eSIM do not work. The parts for them are not here.
- A 5G connection was reported once in the early trial, after a change to settings of the modem that is
  not part of the images.

## The parts

| Part | Where it comes from | What it does |
|---|---|---|
| `org.codeaurora.ims` with `libimscamera_jni.so` and `libimsmedia_jni.so` | Sony's firmware | Qualcomm's service for calls over LTE |
| [Pdx256ImsMmTelOverlay](overlay) | here | makes Android's phone service use it |
| [Pdx256VoLteFrameworkOverlay](volte) | here | says that this phone can make calls over LTE |
| [Pdx256VoLteCarrierOverlay](volte/carrier) | here | offers them with every carrier |
| `QtiTelephonyService` | Sony's firmware | Qualcomm's helper app for calls and their sound |
| `qtiaudiohalvendorextn`, `libaudiohalvendorextn` | LineageOS's Qualcomm audio sources | the sound system's side of it. Android waits for it when it is switched on and missing |
| three properties | [radio.mk](radio.mk) | network choice with 5G, the sound adapter, calls over LTE |

## Text messages

The radio's program `qcrilNrd` takes its settings from an SQLite table and not from Android's properties. The
vendor image has that table in `/vendor/etc/qcril_database/qcrilNr.db` and copies it to
`/data/vendor/radio/qcrilNr_prebuilt.db` at every start. In it `persist.vendor.radio.poweron_opt` is 1: the
radio keeps every incoming message until the telephony part of Sony's Android asks for it. LineageOS does not
have that part. So messages went out, and none came in. With the value changed to 0 by hand, the first one
arrived on the test phone. With the images of the LineageOS zip they arrive without that.

LineageOS changes the same value for the Xperia 1 VI, in
[qcril-database](https://github.com/LineageOS/android_device_sony_sm8650-common/tree/lineage-23.2/qcril-database).
There the changed table goes into the vendor image. The images of this project leave Sony's vendor image as it
is. Their `product` brings the table with this one value changed, and `/product/etc/init/pdx256.rc` copies it
over the vendor's at every start. From that copy the radio makes the table it works with, `qcrilNr.db`, but only
if it has none. So a phone with data from an older build gets the changed table there too, once.

The device tree here does not do this yet.

## Put it into a build

You need a LineageOS 23.2 tree for this chipset with
[device/sony/pdx256_r42](../../device/sony/pdx256_r42) and
[vendor/pdx256_private_r45](../../vendor/pdx256_private_r45/Android.bp). Read
[why LineageOS did not start at first](../../docs/boot-loop.md) before you begin. Nobody has built
[radio.mk](radio.mk) as it stands here. The private build used a recipe of its own.

1. Take the files out of Sony's firmware with [the extractor](../../docs/extract-firmware.md), groups `ims`
   and `ims-native`. Put the three Java libraries where `Android.bp` in `vendor/pdx256_private_r45` expects
   them. Copy their three XML files from the same firmware to the names below, and put `pdx256-` in front
   of the JAR's file name inside each, because that is how the JARs are installed:

   | In the firmware | In `vendor/pdx256_private_r45` |
   |---|---|
   | `system_ext/etc/permissions/qti_telephony_hidl_wrapper.xml` | `r45a/pdx256-qti_telephony_hidl_wrapper.xml` |
   | `system_ext/etc/permissions/qti_telephony_utils.xml` | `r45a/pdx256-qti_telephony_utils.xml` |
   | `product/etc/permissions/ims_ext_common.xml` | `r45a/pdx256-ims_ext_common.xml` |

2. Write modules for the IMS app, its two libraries and `QtiTelephonyService`, and name them in
   `vendor/pdx256_private_r45/radio-private.mk`. The table below says where everything has to end up.
3. Copy this folder to `device/sony/pdx256_r42/radio` and add to your product:

   ```make
   PDX256_EMPTY_VENDOR_CARRIER_CONFIG_VERIFIED := true
   $(call inherit-product, device/sony/pdx256_r42/radio/radio.mk)
   ```

   The first line adds the carrier overlay. It replaces the whole list `res/xml/vendor.xml` of
   CarrierConfig, so check first that this list is empty in your tree and that no other overlay fills it:
   `python3 -I check_radio.py --carrier-config packages/apps/CarrierConfig`
4. Build with `lunch lineage_pdx256_r42-bp4a-user` and
   `m systemimage systemextimage productimage`. `brunch` and `m bacon` stop, because this product has no
   `boot` and no `vendor`.

Where the parts belong, all paths in `system_ext`:

| Part | Place and conditions |
|---|---|
| IMS app | `priv-app/ims/ims.apk`, with Sony's signature, and its libraries in `lib64` |
| Its permissions | `etc/permissions/pdx256-ims-privapp.xml` allows `org.codeaurora.ims` the six permissions that [check_radio.py](check_radio.py) lists. `etc/sysconfig/pdx256-ims-users.xml` installs it for the user types FULL and SYSTEM |
| `QtiTelephonyService` | `app/QtiTelephonyService/QtiTelephonyService.apk`, an ordinary app. `etc/sysconfig/pdx256-qti-audio-users.xml` installs it for SYSTEM only. **Sign it with the platform certificate of your build.** With another signature the system stopped at every start. With `MODIFY_AUDIO_ROUTING` allowed in the file above it started, but this app crashed again and again ([why](../../docs/boot-loop.md#2-one-permission-was-missing-from-a-list)) |
| Sound adapter | build both modules from the Qualcomm audio sources of your LineageOS tree |

**The security policy.** LineageOS's part and Sony's part together do not pass a compile with neverallow
checks, and they need not. Android's own `init` compiles them without. Never take rules out to make that
compile pass: that is how the phone came to restart at every start.

## Checks

They read files on the PC and need no phone.

```sh
PYTHONPATH=experiments/radio python3 -B -m unittest discover -s experiments/radio/tests
python3 -I experiments/radio/check_radio.py --carrier-config packages/apps/CarrierConfig
python3 -I experiments/radio/check_radio.py --system-ext FOLDER
```

The last one takes a folder with the content of a finished `system_ext` and checks that every part is in
its place. The `system_ext` of 23 December 2026 passes. It says nothing about signatures, and nothing about
whether a call works.
