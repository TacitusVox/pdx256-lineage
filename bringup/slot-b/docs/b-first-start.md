# First start of the repaired slot B, as a trial

This is a runbook for one supervised start of LineageOS on B after [the policy repair](lineage-b-bootloop.md#the-small-repair-as-a-tool). It is written so that Sony on A and its data come back unchanged. Every command is typed by the owner. Nothing here has been run on the phone.

**What the trial can show.** Whether init now gets past the point where it stopped, and how far the kernel, storage, display and Sony's vendor services get.

**What it will probably not show.** A usable LineageOS. B starts on the data Sony's Android created. A different system on existing data often stops at the start animation or restarts its services over and over, because the system apps carry other signatures. The DSU guest had its own empty data. Daily use of LineageOS needs a fresh data partition, and that is a separate decision for later.

## How the trial protects the data

| Mechanism | Evidence |
|---|---|
| The data partition is f2fs with `checkpoint=fs`. A slot that is not marked good gets it mounted without checkpoints, so everything written is dropped at the next restart. | Owner's readback of `/vendor/etc/fstab.*`, 22 December 2026. `system/vold/Checkpoint.cpp` lines 307–334. |
| With `persist.vold.dont_commit_checkpoint=1` the storage daemon returns before it marks the slot good and before it commits. Old encryption keys are then never replaced. | `Checkpoint.cpp` lines 182–189, android16-qpr2. [Before the next start of B](lineage-b-bootloop.md#before-the-next-start-of-b). |
| The property is stored on the data partition, so it is set from Sony and read by B. | It is a `persist.` property. B has no other source for it without a new image. |

### The trap in this route, and its guard

Selecting A again in fastboot clears A's "good" mark. Every recorded return shows it: `slot-successful:a` is `yes` before and `no` after, with the retry count back at 7 ([R5.71](../port/evidence/20261222-163918-r5.71.json) `/operations/return`, [R5.73](../port/evidence/20261222-172248-r5.73.json), [R5.74a](../port/evidence/20261222-180423-r5.74a.json), [R5.75](../port/evidence/20261222-182346-r5.75.json) `/return_a`). Sony therefore also starts without checkpoints after a return, until its own start completes and commits.

With the property still at 1, Sony would not commit either. Everything done on Sony after the return would be dropped at its next restart, including an attempt to clear the property, and A would use one of its seven retries per start.

The guard is a one-line Magisk start script on A that sets the property back to 0 at every Sony start, before Sony's start completes. B has no Magisk and never runs it. The manual way out, if the guard ever fails, is to set the property to 0 and then run `vdc checkpoint commitChanges` as root (`system/vold/vdc.cpp` line 206).

## Before

1. A current copy of everything on the phone that matters exists somewhere else.
2. `sh /data/local/tmp/pdxfix/phone-fix.sh check` reports the pair as `fixed`.
3. Battery above 50 %. Sony unlocked, USB debugging on.

## Steps

All phone commands run through `adb shell "su -c '…'"` while Sony runs.

1. **Install the guard.** Write `setprop persist.vold.dont_commit_checkpoint 0` to `/data/adb/service.d/pdx-commit.sh`, mode 755.
2. **Prove the guard.** Set the property to 1, restart Sony normally, and read the property after the start has completed. It must be 0. Do not go on otherwise.
3. **Arm.** Set the property to 1 and read it back.
4. **Select B.** `adb reboot bootloader`, then `fastboot set_active b`, then `fastboot reboot`. Leave USB connected.
5. **Watch.** Do not press keys.

| What happens | Meaning | Then |
|---|---|---|
| Blue light within about 10 seconds, `fastboot devices` lists the phone | Init stopped early again and asked for the boot loader, as before | Return to A |
| The LineageOS animation | Init, storage and display work | Capture `adb logcat -b all`, wait up to 10 minutes, return to A |
| A lock screen | The start completed | **Do not enter the PIN.** Capture, return to A |
| Android Recovery or a reset prompt | Storage or a core service failed | **Decline any reset.** Choose the boot loader or power off, return to A |
| A dark screen or a loop | Unknown | Force off with Volume Up and Power through three vibrations, then return to A |

6. **Return to A.** From Android: `adb reboot bootloader`. From off: hold Volume Up alone while connecting USB until the light is blue. Then `fastboot set_active a` and `fastboot reboot`.
7. **Confirm Sony.** After unlocking: the property reads 0 and `vold.checkpoint_committed` reads 1. Only then use the phone normally.
8. **Collect.** `/sys/fs/pstore` on Sony may still hold B's last kernel log.

## Why the PIN stays out of B

Unlocking verifies the PIN in the secure hardware and may let the new system re-enrol or migrate that record. Such a change would sit outside the data partition, where no checkpoint reverts it.

## Not established

- That Sony's boot loader, storage daemon and Magisk behave as Android's source and the earlier recordings say. The proof in step 2 covers the guard, not the rest.
- What B writes outside the data partition on a start: `/metadata`, the persist partition and the modem's own storage. Android's update design expects a fallback to the old slot after a failed new one, and the vendor side of B is Sony's own.
- Whether B reaches USB debugging. The setting and the PC's key are on the shared data (`persist.sys.usb.config` is `adb`), so it may.

## Result of the first trial, 22 December 2026

The owner ran the trial. B showed the LineageOS animation and stayed there. USB debugging came up, and `adb logcat -b crash` returned one error, 35 times between 16:33:15 and 16:36:02:

```
E AndroidRuntime: *** FATAL EXCEPTION IN SYSTEM PROCESS: main
E AndroidRuntime: java.lang.IllegalStateException: Signature|privileged permissions not in privileged permission allowlist: {com.qualcomm.qti.telephonyservice (/system_ext/app/QtiTelephonyService): android.permission.MODIFY_AUDIO_ROUTING}
E AndroidRuntime: 	at com.android.server.permission.access.permission.AppIdPermissionPolicy.onSystemReady(AppIdPermissionPolicy.kt:1823)
E AndroidRuntime: 	at com.android.server.pm.PackageManagerService.systemReady(PackageManagerService.java:4372)
E AndroidRuntime: 	at com.android.server.SystemServer.startOtherServices(SystemServer.java:3228)
```

What this establishes:

- **The policy repair works.** Second-stage init, the mount of the shared data, zygote and the display all ran. Package scanning finished on Sony's data, since the error is raised afterwards in `systemReady`.
- **The stop is a defect of the R5.59 build, not of the data.** It names one package and one permission and no other.

### Why that app is checked at all

| Step | Evidence |
|---|---|
| `QtiTelephonyService.apk` is Sony's file, installed as an ordinary app in `system_ext/app`. The release treats it as a presigned input under the module name `pdx256_r51_qti_callback`, so it keeps its original signature and does not carry the platform key of this build. | [roles546.py](../port/lineage/r559/roles546.py) lines 27–31 |
| The build notes say: "Do not add a privileged allowlist for it. The lab used a development platform identity. Release integration requires separate review of package trust, shared UID compatibility and SELinux process selection." | `experiments/radio/README.md` line 46 in the public `pdx256-lineage` repository |
| Android scans an app as privileged when it shares a user id with a privileged app and is not signed with the platform key. | `frameworks/base/services/core/java/com/android/server/pm/InstallPackageHelper.java` lines 5030–5057, android16-qpr2 |
| A privileged system app needs each signature-or-privileged permission in the list of its own partition. A missing entry is recorded, and with `ro.control_privapp_permissions=enforce` `onSystemReady` throws. | `frameworks/base/services/permission/java/com/android/server/permission/access/permission/AppIdPermissionPolicy.kt` lines 1484–1527, 1819–1823 and the partition choice in `getPrivilegedPermissionAllowlistState` |
| LineageOS sets that property to `enforce` in the product partition, which is loaded last and wins. An override from odm is therefore not possible. | `vendor/lineage/config/common.mk` lines 102–104, lineage-23.2. `system/core/init/property_service.cpp` lines 1170–1191 |

That the app shares a user id is inferred from this behaviour. Its manifest was not read. With the lab's development identity the app matched the platform key and was exempt, which is why the lab never met this.

### The repair

`python3 -I tools/b_policy_fix.py allowlist` adds one block to an existing permission file in `system_ext_b`, `/etc/permissions/pdx256-ims-privapp.xml` or else Sony's `privapp-permissions-qti-system-ext.xml`:

```xml
<privapp-permissions package="com.qualcomm.qti.telephonyservice">
    <permission name="android.permission.MODIFY_AUDIO_ROUTING"/>
</privapp-permissions>
```

It then seals the image as before and signs a `vbmeta_system_b` in which only the system_ext root digest differs. `vbmeta_b` refers to `vbmeta_system_b` by key and stays as it is. The steps, the dry run, the output folder and the phone script are those of the first repair. The image is 436 MiB this time.

The error lists every missing entry it found, and it lists one. What stops B after this, if anything, is not known.

## Result of the second start, 22 December 2026

The owner built and wrote the second repair and started B again. **LineageOS started completely** on the R5.54a kernel, with the data Sony's Android had created.

| Read on the running B | Value |
|---|---|
| `ro.boot.slot_suffix` | `_b` |
| `ro.build.fingerprint` | `Sony/lineage_pdx256_r42/pdx256_r42:16/BP4A.251205.006/eng.apollo:user/release-keys` |
| `uname -a` | `Linux localhost 6.6.127-android15-8-maybe-dirty-4k #1 SMP PREEMPT Thu Jan  1 00:00:00 UTC 1970 aarch64` |
| `sys.boot_completed` | `1` |
| `gsm.sim.state` | `LOADED,ABSENT` |
| `gsm.network.type` | `LTE,Unknown`, with an operator name on the first SIM |
| `persist.vold.dont_commit_checkpoint` | `0` |
| `vold.checkpoint_committed` | `1` |

**This start was not a trial.** The guard had set the property back to 0 at the last Sony start, as designed, and it was not set to 1 again before B was selected. The storage daemon therefore committed. What LineageOS wrote to the shared data stays, and B is expected to be marked successful.

What the owner saw and what the crash log holds:

- All apps from Sony are present, because the data is shared.
- Wi-Fi and mobile data show as connected and carry no traffic. Cause not yet known.
- The crash log holds nine entries in 90 seconds, all from Google apps that Sony shipped: `com.google.android.gms`, `com.android.vending` and `com.google.android.odad`. Each is a `SecurityException` for a permission only a preinstalled privileged app can hold (`READ_PRIVILEGED_PHONE_STATE`, `INTERACT_ACROSS_USERS`, `MANAGE_USERS`, `READ_SAFETY_CENTER_STATUS`). This build ships no Google apps, so the copies in the data run as ordinary apps. No entry comes from `system_server`.

Not established after this start:

- **Whether Sony on A can still open the data.** The LineageOS system image is sealed with the security patch level `2026-12-01` and Sony's reads `2026-09-01`. If the secure hardware saw the higher level on B, the storage keys were upgraded and, after the commit, the older form is gone. A system at the lower level is then refused the keys. Which level the secure hardware saw on B was not read.
- Whether Sony's Android accepts data that a newer Android 16 release has migrated.
- Why no traffic passes.
- The state of the slot flags.

A is also the only place with root, and the phone script of both repairs runs there. If A cannot start, later changes to B need another way in.

### What followed the same day

The owner selected A. Sony did not start. Back on B, Android's recovery screen appeared once, and "Try again" started LineageOS with the data intact. Nothing was reset. The owner has a backup.

Read from the next start of B (the owner's log covers 16:57:56 to 16:58:52):

| Finding | Record |
|---|---|
| The storage keys were upgraded and the upgrade was committed. This is why Sony, at the lower patch level, cannot open the data. | `16:58:13.710 I vold : Committing upgraded Keystore keys` and `16:58:13.711 I vold : Done committing upgraded Keystore keys` |
| This start came from the recovery screen. The reason for the failed start before it is not in the log. | `ro.boot.bootreason`, `sys.boot.reason` and `sys.boot.reason.last` all read `recovery` |
| The network works for the system. | Mobile data set up at 16:58:05 and validated at 16:58:10. `ntp_success` at 16:58:05. From the shell, `ping 1.1.1.1` and `ping google.com` each got 2 of 2 replies |
| Ordinary apps cannot use it. | From 16:58:43, right after unlock, all four app processes that tried got `getaddrinfo(): No address associated with hostname`, one of them also `socket(): Connection refused` |
| No setting carried over from Sony redirects traffic. | `private_dns_mode`, `private_dns_specifier`, `always_on_vpn_app` and `always_on_vpn_lockdown` read `null` |

**What blocks the apps (established later the same day).** `dumpsys netpolicy` on B reads `Restricted networking mode: true` and `UID=10376 policy=262144 (REJECT_ALL)` for an app that holds `android.permission.INTERNET` with `gids=[3003]`. LineageOS found Sony's `netpolicy.xml`, which carries no LineageOS version, and ran `migrateToPolicyRejectAll()`. That routine treats the file as one from an older LineageOS and denies every installed app that is not on the old allowlist, which Sony's data does not have (`services/core/java/com/android/server/net/NetworkPolicyManagerService.java` in LineageOS `android_frameworks_base`, lineage-23.2, lines 2840–2879 and 3119–3124). It is a consequence of the inherited data. A fresh data partition has no such file and the routine does not run.

Without a wipe, `settings put global restricted_networking_mode 0` from the shell lifts the block for all apps (lines 1117–1124 and 4963–4978 of the same file), and the switch "Allow network access" in an app's settings lifts it for one.

A no longer starts, so root and the phone script of both repairs are out of reach. Later changes to B need another way in.

### Bluetooth page: killed with the inherited Play services

On the inherited data the Bluetooth page of Settings stayed on its start screen. The Bluetooth service itself was healthy (`state: ON`, `Bluetooth crashed 0 times`). The system log names the cause, repeating every ten seconds:

```
W ActivityManager: Unable to launch app com.google.android.gms/10172 for provider com.google.android.gms.nearby.fastpair: launching app became null
I ActivityManager: Killing 10861:com.android.settings/1000 (adj 0): depends on provider com.google.android.gms/.nearby.discovery.fastpair.slice.FastPairSliceProvider in dying proc com.google.android.gms (adj -10000)
```

Sony's copy of Play services survives in the data as an ordinary app, cannot start, and takes Settings with it whenever that page asks for the Fast Pair section. `pm disable-user --user 0 com.google.android.gms` from the shell ended the loop and the page opened. This is a consequence of the inherited data, not of the build.

One paired device refused a connection with `CONNECTION_REJECTED_UNACCEPTABLE_BD_ADDR(0x0f)`. Whether the phone's Bluetooth address under LineageOS differs from the one under Sony, and whether it is stable across restarts, is not established.

### A way in without Sony: fastbootd

`adb reboot fastboot` from the running B brought up Sony's stock recovery on B in fastboot mode. `fastboot getvar all` there reports `is-userspace:yes`, `super-partition-name:super` and `partition-size:super:0x480000000`, the 19327352832 bytes of the R5.71 layout. Logical partitions of B can therefore be written from the PC with fastboot alone.

[b_fastboot_pkg.py](../tools/b_fastboot_pkg.py) collects the set B runs into one folder for that: the ten images of the R5.69 packet with the four that the two repairs replaced, a checksum list and `flash-b.sh`. Before saving, it checks that each image is the one a signed table describes and that `vbmeta_system` carries the key `vbmeta` names. The script has two modes, `check` and `flash`. It stops before the first write unless the phone is in fastbootd and every `_b` partition has the size of its image, writes the two signed tables last, and never wipes, selects a slot or restarts. `dtbo_b`, `vendor_boot_b` and `init_boot_b` are not in the packet and stay as the phone has them.

This is a way to put B back, for a phone that already holds the layout. It is not a first installation for another phone, and the folder holds Sony firmware, so it is not for publication. Seven tests in [test_b_fastboot_pkg.py](../tools/test_b_fastboot_pkg.py) run it on synthetic images against a stand-in `fastboot`. `flash-b.sh` has not been used on a phone.

The owner's dry run on the real files passed on 22 December 2026: 10 images, 3665551360 bytes.

| Image | Result |
|---|---|
| `odm_b`, `vendor_b`, `system_dlkm_b`, `vendor_dlkm_b` | each matches its hash tree descriptor in `vbmeta` |
| `product_b`, `system_b`, `system_ext_b` | each matches its hash tree descriptor in `vbmeta_system` |
| `vbmeta_system_b` | chained from `vbmeta` by key, and the key matches |
| `boot_b` | chained from `vbmeta` by key and carries its own signature, which the tool does not check |
| `vbmeta_b` | top table |

Write order: boot, odm, product, system, system_dlkm, system_ext, vendor, vendor_dlkm, vbmeta_system, vbmeta.

The owner then built the package and ran `flash-b.sh check` with the phone in fastbootd. It printed `files | all match SHA256SUMS`, `layout | every _b partition has the size of its image` and `slot | current-slot is 'b'`. The read-only half of the script therefore works against the real fastbootd. `flash` has not been run.

### What each fastboot mode accepts

Observed on 22 December 2026 with slot B active.

| Write | Bootloader fastboot | fastbootd in Sony's recovery |
|---|---|---|
| `init_boot_b`, a Magisk-patched copy of the factory image | Refused: `FAILED (remote: 'Flashing is not allowed for partition')`. The transfer to memory is acknowledged first, and the refusal comes at the write step | `OKAY` |
| `vbmeta_system_b`, the bytes already installed | `OKAY` | `OKAY` |

The refusal matches the R5.76 stop at `write_pair_init_boot_b` recorded in [the fastboot review](../port/fastboot.md), where the later readback showed the factory image unchanged. The bootloader's restriction is per partition. The R5.71 notes record that it accepted `recovery_a`.

fastbootd is therefore the mode for everything `flash-b.sh` writes, and for a patched `init_boot_b`. Neither mode can read a partition back.

### Google apps: into the images on the PC

The build ships no Google apps, and a recovery cannot add them: the images are sealed and exactly full. [b_gapps.py](../tools/b_gapps.py) does on the PC what the installer of a MindTheGapps package does on a phone. The steps of that installer were read from its public source:

| The installer on a phone | The tool on the PC |
|---|---|
| Stops unless the package's SDK version equals `ro.build.version.sdk` | The same comparison, against `/system/build.prop` in `system_b` |
| Copies `system/product/*` and `system/system_ext/*` | The same files into `product_b` and `system_ext_b`. A file of the same name is replaced |
| Deletes `priv-app/VelvetTitan` on every device but one tablet | Leaves it out |
| Deletes `system_ext/priv-app/Provision` when it installs SetupWizard | Removes it if the image has it |
| Folders `0755`, files `0644`, `.sh` files `0755`, owner root | The same |
| Labels every file `system_file` | The label that the image set's own rules give the path, as a build would. The rules must first explain the labels the image already carries |
| Writes `system/addon.d`, to survive an update through recovery | Left out. `system_b` is not changed |

Both filesystems grow by what the files need (`resize2fs`, then `debugfs`), `e2fsck -fn` must pass before and after, and the whole filesystem is read back: every entry that was there is unchanged, every new one has the planned content, owner, mode and label. The images are sealed with the original parameters and take the smallest size that holds them. `vbmeta_system_b` is signed once with the existing key, and only the two descriptors differ.

Before any of that, the tool makes the check that stopped the first start. It reads the privileged permissions from `framework-res.apk` in `system_b` and the requested ones from each APK's compiled manifest. A privileged app, or one outside `priv-app` that shares its user, must find each of them on a list in its own partition. What the package's lists leave out goes into `etc/permissions/pdx256-gapps-privapp.xml`, and the run names every such permission.

The result is `~/xperia-265/pdx256-gapps-b-<id>/` with all images of slot B and a `flash-b.sh`. Because two images are larger than their partitions, the script resizes: first every partition that grows, before any image is written, so a refusal leaves the content of B as it was. It reports the free space in super and what slot A holds. R5.71 recorded slot A's extents in the same table ([layout560.py](../port/installer/r571/layout560.py), `_geometry`), so a larger B partition is placed beside them. `b_fastboot_pkg.py` generates the same script now, which is what puts the set without Google apps back.

Checked here on stand-in images and a stand-in package only (`python3 -I tools/test_b_gapps.py`, 9 tests), on one image built with the filesystem options of Android's build, and the manifest reader on one real APK. Not run against the real images or a real package, and never started on the phone.

The owner reported on 23 December 2026 that the dry run passed on the real images and the real package, that the images were written through fastbootd, and that B started with them on the existing data ("seems to work"). The output of those runs was not recorded here. `init_boot_b` had been replaced by a Magisk-patched copy through fastbootd before, and B started with that as well.

### Wiping data: Sony's recovery, not the recovery builds

The TeamWin and OrangeFox builds on the PC cannot wipe or format the data partition. Their own record says so ([port/recovery/r535/README.md](../port/recovery/r535/README.md)): "There is no userdata or metadata mount entry", and "The regular ADB shell service is omitted". They passed a test that runs a signed package from memory, which shows the screen, the input and the package installer.

`recovery_b` still holds Sony's recovery. It provides fastbootd, the only tested way to write B's partitions from the PC, and it formats data the way Sony's vendor partition, which this build keeps, expects to find it. Writing a recovery build over `recovery_b` would remove both. Whether the bootloader accepts a write to `recovery_b`, to put Sony's recovery back without fastbootd, has not been tried.

### Which PC folders the build chain reads

Before the owner frees disk space: the published code names these folders under `~/xperia-265`, so they are inputs and not leftovers.

| Folder | Read by |
|---|---|
| `pdx256-r51-lsvauc5s/source` with `out-r51` | The base of every later LineageOS build: [runner546.py](../port/lineage/r559/runner546.py) line 8, [tools545.py](../port/lineage/r559/tools545.py) line 23, [delta537.py](../port/lineage/r559/delta537.py) line 18 |
| `pdx256-r536-tools` | Host tool layer over `out-r51`: `tools545.py` line 22, `delta537.py` line 19 |
| `pdx256-lineage-23.2/source` | Searched for kernel sources by [kernel552.py](../port/kernel/r554a/kernel552.py) line 117 and for tools by the R5.71 installer. Whether a rebuild needs it is not established |
| `twrp-14.1`, `pdx256-r533-full` | Only the R5.71 recovery installer and its predecessors, which need Sony on A with the old data and cannot run again |
