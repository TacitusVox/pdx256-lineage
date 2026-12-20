# Observing 5G on the Xperia 1 VII

One XQ-FS72 with Sony Customized TW 71.1.A.2.265 retained the experimental AT&T R1 band list through a reboot into Sony. A subsequent Lineage guest used the same phone. Both observations used the Android phone 0 telephony registry.

| System | Registered on LTE with a secondary serving NR channel | Display override |
|---|---|---|
| Sony | 6 of 6 samples | NR_NSA throughout |
| Lineage guest | 5 of 6 samples | NR_NSA throughout, including the first LTE-only reading |

This is evidence of 5G non-standalone service. LTE anchors the connection and Android reports a secondary 5G channel. The first Lineage sample illustrates why an icon alone is insufficient. The band numbers were unavailable. These snapshots cannot show whether any bytes used NR, prove which policy the modem selected, or predict stability. The observation does not establish 5G support on an unmodified handset.

## Repeat the observation

Use Python 3.10+ and current Android platform tools on the host. Connect one authorized USB debugging device and wait for Android to finish booting. From the repository root run

```sh
python3 -I experiments/rf/observe_nr.py
```

The observer takes six samples with five seconds between reads. It binds to the USB transport, checks boot count, OS indicators and uptime, and stops if continuity checks fail. It uses ordinary ADB shell permissions. The phone filters the registry before returning data. The script prints no serial, subscriber, operator or cell IDs and saves no logs. It changes no phone settings and initiates no cellular traffic.

- `PS0=HOME/LTE` or `ROAMING/LTE` indicates LTE packet registration. `NR-S` identifies a secondary serving NR channel. `n?` means the channel role was visible but the band was unavailable. A dash means no matching channel was seen.
- The reported NR state can be masked. Display overrides and availability flags alone never count as an active connection. Repeated samples may reflect the same cached data.
- Compare runs in similar locations and traffic conditions. Check the active data SIM separately on dual-SIM devices. Phone 0 may differ from the active data phone. A blank DSU property leaves the boot environment uncertain.

## Check two existing local XML files

Only the exact stock and experimental R1 versions of `band_set_01.xml` from this experiment are recognized. Keep both outside the checkout. Supply the paths in that order.

```sh
python3 -I experiments/rf/compare_policy.py /path/to/stock/band_set_01.xml /path/to/r1/band_set_01.xml
```

The checker verifies lengths and SHA-256 before parsing. In the AT&T list the empty NSA set became n5 and n77. LTE B2, B4, B5, B12 and B66 stayed unchanged. SA and NRDC stayed empty. The checker compares the rest of the parsed policy after normalizing that one NSA entry in memory. It includes no Sony XML, diagnostic access, installer or write path.

## Offline tests

```sh
python3 -B -m unittest discover -s experiments/rf/tests -v
```

The tests use synthetic records, simulated ADB and generated XML. Shell filter tests need a POSIX shell, sed and grep.
