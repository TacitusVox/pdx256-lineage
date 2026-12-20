# From a Lineage guest to a standalone Xperia 1 VII build

The goal is a signed, sideloadable full OTA ZIP for an unlocked XQ-FS72 on the documented Sony 71.1.A.2.265 firmware baseline. A successful installation should boot LineageOS without DSU. A separate recovery image and a tested first-install procedure may be required to get there. These are design notes. No image or ZIP in this project is cleared for flashing.

## Current evidence

- The [guest product](../device/sony/pdx256_r42/lineage_pdx256_r42.mk) builds system, system_ext and product. It explicitly excludes boot, init_boot, vendor_boot, recovery, vbmeta, vendor, ODM, both DLKM images, super and generic OTA packaging. The working guest uses the host kernel and vendor stack. It has a separate userdata environment. A successful reboot from DSU back to Sony tests a different path from restoring a replaced OS.
- The [recovery configuration](../device/sony/pdx256/BoardConfig.mk) targets a dedicated, slotted, 100 MiB recovery partition with a v4 header, no embedded kernel, 4 KiB pages and an LZ4 ramdisk. It also describes separate boot, init_boot, vendor_boot and dtbo partitions. A prior Lineage recovery image passed structural checks offline. Its development signing key differed from the Sony-delegated recovery key. Hardware boot and device acceptance remain unverified.
- In the reference installation only A had a populated Android system. The B recovery/fastbootd route has yet to restore that installation. Preserve it during bring-up. Restoring boot_a alone cannot undo changes to super, metadata, recovery, the other boot images or userdata.
- The modem policy change was a separate experiment. A working SIM or 5G indicator does not verify the MSS helper. Keep RF writes, Magisk, experimental recovery and device-specific state out of the base ROM installer.

## Proposed order

1. **Prove a way home.** Save private backups off the device. Audit the actual live slot map, boot control metadata, dynamic partition geometry, snapshot state, firmware versions, boot chain and rollback indexes. Verify what a full .265 restoration would overwrite and rehearse the recovery path on suitable test hardware. Preserve device-specific calibration and provisioning. Stop if the only known route depends on partitions the installer would replace.
2. **Make the guest changes reproducible.** Build the working radio, IMS and audio configuration from source with locally extracted dependencies. Check overlays, service startup, signatures, permission lists, SELinux enforcing, VINTF and vendor interfaces. Re-run the guest regressions before changing the installation method. Add narrowly scoped, read-only MSS telemetry to a development build first. Confirm the live counter and policy with the same boot identity. Treat a Lineage-native recovery worker as a separate opt-in port with its own identity checks and state.
3. **Define a full device product.** Keep the guest and recovery targets intact. For each physical and logical partition, specify whether the release builds it, requires an exact installed base or supplies it through a locally assembled package. Check dependencies for both boot slots. The current 18 GiB super configuration describes a group with 4 MiB reserved outside it and seven logical partitions (system, system_ext, product, vendor, odm, system_dlkm and vendor_dlkm). Reconcile this with the device's metadata and Virtual A/B snapshot space. Verify the kernel and module ABI, both ramdisks, DTBO, vendor components, boot control HAL and AVB chains as a set. Keep private blobs and release keys outside Git.
4. **Bring up recovery separately.** Validate the device-specific boot path and a reliable return to Sony before any write test. Prefer a TWRP device tree as the first interactive recovery. Start with the existing partition map, board settings and USB setup. Verify compatibility with this generation of Android and its kernel-free recovery image. Do not assume a generic temporary boot command can start a ramdisk-only image. Retain the Lineage recovery tree for comparison.
5. **Generate and inspect the update offline.** Produce target-files, sign them with private release keys and use the matching Android releasetools to create a full A/B OTA. Inspect the signed payload, metadata, device assertions, postinstall operations, AVB descriptors and partition map. Check the reconstructed target images and recovery's OTA trust keys. Document how the first install populates the target slot, including all firmware dependencies. An update to an existing installation can have different requirements.
6. **Validate on dedicated hardware.** Establish first-install data formatting and encryption requirements before touching user data. Plan for a wipe. Test sideload, boot success, snapshot merge, a second OTA, interrupted update recovery, restoration and a clean return to stock. Exercise display, touch, charging, camera, fingerprint, SIM, voice in both directions, SMS, LTE, NR, Bluetooth, Wi-Fi, suspend and modem faults across reboots. Track the crash counter independently of Android uptime. Publish install instructions only after these checks.

## Recovery milestones

| Stage | Required demonstration |
| --- | --- |
| Boot and return | Boot with the correct kernel and vendor ramdisk. Verify display, touch, key handling, thermal and battery information, ADB, logs and the route back. Inspect any boot-control writes. |
| Partition access | Verify read-only logical mounts, slot selection, fastbootd and snapshot awareness. Prevent destructive options during initial testing. The current [fstab](../device/sony/pdx256/init/recovery.fstab) deliberately leaves out /data. |
| Sideload | Test OTA signature verification and full payload application, boot-control updates and merge completion. Confirm the recovery can handle Virtual A/B and the desired package format before relying on it. A working menu or USB connection is insufficient. |
| Storage | Test microSD and USB storage. Treat Android 16 file-based encryption and metadata decryption as a separate project. Host sideload can be developed before browsing decrypted internal storage. |
| OrangeFox | Reuse the tested device configuration if its build branch supports this layout. Review dedicated A/B settings, update hooks and recovery persistence. Leave automatic recovery replacement on both slots disabled during bring-up. |

## Reference material

- [Android boot partitions and dedicated recovery](https://source.android.com/docs/core/architecture/partitions/generic-boot)
- [Virtual A/B and snapshot merge](https://source.android.com/docs/core/ota/virtual_ab)
- [AOSP OTA build tools](https://source.android.com/docs/core/ota/tools)
- [Team Win's Sony device index](https://twrp.me/Devices/Sony/)
- [OrangeFox build guide](https://wiki.orangefox.tech/dev/building) and [build variables](https://wiki.orangefox.tech/dev/build_vars)
