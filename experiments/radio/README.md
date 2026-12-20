# Xperia 1 VII framework and radio bring-up

The guest targets LineageOS 23.2 on XQ-FS72 with the Sony Customized TW 71.1.A.2.265 vendor stack. The private test images ran through Dynamic System Updates (DSU). This source snapshot contains the framework product, three original resource overlays, a private-input recipe and host checks. It cannot produce a standalone ROM or recovery ZIP.

## What ran on hardware

| Private milestone | Change and evidence |
|---|---|
| R4.5a and R4.7 | Three framework images booted as a DSU guest. The phone returned to Sony. |
| R4.28 and R4.30 | Added the matching IMS app, native libraries, user rules, MMTEL default and NR-capable network default. IMS service selection alone was insufficient for working voice. |
| R4.38 | Enabled the framework VoLTE capability and supplied one narrow carrier profile. Two-way call audio still needed work. |
| R4.45 and R4.52a | Added the Qualcomm telephony callback app, then the Qualcomm audio adapter and its enable property. Call audio worked in the subsequent guest trial. |
| Cellular data | LTE worked. After a separate modem policy change, Android reported a secondary NR serving channel alongside LTE in five of six guest snapshots. The samples establish neither the NR band nor traffic carried over NR. |

These are observations from one device. The original experiment assembled private image copies in stages. The optional Make integration below has **not** been built or tested as a whole. This radio configuration includes no firmware edits, modem recovery worker, vendor payloads, device logs, signing credentials, images or flashing tools. The guest results do not establish whether a separate modem recovery worker was running.

## Source layout

[The guest product](../../device/sony/pdx256_r42) targets `lineage_pdx256_r42` with release `bp4a` and variant `user`. It builds only `system`, `system_ext` and `product`. Retain the matching LineageOS 23.2 and Qualcomm sources, the checkout's Bionic ARM64 UAPI headers and the original kernel-skip configuration. Keep the recovery target independent. The framework matrix and API 202404 compatibility declarations do not establish that the mixed framework and vendor policy passes every strict check. Resolving the outstanding policy conflicts remains a release requirement.

[The private-input recipe](../../vendor/pdx256_private_r45/Android.bp) describes three Java libraries and their declarations. In a separate private checkout, the JAR inputs use the paths in the recipe. The corresponding XMLs come from the same firmware.

| Stock declaration | Private module XML |
|---|---|
| `system_ext/etc/permissions/qti_telephony_hidl_wrapper.xml` | `r45a/pdx256-qti_telephony_hidl_wrapper.xml` |
| `system_ext/etc/permissions/qti_telephony_utils.xml` | `r45a/pdx256-qti_telephony_utils.xml` |
| `product/etc/permissions/ims_ext_common.xml` | `r45a/pdx256-ims_ext_common.xml` |

Keep library IDs and partition paths unchanged. In each local declaration, prefix only the JAR basename in the file attribute with `pdx256-` to match its installed stem. Keep proprietary files outside this public repository.

## Optional integration in a private source tree

1. Put the product and private-input recipe at the paths above in the matching Android checkout. Supply the local prerequisites for the six base modules. The public checkout alone lacks their inputs.
2. Keep only one copy of the overlay modules in the Android build tree to avoid duplicate Soong definitions. Copy this directory to `device/sony/pdx256_r42/radio` in that checkout. Define the private IMS and QTI modules separately and include their package names in a local `vendor/pdx256_private_r45/radio-private.mk`. Keep this file and the payloads outside the public repository.
3. Inspect existing product properties for conflicting assignments. In the private product only, include `$(call inherit-product, device/sony/pdx256_r42/radio/radio.mk)`. [The fragment](radio.mk) selects the two general overlays, the audio service and library, and the two system_ext defaults. The carrier overlay is separately opt-in.
4. Build the framework targets for `lineage_pdx256_r42-bp4a-user` in a full matching checkout. Verify the generated properties, signing, permissions, user rules, labels, dependencies, VINTF compatibility and overlay mappings before any device test.

### Private module contract

All paths in this table are relative to `system_ext`. The [layout checker](check_radio.py) specifies the exact six IMS privilege names, user types and expected init service stanza.

| Component | Required layout and behavior |
|---|---|
| IMS | Matching, original-signed `priv-app/ims/ims.apk` with `lib64/libimscamera_jni.so` and `lib64/libimsmedia_jni.so`. Check JNI dependencies against the retained stack. |
| IMS permissions | Scope `etc/permissions/pdx256-ims-privapp.xml` to `org.codeaurora.ims` and `etc/sysconfig/pdx256-ims-users.xml` to its FULL and SYSTEM users. Verify every grant against the matching original permissions. |
| Telephony callback | Place `app/QtiTelephonyService/QtiTelephonyService.apk` as an ordinary system app. Restrict `etc/sysconfig/pdx256-qti-audio-users.xml` to SYSTEM for `com.qualcomm.qti.telephonyservice`. Do not add a privileged allowlist for it. The lab used a development platform identity. Release integration requires separate review of package trust, shared UID compatibility and SELinux process selection. |
| Audio adapter | Build `qtiaudiohalvendorextn` and `libaudiohalvendorextn` from the matching Lineage Qualcomm commonsys audio sources. Include the matching arm64 platform build of `qti-audio-types-aidl-V1-ndk.so` if needed and absent. Check Binder registration, file labels and domain transition. The framework can wait on a missing adapter when enabled. |

The [MMTEL overlay](overlay) sets `config_ims_mmtel_package` in Phone Services to `org.codeaurora.ims`. The [framework overlay](volte) enables `config_device_volte_available`. Neither grants carrier provisioning. The original [R4.30 property helper](prop430.py) models adding `ro.telephony.default_network=26` in memory. The Make fragment already specifies that default. Avoid applying it twice. Existing subscription preferences, network coverage and modem policy can still constrain 5G.

### Carrier overlay precondition

[The carrier overlay](volte/carrier) replaces the entire `xml/vendor` resource in CarrierConfig. It sets only `carrier_volte_available_bool` for carrier ID 10012 with MCC 310 and MNC 280. Existing vendor rules would be lost. Start with the source check below. Independently inspect the actual compiled CarrierConfig and active overlays. Require a single empty default vendor list, no conflicting profiles, no competing overlay and no overriding overlay configuration. Only after this review, set `PDX256_EMPTY_VENDOR_CARRIER_CONFIG_VERIFIED := true` before inheriting the fragment in the private product. Leave it unset for all other configurations.

## Local checks

Run from this repository with Python 3.11 or newer. The first command needs only public source files. For the other checks, supply paths to trusted local CarrierConfig source and an unpacked full experimental system_ext tree including the carrier RRO.

```sh
PYTHONPATH=experiments/radio python3 -B -m unittest discover -s experiments/radio/tests
python3 -I experiments/radio/check_radio.py --carrier-config "$CARRIER_CONFIG_SOURCE"
python3 -I experiments/radio/check_radio.py --system-ext "$SYSTEM_EXT_TREE"
```

These read-only checks cover source structure, selected file presence, property uniqueness, user and permission rules, and the adapter init definition. They do not authenticate APKs, inspect compiled resources, establish ABI compatibility, test calls or access a phone.

## Remaining validation

Recheck IMS registration, incoming and outgoing calls with two-way audio, SMS, MMS and mobile data across reconnects and suspend. Record modem crashes independently of full phone reboots. Test the guest's hardware and return path separately. A standalone release still needs a validated partition layout, boot chain, vendor compatibility, recovery, signed update generation, data migration and rollback testing.
