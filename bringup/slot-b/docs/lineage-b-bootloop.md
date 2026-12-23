# Why slot B loops, and what to change

**Finding.** The LineageOS build on slot B carries an SELinux policy from which 36 allow rules were cut down. The cut removed Android init's own permission to label two property types. Second-stage init creates and labels one file per property type before it does anything else. With the installed policy that step is denied, init logs `Failed to initialize property area` and restarts the phone about one second into every normal start. The kernel, the boot chain and the modem are not involved.

The build pipeline did this on purpose. It required the merged policy to pass a strict neverallow compile, which Android never runs on a mixed-version build, and it edited the policy until that compile passed.

**Confidence.** High. Each link is a recorded fact in this repository or a line in Android's source. The [check below](#confirm-it-on-the-pc) was then run by the owner against the files installed on B, and it failed in the predicted place: the installed policy denies init exactly these two property types and no others. No log from a failed B start exists, so the restart itself has still not been observed on the phone.

**What this page does not deliver.** A flashable build. The LineageOS target files, the Sony firmware, the signing identities and the merge worker used by R5.59 exist only on the build PC. This page specifies the change and adds a tested check for it. See [Limits](#limits).

## The chain

| # | Fact | Where |
|---|---|---|
| 1 | The merge kit compiled the combined policy with neverallow checking on. The unmodified inputs failed with 19 conflict groups. | `kits/pdx256-lineage-merge.zip/merge544.py` lines 36–41 and `validate544.py` lines 4–6 in the [source archive](../port/archive/) |
| 2 | To pass, it rewrote 36 allow rules in the CIL files, including LineageOS's own `plat_sepolicy.cil`. 18 rules went entirely. 615 permission tuples were removed, touching 503 source types and 15 target types. | Kit `README.md` step 3, `plan544.py` `configure()`, `policy544.py`. Counts in `review(20261221-070343).json` under `/policy` in the [report archive](../port/archive/) |
| 3 | It compiled the edited CIL, wrote the result over `/odm/etc/selinux/precompiled_sepolicy` and updated the three build-id files so that init accepts it. | Kit `README.md` step 4, `plan544.py` `cache()` |
| 4 | One edited rule is `allow init property_type:file { append create getattr map open read relabelto rename setattr unlink write }`. The edit removed it for `virtual_face_prop` and `virtual_fingerprint_prop`. The same record lists `init → virtual_face_prop file [... relabelto ...]` as a loss. | `policy543.py` lines 53–55 and 98 (sites `p40460`, `p52749`). `/policy/grant_edits` and `/policy/losses` in the same review |
| 5 | The trimmed policy passed the compile with the rule `neverallow domain system_and_vendor_property_type:{file property_service} *` still in it. So no domain at all, init included, holds any file permission on those two types. | Review `/validation/strict_policy`: `neverallow_check true`, `status passed` |
| 6 | R5.59 required exactly this result and packaged it. Its report records policy `8e62dfef…df09`, the same digest as the trimmed compile, in OTA `8bbf5f77…acd6`. | [stage545.py](../port/lineage/r559/stage545.py) lines 69–75 and 113–115, [run559.py](../port/lineage/r559/run559.py) lines 98–100, `review(20261222-001413).json` |
| 7 | R5.71 installed that OTA. The R5.72 audit found every B range equal to the intended bytes and the policy source to be the precompiled file with all three build ids equal. | `port/installer/r571/install561.py`, [R5.72 report](../port/evidence/20261222-165715-r5.72.json) `/pc/policy` |
| 8 | LineageOS's `plat_property_contexts` assigns 48 properties to the two types, so init creates an area for each. | `system/sepolicy/private/property_contexts` lines 1742–1791 |
| 9 | For each area init calls `fsetxattr` to set the label. A failure sets a flag, `__system_property_area_init()` returns nonzero and `PropertyInit()` executes `LOG(FATAL) << "Failed to initialize property area"`. | `bionic/libc/system_properties/prop_area.cpp` lines 72–88, `bionic/libc/bionic/system_property_api.cpp` lines 57–60, `system/core/init/property_service.cpp` lines 1378–1382 |
| 10 | `PropertyInit()` is among the first calls of second-stage init. Init's handler for a fatal log message is `InitFatalReboot()`, which restarts the phone. | `system/core/init/init.cpp` line 1108, `util.cpp` lines 626–634, `reboot_utils.cpp` lines 140–171 |

Android sources are from the `android16-qpr2-release` branch, the base of LineageOS 23.2. Setting a label needs `relabelto` on the new type. The kernel denies it, `fsetxattr` returns an error and rows 9 and 10 follow.

### Why the two types conflict at all

Android 15 declared `virtual_face_hal_prop` and `virtual_fingerprint_hal_prop` as vendor properties. Android 16 added the system properties `virtual_face_prop` and `virtual_fingerprint_prop`, and its 202404 mapping file puts the new types into the versioned attributes an Android 15 vendor policy refers to (`system/sepolicy/private/compat/202404/202404.cil` lines 2729–2730, `public/property.te` lines 278–283). Combined with Sony's 202404 vendor policy, the two new types are system properties and vendor properties at once. The framework has a rule against exactly that (`private/technical_debt.cil` lines 62–66, `private/property.te` lines 797–799).

This is true of any Android 16 system on an Android 15 vendor. It does no harm, because nothing checks that rule on such a build:

- init compiles on the phone with `secilc -m -M true -G -N`. `-N` turns neverallow checking off (`system/core/init/selinux.cpp` lines 345–349).
- Google's own tool for merging a new system with an old vendor uses the same flags and says so: "Use the same flags and arguments as selinux.cpp OpenSplitPolicy()" (`build/make/tools/releasetools/merge/merge_compatibility_checks.py` lines 198–200).

Neverallow rules are a build-time test of one policy source tree. They are not part of the policy the kernel enforces. The comment in `property.te` reads "Property types having both attributes won't be accessible from anywhere". The merge kit made that literally true, init included.

### It fits what the phone showed

| Observation | Explanation |
|---|---|
| Logo for about four seconds, then dark, then the same again. No boot animation. | In the saved Sony logs second-stage init starts 0.93 s after the kernel ([R5.72 report](../port/evidence/20261222-165715-r5.72.json), `/phone/records/files[2..5]/signals/second_stage`). The property area is set up immediately after. The rest of the four seconds is the boot loader. |
| One retry used per cycle: 7 to 4 in R5.71, 7 to 5 in R5.75. | Each cycle is a normal start that dies before anything can mark the slot good. |
| Recovery on B reaches its menu (R5.73). | Recovery starts the same kernel from `boot_b` but runs its own ramdisk with its own policy. It never loads the file on `odm_b`. |
| The DSU guest reached Android with the same Sony vendor and odm. | The guest left Sony's odm untouched. Sony's precompiled file carries the build ids of Sony's system, so init rejected it and compiled the unedited CIL files on the phone with `-N`. This is inferred from init's rules. No guest log shows it. |
| No panic record, no log. | Init restarts through the ordinary reboot call, so there is no kernel panic to record. Every saved log read later on Sony was from a Sony session ([R5.72 report](../port/evidence/20261222-165715-r5.72.json), `/phone/records`). |

The dark ten seconds are only partly explained. Much of it is probably this phone's ordinary time from a reset to its logo: in R5.74a the boot loader answered on USB again 7.0 s after the restart request, and B's retry count had not moved, so no start of B lay in between ([R5.74a report](../port/evidence/20261222-180423-r5.74a.json), `/usb` and `/remaining_b`). The rest is open. Init's default target for a fatal restart is the boot loader, yet the phone started B again. Either the restart reason is not yet wired up that early, or Sony's boot configuration overrides the target, or fastboot mode gave up without a USB host, or a watchdog ended a stalled restart. The records cannot tell these apart and the diagnosis does not depend on it.

### Why the earlier checks passed

- The strict compile proves that forbidden grants are absent. It cannot show that a needed grant is missing.
- [sepol574.py](../port/host-notes/sepol574.py) loaded the installed policy into the PC's libsepol and confirmed that every label in the context files is a valid context. A label can be valid while init is forbidden to apply it.
- The R5.72 audit compared the installed bytes with the intended bytes. They matched. The intended bytes were the problem.
- The kit's own README asked for a review of "property handling" after the cut (step 3). No record shows a review that covered init's access to the property files.

## Confirm it on the PC

[policy_gate.py](../tools/policy_gate.py) asks the question the earlier checks did not: in the policy init will load, may init label, size and map an area for every property label? It reads a target-files ZIP, the R5.74 startup sample or a directory of partition trees. It repeats init's choice between the precompiled file and a compile, and takes the access decisions from libsepol. It never opens a phone and writes nothing into its input.

The R5.74 startup sample holds the policy file and the property context files exactly as installed on B:

```sh
python3 -I tools/policy_gate.py ~/xperia-265/r574-startup.zip
```

Expected: exit status 1, and `virtual_face_prop` and `virtual_fingerprint_prop` listed as missing `relabelto write read map`. **If it prints PASS, this page is wrong about the installed build and should be set aside.**

Result on the build PC, 22 December 2026:

```
Property labels   | 529 from 5 context files
Init would        | probably load /odm/etc/selinux/precompiled_sepolicy (partial input without build ids. Assuming init loads the precompiled file.)
FAIL | precompiled policy 8e62dfeff8314523 | init cannot set up 2 of 529 property areas
     virtual_face_prop                  missing relabelto write read map | first used by persist.vendor.face.virtual.type at /system/etc/selinux/plat_property_contexts:1776
     virtual_fingerprint_prop           missing relabelto write read map | first used by persist.vendor.fingerprint.virtual.type at /system/etc/selinux/plat_property_contexts:1800
Second-stage init stops in PropertyInit() with "Failed to initialize property area".
```

The digest is that of the policy R5.59 packaged (row 6). The sample carries no build ids, so the tool assumed the precompiled file is loaded. The R5.72 audit had already found the three ids equal (row 7).

Against a merged target-files archive, with a compile that repeats what init would do on the phone:

```sh
python3 -I tools/policy_gate.py \
  ~/xperia-265/pdx256-lineage-r559merge-XXXXXXXX/pdx256-lineage-23.2-265-merged-target_files.UNSIGNED.zip \
  --compile --secilc ~/xperia-265/pdx256-r536-tools/upper/host/linux-x86/bin/secilc
```

The fix can be tried the same way before anything is rebuilt. Give the tool the framework archive and the device archive the merge started from. It reads them as one tree, which is the state [option 1](#the-fix) ships:

```sh
python3 -I tools/policy_gate.py \
  system,system_ext,product="$HOME/xperia-265/pdx256-lineage-r558-u9_45or2/android/upper/target/product/pdx256_r42/obj/PACKAGING/target_files_intermediates/lineage_pdx256_r42-target_files.zip" \
  vendor,odm="$(ls -t "$HOME"/xperia-265/pdx256-lineage-device-*/pdx256-265-device-target_files.REVIEW.zip | head -1)"
```

Expected: "compile the CIL files on the phone", `/system/bin/secilc` found in the framework archive, a compile with init's flags that succeeds, PASS and exit status 0. **If that compile fails, option 1 does not work as described and this page needs correcting before any rebuild.** The framework path is the one R5.59 merged ([stage545.py](../port/lineage/r559/stage545.py) lines 17–18). The device archive name is the merge kit's (`device.py` lines 9–10). The tool looks for the Android host `secilc` in the two directories the kits used ([tools545.py](../port/lineage/r559/tools545.py) lines 22–24) and gives it both library directories. `--secilc` names another one. `--save-policy FILE` keeps the compiled policy.

[pc_survey.py](../tools/pc_survey.py) lists what the PC holds for a rebuild: tools, kit members, build folders, the policy digests of each archive and whether its policy sources are trimmed. It is read-only and skips any folder whose name suggests keys.

It needs `libsepol.so.2` version 3.4 or newer, which `sepol574.py` already used on that PC. `--compile` needs the Android host `secilc`. The tool first compiles a one-type policy with it, so a compiler that cannot start is reported as such and never as a policy failure.

The tests build a miniature of the same conflict and run without firmware:

```sh
python3 -I tools/test_policy_gate.py
```

They show the three states side by side. The unedited policy fails a strict compile with the same message shape the kit recorded. The same policy compiles with init's flags and passes the check. The trimmed policy passes the strict compile and fails the check on exactly the two types. 18 tests pass here with secilc 3.5 and libsepol 3.5. On the real files the tool has run once, on the startup sample above. Its compile path has not yet run on real inputs.

## The fix

**Do not edit the policy.** Ship every SELinux file exactly as its build produced it: LineageOS's files in system, system_ext and product, Sony's in vendor and odm. Then choose one of two ways to give init a policy.

1. **Let init compile on the phone.** Leave Sony's `precompiled_sepolicy` and its three build-id files in odm as they are. They name Sony's system, so init logs that the ids differ and compiles the CIL files with `-N`, using `/system/bin/secilc` from the LineageOS image. By init's rules this is the path the DSU guest took on this phone. It costs a few seconds per start. The merge then changes one file in total, `PRODUCT/etc/build.prop`. With no merge edit left in vendor and odm, both can ship as Sony's factory images with Sony's own hash trees, provided the release step changes nothing in them either. It is allowed to rewrite `mac_permissions.xml` there ([ext546.py](../port/lineage/r559/ext546.py) lines 53–59).
2. **Precompile with init's flags.** Compile the unedited CIL files on the PC with `secilc -m -M true -G -N -c 30` in init's order (`system/core/init/selinux.cpp` lines 330–349, with the version set in `init/Android.bp` line 443), write the result to `/odm/etc/selinux/precompiled_sepolicy` and copy the three framework build-id files beside it. This is what a normal Android build does. `policy_gate.py --compile` prints the order and the flags and must report that the precompiled file matches the compile.

Option 1 is the recommendation. It removes a build step and its failure modes, and it is the path a LineageOS system has already taken on this handset's vendor and odm.

Either way the strict compile has to go as a gate. It can stay as a report. A conflict count other than the known 19 groups means an input changed and deserves a look. It must never again drive an edit.

A third, smaller change exists: keep everything as it is and only build the odm cache from the unedited CIL files with `-N`. The trimmed CIL files would stay on the partitions beside a cache that does not match them. It would start, and it would loop again the first time init falls back to compiling. Init falls back when a build id in system, system_ext or product no longer equals its copy in odm, which happens only when one of those partitions is replaced. Use it for a first start. Any later rebuild of the system images should take option 1.

### The small repair as a tool

[b_policy_fix.py](../tools/b_policy_fix.py) builds that third change on the PC. It never talks to the phone.

```sh
python3 -I tools/b_policy_fix.py build --dry-run
python3 -I tools/b_policy_fix.py build
```

| Step | What it does | What stops it |
|---|---|---|
| 1 | Reads the installed `odm_b` and `vbmeta_b` from the R5.69 packet on the PC | Either digest differs from the R5.71 kit's pin |
| 2 | Compiles the unedited sources with init's flags and checks the result against the property contexts installed on B | The compile fails, the new policy still denies init, or the merged files contain a statement that is not part of the trimming. The kit trims in three shapes (`kits/pdx256-lineage-merge.zip/policy544.py`, `apply_rule`): a generated `pdx256_r544_filter_` attribute, the same grant with fewer permissions, or a comment |
| 3 | Seals the untouched filesystem again with the parameters read from the installed image | Tree or parity differ from the installed ones |
| 4 | Replaces `/etc/selinux/precompiled_sepolicy` in a copy with [ext546.py](../port/lineage/r559/ext546.py), the editor that produced the installed image, reads every entry back and seals the copy | Too few free blocks, a failed `e2fsck`, or any other entry, attribute or timestamp changed |
| 5 | Signs a `vbmeta_b` in which only the root digest of odm differs, through R5.76's unlock sequence ([make576.py](../port/boot/r576/make576.py)) | Another key, or any other difference in the table |

`--dry-run` ends after step 4, asks for no passphrase and saves nothing. The full run writes a private folder `~/xperia-265/pdx256-policyfix-*` with both fixed images, both originals, the new policy, `review.json` and `phone-fix.sh`.

The change on the phone is 2,371,584 bytes inside super, at the place the R5.71 layout gives `odm_b`, and the 65,536 bytes of `vbmeta_b`. `phone-fix.sh` runs as root while Sony runs on A and has three modes. `check` only reads. `write` and `undo` first require the R5.71 partition table and known content in both places, write one image, drop the cache, read it back and compare, then do the same for the second. It never selects a slot and never restarts the phone.

20 tests in [test_b_policy_fix.py](../tools/test_b_policy_fix.py) run the whole build on a small ext4 image with a throwaway key, and the phone script against two ordinary files. The parity tool and the key vault are stand-ins there. The owner's dry run on the real files, 22 December 2026:

```
1/5  Reading the two installed images from the R5.69 packet
     odm_b 2371584 bytes | filesystem 2248704 | tree 24576 | parity 24576 with 2 roots
2/5  Compiling the unedited policy sources the way init does
     1470155 bytes | bc4ea908c6390d9b | init may set up all 529 property areas (the installed one fails on virtual_face_prop and virtual_fingerprint_prop)
3/5  Checking that the sealing recipe reproduces the installed odm_b
     tree and parity identical | whole image identical: yes
4/5  Replacing /etc/selinux/precompiled_sepolicy in a copy of the filesystem
     103 entries read back | free blocks 16 -> 3 | all other entries unchanged
5/5  Dry run. Not signing, nothing saved.
DRY RUN PASSED | fixed odm_b would be f174285b28f031ba94383745f21b37af1b33be989123b42a2ea3d65d97ca2609
```

The unedited sources compile with init's flags, which also settles the trial under [Confirm it on the PC](#confirm-it-on-the-pc). The new policy is 54,548 bytes larger than the installed one and leaves 3 free blocks in the odm filesystem. Signing and the phone script have not yet run on the real files.

### Everything the cut removed

Restoring the files undoes all of it. The list matters if the smaller change is used, and as a record of what a trimmed build would also have broken later.

| Source | Target | Lost |
|---|---|---|
| `init` | `virtual_face_prop`, `virtual_fingerprint_prop` | all 11 file permissions and `property_service set`. **Fatal at start.** |
| `init_dev_config` | `apexd_select_prop`, `media_variant_prop` | `property_service set` |
| `vendor_init` | `vendor_persist_camera_prop` | `property_service set` |
| `hal_fingerprint_default`, `virtual_fingerprint`, `virtual_face`, `dumpstate` | the two virtual property types | read access, and `set` for the services |
| `vendor_qms`, `vendor_nicmd` | `connectivity_native_service` and back | binder `call`, `transfer` |
| `hal_secd_default` | `hal_system_suspend_service` and back | binder `call`, `transfer` |
| `charge_service` | `hal_secd_service` and back | binder `call`, `transfer` |
| `system_app` | `hal_mmwave_service`, `hal_egis_service` | binder `call`, `transfer` |
| 297 domains | `vendor_vm_data_file` | `execute` on files |
| 200 domains | `vendor_vm_data_file` | `open` on links |
| `ueventd`, `heapprofd`, `traced_perf` | `vendor_vm_data_file` | directory and file access |
| `crosvm`, `early_virtmgr`, `virtualizationmanager` | `vendor_vm_data_file` | `write` |

The kit's README named the areas to review after the cut: vendor VM data, property handling, biometrics, charging, camera, telephony and related Binder services. Any of the rows after the first could have been the next failure once the first was solved.

### Where the pipeline has to change

The merge worker that R5.59 ran is the nested `merge559.zip` inside `pdx256-lineage-r559.zip`. It is not in this repository or in the archive. Its ancestor is `kits/pdx256-lineage-merge.zip` in the [source archive](../port/archive/), and the names below are from that ancestor.

| Place | Now | Change for option 1 |
|---|---|---|
| Worker `plan544.configure()` | Calls `policy544.apply()`, requires 36 edits and 615 removed tuples, rewrites two framework build ids | Skip the policy edit. Keep the A/B property edit in `PRODUCT/etc/build.prop` |
| Worker `plan544.cache()` | Overwrites the odm cache and its three ids | Remove |
| Worker `plan544.by_partition()` | Requires 11 edits across five partitions | One edit, product only |
| Worker `validate544` and `merge544._passed()` | Two strict compiles, both required to pass | One compile with `-N` in init's order, required. The strict result recorded only |
| [stage545.py](../port/lineage/r559/stage545.py) `check_report()` lines 46–83 | `changed_paths == 11`, both neverallow checks, `strict policy == cache`, `assertions_preserved == 6370`, five rebuilt images | Match the new report |
| [stage545.py](../port/lineage/r559/stage545.py) `bind()` lines 113–117 | `runtime_policy_sha256`, `grant_loss_list_sha256`, 11 changes | Match the new stamp |
| [manifest545.py](../port/lineage/r559/manifest545.py) line 27, [chain545.py](../port/lineage/r559/chain545.py) line 21, [verity545.py](../port/lineage/r559/verity545.py) line 15, [payload545.py](../port/lineage/r559/payload545.py) line 66, [input547.py](../port/lineage/r559/input547.py) line 155 | vendor and odm are in the rebuilt set of five | Treat vendor and odm like `vendor_dlkm`: factory image, factory hash-tree descriptor in vbmeta |
| [run559.py](../port/lineage/r559/run559.py) lines 98–100 | Records `neverallow_checks=True` and the cache digest | Record the init-flags compile |
| `port/installer/r571` (`install561.py`, `run560.py`, `stage562.py`, `card565.py`, `native/profile569.h`) | Bound to OTA `8bbf5f77…acd6` and its per-partition digests | Rebind to the new package |

Sixteen of the 22 host test suites in `port/lineage/r559` run in a plain checkout (144 tests pass). The other six need the key-handling modules that were held back from this repository. With the full kit on the PC all of them run, and they are the safety net for these edits.

### Acceptance for the rebuilt package

1. `policy_gate.py` on the new merged target files exits 0. For option 1 it reports "compile the CIL files on the phone" and finds `SYSTEM/bin/secilc` in the archive.
2. Each SELinux file in the five partitions has the digest of the same file in its source archive. Nothing under `etc/selinux` differs.
3. The existing readback, hash-tree, vbmeta, payload and whole-file checks pass unchanged in kind.

## Before the next start of B

The handoff's rule stands: **B stays inactive** until its contents are known. Nothing on this page authorizes a write or a wipe. The policy fix changes what a start of B can do, and that has to be decided first.

### A working B start reaches the shared data for the first time

Every B start so far died before storage was touched. A fixed build will go on to mount the data both slots share.

- **Encryption keys.** Sony on A reports security patch `2026-09-01` (`pdx256-dsu-report.json` in the [report archive](../port/archive/), `/phone`). The LineageOS system on B is `2026-12-01` ([stage545.py](../port/lineage/r559/stage545.py) lines 189–190). The boot image on B stays at `2026-09-01` ([boot559.py](../port/lineage/r559/boot559.py) line 39) and the vendor image is Sony's, so only the system level differs. Android binds storage keys to the patch levels the boot loader reports, one each for boot, system and vendor. A key is usable only at the levels it is bound to. A newer system has to upgrade it first, and an older system cannot use an upgraded key ([version binding](https://source.android.com/docs/security/features/keystore/version-binding)).
- **The upgrade is held back until the start is confirmed.** While the running slot is not marked good, the storage daemon writes the upgraded key beside the old one and keeps both (`system/vold/KeyStorage.cpp` lines 355–366, `Checkpoint.cpp` lines 307–334). If that start fails, the next start deletes the leftover and carries on with the old key (`KeyStorage.cpp` lines 299–318). So a B start that dies on the way should leave Sony's keys as they were.
- **Confirmation is automatic and early.** When Android finishes starting, `ActivityManagerService.finishBooting()` commits the checkpoint (`frameworks/base/services/core/java/com/android/server/am/ActivityManagerService.java` lines 5303–5309). The storage daemon then marks the slot good, replaces each old key with its upgrade and deletes the old one (`Checkpoint.cpp` lines 182–243, `KeyStorage.cpp` lines 211–231). This is at the first lock screen or setup screen, before anyone unlocks. **So the first B start that reaches that screen is likely to end Sony's access to the data on the phone.** Selecting A again does not undo it.
- **What is not established.** This depends on where Sony's boot loader takes the system patch level from. Android's documented design is the signed metadata that verifies the system partition. Here that is `vbmeta_system`, which differs between A and B. It was not verified for this phone. The DSU guest is no test of it: a guest starts through the host's own signed partitions and uses its own data image.
- **Data created by Sony's Android.** No record shows LineageOS starting on it. The guest used its own data image.

These are reasons to settle, before the start, whether B is a trial beside Sony or a move away from it. Three courses exist and none is tested here:

1. **No upgrade.** Give B's `vbmeta_system` the same `com.android.build.system.security_patch` value as Sony's. The boot loader then reports no change and no key is upgraded. The system image would state a newer level than the boot loader reports.
2. **No confirmation.** Android has a developer property for this state. With `persist.vold.dont_commit_checkpoint=1` the storage daemon never commits, never marks the slot good and never deletes an old key (`Checkpoint.cpp` lines 185–189). The property could be set in `PRODUCT/etc/build.prop`, which the merge edits anyway. Every start then uses one of B's seven retries. Selecting B again from fastboot restores the count: 4 before and 7 after in R5.73 ([report](../port/evidence/20261222-172248-r5.73.json), `/select_b`). Being a `persist.` property it can also be set from Sony, with no new image. That route, a trap in it and the guard are in [the first-start runbook](b-first-start.md).
3. **Accept the move.** Keep a complete copy of everything on the phone elsewhere first, and treat Sony on A as a system that may ask for a reset.

Whether to clear the data for LineageOS is the owner's decision and this evidence does not settle it.

### The remaining unknowns, in the order they would appear

1. **`init_boot_b` and `vbmeta_b`.** R5.76 stopped inside the first of two writes with an unrecognized result ([fastboot.md](../port/fastboot.md)). The owner read both back from Sony on A on 22 December 2026: `init_boot_b` is `a00efed9…` and `vbmeta_b` is `f59cb6cf…`, the R5.71 baselines. The R5.76 write did not land, and B holds the R5.71 pair. Any new write has to end with the same kind of readback.
2. **The kernel.** The R5.54a image has started recovery on B (R5.73). In a normal start it has, on this diagnosis, run for about a second. Nothing after that point has been exercised: storage, display, the modem and the rest of the vendor modules.
3. **Modem recovery.** The DSU guest ran with modem recovery disabled and panicked 182 ms after its first modem fault ([review findings](review-findings.md), finding 8). Read `recovery` under `/sys/class/remoteproc/` on the first B start that reaches a shell, before the radio is trusted.
4. **The 5-second start wait and the vendor panic.** Unchanged by any of this ([review findings](review-findings.md), finding 3).

### What the first start showed

The owner started the repaired B on 22 December 2026 as a trial. It reached the LineageOS animation. `system_server` then stopped again and again on one missing permission-list entry for Sony's `QtiTelephonyService`, a defect of the R5.59 release signing. The record, the cause and a second small repair are in [the first-start runbook](b-first-start.md#result-of-the-first-trial-22-december-2026).

### If B loops again after the fix

The log lines for this failure, should a kernel log of a B start ever be captured, are:

```
avc:  denied  { relabelto } for  pid=1 comm="init" ... scontext=u:r:init:s0 tcontext=u:object_r:virtual_face_prop:s0 tclass=file
libc: fsetxattr failed to set context (u:object_r:virtual_face_prop:s0) for "/dev/__properties__/u:object_r:virtual_face_prop:s0"
init: Failed to initialize property area
init: InitFatalReboot: signal 6
```

Their absence after the fix, with a loop still present, means a different cause. [signals574.py](../port/boot/r575/signals574.py) line 41 already labels the last line as `init_fatal`.

## What comes after: controls for the modem fault

None of these is built. They are listed so the order is visible. The first four need only a new `boot_b` image, which the vbmeta chain already delegates to the local key. The rest need a framework build, which is why the policy edit step has to be removed first: any change to LineageOS's policy would break its fixed counts.

| Control | Where | Purpose |
|---|---|---|
| Start retry with secure shutdown, background retries and a bounded reboot | Kernel. Port of [mss-start-retry.patch](../proposals/mss-start-retry.patch) onto the R2 tree in `port/kernel/r554a` | Survive a timed-out modem start without a panic and without a silent dead modem |
| Longer ready wait | Kernel parameter | Measure whether 5 s is simply too short |
| Vendor panic switch | Kernel default, overridable at run time | Decide per start whether a failed recovery may panic |
| Recovery enabled by default for the modem | Kernel default or an init script | Close the guest's 182 ms path |
| Low-data hint: stock, delay, suppress | Already in LineageOS Settings from R5.58 | Kept as a control. No preventive effect has been shown |
| Modem-down watcher | LineageOS system service | Tell the user when Android is up and the modem is not, and offer a restart |
| Wi-Fi self-recovery | Vendor driver setting | The separate BUG after a modem return |
| A Settings page for all of the above | LineageOS | One place to see state and change it |

The radio fault itself is not reachable from software. These change what follows it.

## Limits

- No LineageOS tree, Sony firmware, signing identity or phone was available here. Apart from the owner's run on the startup sample, nothing was run on the real policy files. The diagnosis rests on that run, on the repository's own records of what the kit did and on Android's source.
- The merge worker R5.59 ran was not available. The change list names functions of its ancestor.
- The Android source was read at `android16-qpr2-release`. LineageOS 23.2 may carry changes on top. The property contexts and init code involved are not places LineageOS is known to alter, and this was not checked.
- The claim about Sony's boot loader and patch levels is from Android's documented design for generic kernel images. It was not verified on this phone.
- The ten dark seconds of each cycle are unexplained.
