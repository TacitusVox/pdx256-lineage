# Take files out of Sony's firmware

LineageOS needs some of Sony's and Qualcomm's own files, for example for calls and for the camera. They
may not be published, so this repository has a tool that copies them out of the firmware on your PC. It
works on files only: no phone, no network, no root, and it runs nothing from the firmware.

It knows one firmware: **XQ-FS72, "Customized TW", 71.1.A.2.265**. It checks every partition against
[recorded SHA-256 values](../pdx265/pins.json) and stops with any other.

You need Linux, Python 3.11 or later, `liblz4.so.1`, and up to 8 GB of free space.

```sh
python3 -IB . --self-test       # tests with made-up data, no firmware needed
python3 -IB . --list            # the 119 files
python3 -IB . --extract --source /path/to/XQ-FS72_Customized_TW_71.1.A.2.265
```

`--source` is the folder with Sony's `super_X-FLASH-ALL-B083.sin`. If you already have the unpacked
partitions `system.img`, `system_ext.img`, `product.img` and `vendor.img`, use `--images FOLDER`
instead. `--groups` takes only some of the files:

| Group | Files | Content |
|---|---:|---|
| `ims` | 34 | Qualcomm's telephony and IMS (calls over LTE): apps, libraries, permission lists |
| `ims-native` | 4 | libraries that these need |
| `vendor-ims` | 12 | their other half in `vendor`, for reference |
| `camera` | 7 | Sony's camera apps |
| `camera-libs` | 4 | Java libraries that these need |
| `vendor-camera` | 26 | camera service of the vendor, for reference |
| `vendor-fingerprint` | 7 | fingerprint service, for reference |
| `vendor-audio` | 22 | audio service, its routes and mixers, for reference |
| `vendor-audio-includes` | 3 | audio policy files that these include |

No group is a complete list of what a feature needs, and nothing is added to a build automatically.
`vendor` stays as Sony made it, so its files are only there to read.

## The result

Each run makes a new folder `~/xperia-265/pdx256-blobs-…/review`, or in another place with
`--output FOLDER`:

- `private/` has the files, without the right to run them. **Keep them to yourself.** They belong to
  Sony and Qualcomm.
- `SHA256SUMS` checks them once more: `sha256sum -c SHA256SUMS`.
- `candidates.txt` is the list of paths.
- `pdx256-blobs-r11-report.json` holds sizes, digests, needed libraries and some app details. Read it
  before you give it to anybody.
