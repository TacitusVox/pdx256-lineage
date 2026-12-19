# Xperia 1 VII framework and radio bring-up

This is a development snapshot for the XQ-FS72, Customized TW 71.1.A.2.265. The goal is a reliable LineageOS 23.2 phone. No installer or flashable release is provided. Test results below apply to one handset with the Sony vendor stack and a separate experimental modem recovery setup.

## What has run

| Milestone | Evidence and open work |
|---|---|
| R3.3 recovery | Compiled locally. Its signing key differs from the Sony chain. Device boot remains untested. |
| R4.5a framework and R4.7 guest | Booted Lineage using Dynamic System Updates (DSU) and returned to Sony on the test handset. No general fallback guarantee. |
| LTE | A fresh webpage loaded with Wi-Fi off after cycling mobile data. Recheck initial attach and reconnect without intervention. |
| Carrier voice | A normal call failed on the first guest. It advertised IMS support but exposed no compatible IMS service. Verify service selection, registration and calls separately. |
| 5G | The modem reported NR capability. Settings hid 5G and the carrier network mask omitted NR. Whether the new default changes this is open. |
| R4.30 combined candidate | Built and checked offline. The previous guest was removed. The new guest has no on-device radio result yet. |

## Source layout

[The guest product](../../device/sony/pdx256_r42) targets `lineage_pdx256_r42` with release `bp4a` and variant `user`. It builds only `system`, `system_ext` and `product`. Retain the matching LineageOS 23.2 and Qualcomm sources, the checkout's Bionic ARM64 UAPI headers and the original kernel-skip configuration. Keep the recovery target independent. The framework matrix and API 202404 compatibility declarations do not establish that the mixed framework and vendor policy passes every strict check. Resolving the outstanding policy conflicts remains a release requirement.

[The private-input recipe](../../vendor/pdx256_private_r45/Android.bp) describes three Java libraries and their declarations. In a separate private checkout, the JAR inputs use the paths in the recipe. The corresponding XMLs come from the same firmware.

| Stock declaration | Private module XML |
|---|---|
| `system_ext/etc/permissions/qti_telephony_hidl_wrapper.xml` | `r45a/pdx256-qti_telephony_hidl_wrapper.xml` |
| `system_ext/etc/permissions/qti_telephony_utils.xml` | `r45a/pdx256-qti_telephony_utils.xml` |
| `product/etc/permissions/ims_ext_common.xml` | `r45a/pdx256-ims_ext_common.xml` |

Keep library IDs and partition paths unchanged. In each local declaration, prefix only the JAR basename in the file attribute with `pdx256-` to match its installed stem. Keep proprietary files outside this public repository.

The [voice overlay](overlay) is a separate Soong module. It requests only the MMTEL service default in `com.android.phone`. The private R4.28 experiment also needs the matching IMS APK, JNI libraries, privileged permissions and user-type configuration. The public product does not automatically include this experiment.

[The R4.30 property helper](prop430.py) adds `ro.telephony.default_network=26` to an in-memory copy of a guest property file only if the key is absent. It preserves other assignments. This allows an NR-capable default and can cause a fresh guest to attempt 5G immediately. Network availability, subscription settings and carrier provisioning still matter. Neither change updates radio firmware.

## Exit criteria

1. Verify the new guest layout and all three signed images, boot it once, and confirm a return to Sony.
2. Confirm IMS binding and registration, then test ordinary outgoing and incoming calls, two-way audio, SMS in both directions, MMS and cellular data with Wi-Fi off. Record the network during calls. Data calling apps cannot establish carrier voice support.
3. Check the 5G setting and actual NR connection separately where coverage and service are known. Repeat LTE and 5G tests after a cold boot, sleep and cell changes. Isolate the two changes if a regression appears.
4. Exercise Wi-Fi, Bluetooth and watch reconnects, cameras, audio, fingerprint, GPS, SD card, USB, charging, suspend and battery use. Record modem restarts separately from full reboots.
5. Before a standalone release, resolve policy and interface checks, validate boot and recovery, establish signing and update procedures, and test rollback and data retention on appropriate hardware. A working DSU guest does not prove any of these.

## Local checks

From the repository root, run the following with Python 3.11 or newer. These checks use synthetic data and public source files only.

```sh
PYTHONPATH=experiments/radio python3 -B -m unittest discover -s experiments/radio/tests
```
