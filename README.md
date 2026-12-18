# Sony Xperia 1 VII · pdx256

Unofficial LineageOS 23.2 bring-up for the XQ-FS72. The reference build is Customized TW 71.1.A.2.265, with the `sun` vendor SKU. This repository contains a recovery-only device tree, a build helper, an offline extraction tool and a list of candidate files.

**Experimental source only. No flashable release or validated boot path. Do not install a build from this tree.**

## Extract the stock files locally

Use Linux, Python 3.11 or later and `liblz4.so.1`. Run as an ordinary user. The extractor operates entirely on files. It needs no network connection, Android source tree, root access or attached phone. It does not run anything from the firmware. Extraction is independent of the recovery build.

From a clone or an unpacked source archive, use the following commands in the project root.

```bash
python3 -IB . --self-test
python3 -IB . --list
python3 -IB . --extract --source /path/to/XQ-FS72_Customized_TW_71.1.A.2.265
```

The standalone ZIP also runs directly, for example `python3 -I ~/Downloads/pdx256-blobs-r1.zip --extract`. Use `--images /path/to/local-images` instead of `--source` for unmodified, expanded partition images. For all groups this requires `product.img`, `system_ext.img` and `vendor.img`. No boot images are needed.

With no input flag, the extractor looks for size-matched sets under `~/xperia-265/local-images` and `~/xperia-265/pdx256-*/local-images` first. Otherwise it reads `~/xperia-265/XQ-FS72_Customized_TW_71.1.A.2.265/super_X-FLASH-ALL-B083.sin`. A hash mismatch stops extraction. Explicitly select the correct source if that happens.

The SIN reader checks the factory layout, reconstructs the selected partitions and a small ODM reference in temporary files, and checks each selected image against [the recorded factory digests](pdx265/pins.json). For all groups allow 6.27 GiB for temporary images plus space for the copies. Existing image input avoids temporary reconstruction. It uses one process at reduced CPU priority. Image hashes identify the reference build and do not authenticate Sony signatures.

### Scope

The [first selection](pdx265/selection.json) contains 108 regular files. To narrow it, append an option such as `--groups ims camera`. The default includes every group.

| Group | Files | Purpose |
|---|---:|---|
| `ims` | 34 | Qualcomm telephony, IMS, JNI, JARs, permissions |
| `camera` | 7 | Sony camera, CameraCommon, calibration app and related declarations |
| `vendor-ims` | 12 | Radio and IMS service references |
| `vendor-camera` | 26 | Sony camera provider, implementation libraries and startup |
| `vendor-fingerprint` | 7 | Standard fingerprint service and Sony Rbs extension |
| `vendor-audio` | 22 | Audio HAL, routing, mixers and SKU policy variants |

These are candidates for review. No group is a complete dependency list. Keep the stock vendor implementation together while evaluating framework compatibility. Review permission XML individually. The tool copies regular files and skips symbolic links. For the IMS app it selects the actual JNI libraries under `system_ext/lib64`. Build recipes may need to re-create links and handle SELinux policy, app signing, linker visibility, services, and compatibility declarations. Never drop these files wholesale into a production build.

### Output and privacy

Each run creates a new private directory under `~/xperia-265/pdx256-blobs-r1-*/review`. Use `--output PATH` to change the parent outside the firmware directory and all Git or Android checkouts. The tool publishes the review folder locally only after all selected files verify.

- `private/` holds the original file bytes with host execute permissions removed. Keep these files local.
- `SHA256SUMS` supports a second local verification with `sha256sum -c SHA256SUMS` from the review directory.
- `candidates.txt` records paths, grouped for review. It is not wired into the build.
- `pdx256-blobs-r1-report.json` contains partition and file digests, Android paths, sizes, original modes, native dependencies and selected APK, JAR and XML metadata. Review it before sharing. A metadata warning means the verified file needs a second inspection.

Never commit firmware, extracted binaries, local reports, keys, device logs or build output. The extractor contains no upload feature.

## Recovery source

The six files in [device/sony/pdx256](device/sony/pdx256) match the R3.2 recovery experiment. It requests `recoveryimage` on `lineage_pdx256-bp4a-userdebug` and uses a separate stock kernel. The recovery product does not consume the extracted files. It excludes userdata from its fstab. Boot control can still change device metadata.

Use an existing trusted [LineageOS 23.2 source tree](https://github.com/LineageOS/android/tree/lineage-23.2) with its platform and QCOM repositories. Keep this project outside that tree. Do not start another build against a running checkout.

```bash
bash tools/recovery-build.sh --check /path/to/lineage-23.2
PDX_JOBS=4 bash tools/recovery-build.sh --build /path/to/lineage-23.2
```

The check verifies selected dependencies and upstream init script digests. The build copies the device directory if absent and stops on differences. The standalone helper sets `OUT_DIR=out-pdx256` under that checkout and skips repository sync. The managed R3.2 launcher uses `out` instead and includes its own offline comparison. Keep using the same launcher to preserve incremental build output.

The public helper only checks that Android produced a nonempty image. Signing uses the platform's development key. Image structure, the factory chain of trust, hardware operation and safe recovery procedures all require separate verification.

## Testing

The included tests use synthetic ext4, A/B metadata, split sparse SIN, LZ4, ELF and APK examples. They compare direct image extraction with the SIN route, check hash failures, reject symlinks and guard against accidental writes inside checkouts. Passing them does not establish that any Xperia hardware feature works.
