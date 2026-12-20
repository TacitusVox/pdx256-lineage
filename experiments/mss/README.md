# Xperia MSS v1.5 R2 source review

This experiment intercepts an eligible modem subsystem (MSS) crash and waits before attempting a managed restart. The original target is the XQ-FS72 running Sony 71.1.A.2.265 on slot A. The sources retain those checks. LineageOS support has not been validated.

The project addresses recovery after a fault. The underlying modem fault can still occur. A restart can panic the kernel or leave the phone without cellular service.

## What is here

- `src/drivers/remoteproc/` contains the four complete modified Linux source files from R2. These include earlier changes to the character device, core, internal definitions and sysfs. Original copyright notices remain in place.
- `helper/` contains the controller, Android checks, state management and an unbound launcher template. The boot image digest, kernel build ID and launcher digest remain placeholders. Host tests supply synthetic values in temporary directories.
- `tests/` contains host models that exercise functions extracted from the C source, threaded interleavings and the shell-to-C protocol. Additional shell fixtures live alongside the helper.

This source review package has no installation or activation step. It omits firmware, boot images, signing material, proprietary modules and device records. It does not implement a recovery ZIP, change radio bands or modify SIM settings.

## Host checks

From this directory on Linux, use Python 3.10 or newer, Git, a GNU C11 compiler named `cc` with pthreads, `sh`, Bash, awk, coreutils and util-linux (including `flock`). The temporary directory must allow running test executables. Use an ordinary account. No phone is required.

```sh
python3 -IB check.py
```

The checks use simulated clocks, hardware and Android state. They cover repeated faults, service loss, stale reservations, invalid inputs, worker exclusivity and early restarts. They cannot validate kernel integration, actual modem firmware, carrier service or recovery after a panic.

## Review the kernel changes

If your local Android `kernel/common` Git repository contains commit `41ff9038d2aa956980600d81634432b2571fcf97`, the following command writes the full four-file diff to standard output. It reads Git objects directly and leaves the checkout untouched. No intermediate Xperia patch is needed.

```sh
python3 -IB review_diff.py /path/to/kernel/common
```

The revision comes from the original build check. The host suite checks diff generation and reconstruction with a synthetic baseline. Comparison with the actual upstream commit and a complete kernel build require a separate matching source checkout.

## How the safeguards work

The kernel defaults to stock recovery. The controller checks the boot identity, software revision, kernel and boot image, a single modem power vote, the existing `pm-service` device handle, idle calls and a stable subscription before requesting managed recovery. It records a reservation before each operation. An uncertain result can block later attempts, including after reboot.

Each restart is tied to one crash number and its park timestamp. The kernel enforces a minimum 60-second park, and the controller waits at least 90 seconds. Following a successful return, a further restart requires at least 600 seconds of separation. These waits can overlap. The controller checks registration twice and samples stability over at least two more minutes before confirmation. A second fault during confirmation can leave the modem parked. A boot permits at most three distinct managed starts.

## Reading status

- `xperia_mss` reports the live policy and the number of crashes handled by this modem's remoteproc instance. That count includes faults followed by successful recovery under stock policy.
- `xperia_mss_diag` reports managed ownership and arming eligibility. The generic `recovery=enabled` flag alone cannot establish that the controller is running.
- `xperia_mss_retry` describes a parked incident and the managed start and confirmation counters. Its `crash` field can be zero even after stock recoveries.
- To identify a live worker, correlate the kernel boot UUID with the worker session, its held lease and its latest event, then compare these with the live modem policy. An enabled marker or an earlier boot's log alone is insufficient. Missing or inaccessible readings leave status unknown.

## License

This directory is distributed under GPL-2.0-only. See [COPYING](COPYING).
