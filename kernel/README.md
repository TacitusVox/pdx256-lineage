# The kernel of the published images

`boot_b.img` in the package of 23 December 2026 and `boot.img` in the LineageOS zip are the same file.
It holds Google's Android Common Kernel with three additions. All of them are here, so that anybody
can build this kernel again. The kernel is GPL-2.0 ([licence text](../experiments/mss/COPYING)). The
`README.txt` in the package of 23 December says that it was built from Sony's kernel source. That is
wrong. Where this page says "the package", it means that one.

| | |
|---|---|
| Source | Android Common Kernel, tag `android15-6.6-2026-04_r12`, commit `41ff9038d2aa956980600d81634432b2571fcf97`, Linux 6.6.127 |
| Everything the build needs | the 34 projects in [manifest.xml](manifest.xml), each at the commit that was used |
| Build target | `//common:kernel_aarch64_dist` |
| The kernel calls itself | `6.6.127-android15-8-maybe-dirty-4k` |
| Kernel inside `boot_b.img` | 36,866,560 bytes, SHA-256 `3bded2bf06191569b111b971918ee0a47cbc72914c2b838eb83e03bc6ba393b9` |
| `boot_b.img` | 100,663,296 bytes, SHA-256 `7ce5616a23dd90305c7b1bd295cb3dc7dc9a794ae25302ac2d908b720a433ae2` |

Sony's Android on this phone uses the same source. The kernel in firmware 71.1.A.2.265 is Google's
[release build 15449138](https://ci.android.com/builds/submitted/15449138/kernel_aarch64/latest),
byte for byte: SHA-256 `51c5f9bef2b59f3ac9868d033aa7a71d06d2c74f1e3ca8190e0aff8d2fc49b86`.

## What was added

1. **Four changed files** for starting the modem and for handling its crashes, in
   [experiments/mss/src/drivers/remoteproc](../experiments/mss/src/drivers/remoteproc). They belong
   to an experiment that is switched off in the published images. [Its page](../experiments/mss)
   says what it does.
2. **One certificate**, [xperia_factory_gki.pem](xperia_factory_gki.pem). It belongs at
   `common/xperia_factory_gki.pem`.
3. **One line in the build rules** that names the certificate: [trusted-key.patch](trusted-key.patch).

Nothing else was changed. The configuration of the published kernel, which the phone shows in
`/proc/config.gz`, differs from the one in Google's build in one line:
`CONFIG_SYSTEM_TRUSTED_KEYS="xperia_factory_gki.pem"`.

### Why the certificate

The partition `system_dlkm` holds 95 kernel modules. Google built and signed them together with the
kernel of build 15449138, with a key that was made for that one build. A kernel that you build has
another key. It takes Google's modules for unsigned and refuses those that use protected parts of
the kernel. That hits 81 of the 95. One of them is `rfkill`, which both Wi-Fi and Bluetooth need.
These numbers were worked out from the kernel's source and from the modules. A kernel without the
certificate was never tried on the phone.

The certificate is the public half of Google's key. It holds no secret, and it is not a file of
Sony's: it stands in the kernel that Google publishes for build 15449138. SHA-256 of its DER form:
`9c35dd8aa1dada9cfc76b9c34becd64daa2b1e0edb2d30edc3c54b45b40370aa`.

## Build it

You need a Linux PC, `git`, `patch` and Google's
[repo](https://source.android.com/docs/setup/download). `PUB` is your copy of this repository.

```sh
PUB=/path/to/pdx256-lineage
mkdir pdx256-kernel && cd pdx256-kernel
repo init -u https://android.googlesource.com/kernel/manifest -b common-android15-6.6-2026-04
cp "$PUB/kernel/manifest.xml" .repo/manifests/pdx256.xml
repo init -m pdx256.xml
repo sync -c

cp "$PUB"/experiments/mss/src/drivers/remoteproc/remoteproc_* common/drivers/remoteproc/
cp "$PUB/kernel/xperia_factory_gki.pem" common/
patch -p1 < "$PUB/kernel/trusted-key.patch"
tools/bazel run //common:kernel_aarch64_dist -- --destdir="$PWD/dist"
```

The release was built without a network connection, with this longer form of the last command:

```sh
tools/bazel --batch run --jobs=4 --make_jobs=4 --spawn_strategy=processwrapper-sandbox \
    --color=no --curses=no --strategy=DdkHeadersArchive=processwrapper-sandbox \
    --verbose_failures //common:kernel_aarch64_dist -- --destdir=DIRECTORY
```

Your kernel cannot have the SHA-256 of the published one, because every build makes a new key.
Compare these two things instead.

**The symbols.** All 9,525 exported symbols must have the checksums of Google's build. Sony's
modules in `vendor_dlkm` and `vendor_boot` were made for them, and the kernel refuses a module whose
checksums differ. One more `#include` in a driver can be enough to change them.

```sh
base=https://ci.android.com/builds/submitted/15449138/kernel_aarch64/latest/raw
curl -L "$base/kernel_aarch64_Module.symvers" | cut -f1,2 | sort > google.txt
cut -f1,2 dist/kernel_aarch64_Module.symvers | sort | cmp - google.txt && echo "symbols: the same"
```

**The certificate.** This must print the file's name:

```sh
common/scripts/extract-ikconfig dist/Image | grep CONFIG_SYSTEM_TRUSTED_KEYS
```

## From the build to `boot_b.img`

The build also writes `dist/boot.img`, which holds the kernel and no ramdisk. For the package it got
the size of the phone's partition and a signature of this project's private key. That key is not
public. Use your own.

```sh
avbtool=prebuilts/kernel-build-tools/linux-x86/bin/avbtool
$avbtool erase_footer --image dist/boot.img
$avbtool add_hash_footer --image dist/boot.img --partition_name boot --partition_size 100663296 \
    --algorithm SHA256_RSA4096 --key YOUR-KEY.pem --rollback_index 1788220800 \
    --prop com.android.build.boot.os_version:15 \
    --prop com.android.build.boot.security_patch:2026-09-01
```

The published image has one more property, `com.android.build.boot.fingerprint`, with a name for the
build.

The `vbmeta` in the package names this project's key for `boot`, so a `boot` with your key does not
match it. This bootloader accepts such a difference for `init_boot`. Whether it does for `boot` was
not checked. Have your way back ready, and never answer a refusal with `--disable-verity` or
`--disable-verification`: [this phone refuses that](../README.md#never-do-this).

## The kernel modules in the package and in the zip

| Partition | Where they come from | Source |
|---|---|---|
| `system_dlkm` | Google's build 15449138. All 95 modules are Google's, byte for byte | the same commit of the kernel. Google used `build/kernel` at `6524d522479e9c95ee529a8d117e6c8e79a6608d` and otherwise the commits in [manifest.xml](manifest.xml) |
| `vendor_dlkm` | Sony's firmware 71.1.A.2.265. This project changed none of them. GPL-2.0 | [Sony's source archive for 71.1.A.2.265](https://opendevices.sony.net/file/download/open-source-archive-for-71-1-a-2-265), 1.38 GB, published on 27 October 2026. It was not opened for this page |

`vendor_boot` holds more of Sony's modules. They are GPL-2.0 too, and their source is the same archive
of Sony's. The package of 23 December did not have this image. The LineageOS zip has it, as Sony ships
it.

## What was checked

- The published kernel is the result of this build. It has run with LineageOS on one XQ-FS72 since
  22 December 2026.
- `python3 -I kernel/test_kernel.py` compares the four files, the certificate and the 34 commits with
  what the build recorded, and tries the patch.
- The patch fits Google's file at the commit in the manifest. All 34 commits can still be fetched.
  The two packing commands were tried on Google's own `boot.img`.
- Nobody has repeated the whole build from this page yet. If you do, please say how it went.
