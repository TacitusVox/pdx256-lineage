# Xperia 1 VII · LineageOS 23.2 bring-up

**Experimental source for the XQ-FS72. No working normal boot on slot B has been confirmed.** This directory records work through R5.76. The phone's existing default behavior remains the baseline for the radio experiment.

## Three-way LOW control · R5.58

[The five-file patch](low/assets/pdx256-modem-low-r558.patch) spans the Lineage telephony and Settings trees. Paths start at the Android source root. Review against matching sources with `git apply --check` before integrating. The exported Java files in [low/assets/tele](low/assets/tele/) are the already patched monitor and policy used by the host harness.

**Settings → Network & internet → Modem LOW hint** controls both phone IDs from the primary administrator's profile. Telephony reads the global preference `pdx256_low30_enabled`. The controller and monitor require product `lineage_pdx256_r42`, device `pdx256_r42` and model `XQ-FS72`.

| Value | Mode | New eligible LOW request |
| --- | --- | --- |
| 0 | Stock, default | Send the normal hint immediately. Missing and unrecognized values follow this path. |
| 1 | 30-second delay | Hold the hint and recheck eligibility at delivery. Waking cancels the pending delivery. |
| 2 | Suppress LOW | Withhold the hint for the eligible idle interval. Power use can increase. |

The experiment changes Android's LOW_DATA_EXPECTED hint. The kernel's remote processor recovery logic is separate. The Sony lab recorded another QPORT timeout during suppression. Neither policy has been shown to prevent the underlying radio fault.

## GKI build integration · R5.54a

The [Kleaf output planner](kleaf/output554a.py) separates the reference and modified Android 15 / 6.6 builds. The earlier modules-install failure occurred while tar was restoring host tool symlinks. The new layout hides the previous output tree, shares a fresh per-run Bazel cache and mounts separate empty scratch directories for each build. The planner checks both mount identities inside the build namespace. The original tool links stay intact. The [diagnostic classifier](kleaf/strategy554a.py) distinguishes printed shell commands from a sandbox failure. The build used processwrapper-sandbox for spawned actions and DdkHeadersArchive.

The reference and R2-derived kernel checks found 9,525 matching export CRCs and checked 95 module signatures. Runtime compatibility, radio stability and first boot require separate evidence. The Python exports inline the original guard instead of importing the private PC kit. The asset reader omits its machine-specific runner. The host tests below work independently.

## Host tests

Run from this directory with Python 3.11+ and a JDK 17+ containing the compiler module. These commands use temporary fixtures and fake Android services.

```sh
python3 -B -m unittest discover -s kleaf
python3 -B -m unittest discover -s low
python3 -IB low/host/check.py low/assets/tele
```

The Java harness exercises mode changes, two monitors and mismatched product identities. The Settings integration checks use a shared mock settings store. No radio, Android service, flash operation or actual kernel build runs in these tests.

## Installation findings

- R5.59 combined the framework, device inputs and kernel in a locally signed candidate. Signing and desktop verification alone do not prove Android can boot.
- R5.70 stopped at exclusive access to super while seven A-side logical mappings remained. R5.71 changed installer startup and reached a B boot request.
- B cycled at the Sony logo. B recovery could start. A cold start consumed slot retries without establishing where normal boot stopped. An older Sony modem panic was matched to a different boot.
- R5.76 attempted to add a first-stage observer. The host could not confirm the first transfer and stopped before sending the paired verification metadata or starting B. The observer has no confirmed result.
- Shared encrypted userdata is a separate risk. There is no B-specific evidence that a factory reset would correct the failure.

See the [recovery project](https://github.com/TacitusVox/pdx256-twrp) for the recovery port. The source in this directory has no flashable payload or release credentials.
