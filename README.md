# Sony Xperia 1 VII · pdx256

Unofficial LineageOS 23.2 bring-up for the XQ-FS72. The reference build is Customized TW 71.1.A.2.265, with the `sun` vendor SKU. This repository contains separate recovery and framework products, a recovery build helper, a local firmware extractor and experimental radio sources.

**Experimental.** A first fastboot package, without Google apps, is on the [Releases page](https://github.com/TacitusVox/pdx256-lineage/releases). It was installed on one XQ-FS72 only; read its README before you use it. Do not install anything else built from this tree.

## Current status

**23 December 2026: slot B starts.** [Two repairs, the Google apps tool, the fastboot package and the notes](bringup/slot-b/). A clean install on a freshly formatted data partition starts as well. The test phone restarts often and has a known modem fault; treat stability as unknown. The paragraphs below describe the state before that.

[Kernel build changes, three-way LOW patch, host tests and slot B results through R5.76](bringup/) · [TeamWin and OrangeFox engineering updates](https://github.com/TacitusVox/pdx256-twrp/tree/main/bringup)

**The normal slot B installation boot-looped.** The separate DSU guest result below covers a different boot path. R5.76 stopped during a diagnostic transfer before B was activated. The new source is for review.

The three-image LineageOS guest booted through DSU on one phone and could return to Sony. Later private builds achieved LTE data and two-way call audio. After a separate modem policy experiment on that device, Android reported an NR secondary serving channel alongside LTE in five of six guest samples. Band numbers and traffic carried on NR remain unverified. These observations cover a limited trial.

| Area | Source and current limits |
| --- | --- |
| DSU guest | [Framework product](device/sony/pdx256_r42) and [IMS, VoLTE and audio integration](experiments/radio). The combined Make recipe still needs a private build with the matching dependencies. |
| 5G | [Read-only NR observer and offline policy comparison](experiments/rf). The installer and proprietary policy files are excluded. |
| Modem stability | [MSS v1.5 R2 source and simulations](experiments/mss). The Sony helper requires a property missing from the tested guest. Assume the guest has no managed protection until verified. |
| Recovery and installation | [Standalone OTA and custom recovery plan](docs/standalone.md). The recovery build has only been inspected offline. |

### Check a Lineage session

Capture the report while still in the guest. Keep it outside the repository. An Android bug report may include a screenshot, identifiers and private logs. Review only the filtered output before sharing.

```sh
mssdir=$(mktemp -d "$HOME/xperia-lineage-mss-XXXXXXXX") &&
    adb -d bugreport "$mssdir/guest.zip" &&
    python3 -IB tools/lineage_mss.py "$mssdir/guest.zip"
```

The local [reader](tools/lineage_mss.py) checks selected fields in the primary text entry and skips previous-boot kernel sections. It reports retained kernel times, numbered MSS faults, park and start messages, radio reset indications and signs of a worker. A process listing can hide arguments. A device can rotate or suppress kernel messages. Zero matches cannot certify a crash-free boot. Magisk's daemon alone cannot establish that the Sony worker has a lease or that the kernel is armed.

## Extract the stock files locally

Use Linux, Python 3.11 or later and `liblz4.so.1`. Run as an ordinary user. The extractor operates entirely on files. It needs no network connection, Android source tree, root access or attached phone. It does not run anything from the firmware. Extraction is independent of the recovery build.

From a clone or an unpacked source archive, use the following commands in the project root.

```bash
python3 -IB . --self-test
python3 -IB . --list
python3 -IB . --extract --source /path/to/XQ-FS72_Customized_TW_71.1.A.2.265
```

The PC-only extractor ZIP also runs directly, for example `python3 -I ~/Downloads/pdx256-blobs-r11.zip --extract`. Use `--images /path/to/local-images` instead of `--source` for unmodified, expanded partition images. The default selection uses `system.img`, `system_ext.img` and `vendor.img`. Running every group also requires `product.img`. The system reader handles both system-as-root and traditional images. No boot images are needed.

With no input flag, the extractor looks for size-matched sets under `~/xperia-265/local-images` and `~/xperia-265/pdx256-*/local-images` first. Otherwise it reads `~/xperia-265/XQ-FS72_Customized_TW_71.1.A.2.265/super_X-FLASH-ALL-B083.sin`. A hash mismatch stops extraction. Explicitly select the correct source if that happens.

The SIN reader checks the factory layout, reconstructs the selected partitions and a small ODM reference in temporary files, and checks each selected image against [the recorded factory digests](pdx265/pins.json). Allow 3.36 GiB for the default temporary images or 7.21 GiB for every group, plus the selected file copies and 256 MiB of headroom. The SIN reader processes the full stream even for a small selection. Existing image input avoids temporary reconstruction. It uses one process at reduced CPU priority. Image hashes identify the reference build and do not authenticate Sony signatures.

### Scope

R1.1 defaults to the 11 new paths in [the selection](pdx265/selection.json). They cover the camera apps’ required Java libraries, IMS native dependency candidates and missing audio policy includes. Keep the earlier 108 files in their original R1 folder. The two extractions are independent and no build imports the files automatically.

To select a subset, append `--groups camera-libs` or name several groups. To repeat the original 108 files, append `--groups ims camera vendor-ims vendor-camera vendor-fingerprint vendor-audio`. To collect all 119 together, include the three new group names in the same `--groups` list.

| Group | Files | Purpose |
|---|---:|---|
| `camera-libs` | 4 | `com.sony.device` and `jp.co.sony.mc.misctasdklibrary` JARs and XML declarations |
| `ims-native` | 4 | Qualcomm IMS RTP service and diagnostic dependencies |
| `vendor-audio-includes` | 3 | Hearing aid, remote submix and stub policy includes |
| `ims` | 34 | Qualcomm telephony, IMS, JNI, JARs, permissions |
| `camera` | 7 | Sony camera, CameraCommon, calibration app and related declarations |
| `vendor-ims` | 12 | Radio and IMS service references |
| `vendor-camera` | 26 | Sony camera provider, implementation libraries and startup |
| `vendor-fingerprint` | 7 | Standard fingerprint service and Sony Rbs extension |
| `vendor-audio` | 22 | Audio HAL, routing, mixers and SKU policy variants |

These are candidates for review. No group is a complete dependency list. Keep the stock vendor implementation together while evaluating framework compatibility. Review permission XML individually. The tool copies regular files and skips symbolic links. For the IMS app it selects the actual JNI libraries under `system_ext/lib64`. Build recipes may need to re-create links and handle SELinux policy, app signing, linker visibility, services, and compatibility declarations. Never drop these files wholesale into a production build.

### Output and privacy

Each run creates a new private directory under `~/xperia-265/pdx256-blobs-r11-*/review`. Use `--output PATH` to change the parent outside the firmware directory and all Git or Android checkouts. The tool publishes the review folder locally only after all selected files verify.

- `private/` holds the original file bytes with host execute permissions removed. Keep these files local.
- `SHA256SUMS` supports a second local verification with `sha256sum -c SHA256SUMS` from the review directory.
- `candidates.txt` records paths, grouped for review. It is not wired into the build.
- `pdx256-blobs-r11-report.json` contains partition and file digests, Android paths, sizes, original modes, native dependencies and selected APK, JAR and XML metadata. Review it before sharing. A metadata warning means the verified file needs a second inspection.

Never commit firmware, extracted binaries, local reports, keys, device logs or build output. The extractor contains no upload feature.

## Recovery source

The six files in [device/sony/pdx256](device/sony/pdx256) match the R3.2 and R3.3 recovery experiments. The product requests `recoveryimage` on `lineage_pdx256-bp4a-userdebug` and uses a separate stock kernel. The recovery product does not consume the extracted files. It excludes userdata from its fstab. Boot control can still change device metadata.

Use an existing trusted [LineageOS 23.2 source tree](https://github.com/LineageOS/android/tree/lineage-23.2) with its platform and QCOM repositories. Keep this project outside that tree. Do not start another build against a running checkout.

```bash
bash tools/recovery-build.sh --check /path/to/lineage-23.2
PDX_JOBS=4 bash tools/recovery-build.sh --build /path/to/lineage-23.2
```

The check verifies selected dependencies and upstream init script digests. The build copies the device directory if absent and stops on differences. The standalone helper sets `OUT_DIR=out-pdx256` under that checkout and skips repository sync. The managed R3.3 launcher uses `out` instead and includes its own offline comparison. Keep using the same launcher to preserve incremental build output.

Qualcomm’s recovery boot-control service uses a GPT helper that requests kernel headers separately from the kernel build. The helper packages the checkout's Bionic ARM64 userspace headers under the selected output directory. It exports `TARGET_PREBUILT_KERNEL_HEADERS` and checks the Make export before building. See [the Soong selection rule](https://github.com/LineageOS/android_build_soong/blob/9aa045a2aef10b8089e32e847fed26d9aa3d61be/cc/cc.go#L3244-L3265). The archive is for the recovery experiment only. A full vendor build may need additional device-specific interfaces.

The public helper only checks that Android produced a nonempty image. Signing uses the platform's development key. Image structure, the factory chain of trust, hardware operation and safe recovery procedures all require separate verification.

## Testing

The included tests use synthetic ext4, A/B metadata, split sparse SIN, LZ4, ELF and APK examples. They compare both system partition layouts through direct image and SIN extraction, check hash failures, reject symlinks and guard against accidental writes inside checkouts. Passing them does not establish that any Xperia hardware feature works.


Run the independent host suites from this directory with Python 3.11+, liblz4, Git, a C compiler, pthreads and standard Linux tools. No attached phone is required.

```sh
python3 -IB . --self-test
PYTHONPATH=experiments/radio python3 -B -m unittest discover -s experiments/radio/tests
python3 -IB -m unittest discover -s experiments/rf/tests
python3 -IB -m unittest discover -s tools/tests
python3 -IB experiments/mss/check.py
```
