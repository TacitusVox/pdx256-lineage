# The "Modem LOW hint" switch

The change to LineageOS's own code that is in the published images. Everything else about this phone is in
the other folders, see [the README](../README.md). Why LineageOS did not start at first is in
[docs/boot-loop.md](../docs/boot-loop.md), and the recoveries are in
[pdx256-twrp](https://github.com/TacitusVox/pdx256-twrp).

## What it does

Android tells the modem when it expects little data, mostly when the screen goes off and the phone is not
charging. The modem of the test phone seemed to crash mostly at such changes, so this switch was added to
try two other ways. It is in **Settings > Network & internet > Modem LOW hint**:

| Setting | `pdx256_low30_enabled` | What happens |
|---|---|---|
| Stock (default) | 0, or not set | the hint goes out at once, as in every LineageOS |
| 30-second delay | 1 | the hint waits 30 seconds. Waking the screen cancels it |
| Suppress LOW | 2 | the hint is not sent. This can use more battery |

It holds for both SIM slots, and only an administrator's main profile can change it. It works on the product
`lineage_pdx256_r42` with the model XQ-FS72 only.

**Neither setting has been shown to prevent a crash.** On the test phone, under Sony's Android, the modem
crashed with both of them. Leave the switch on Stock unless you want to try something.

## Files

- [low/assets/pdx256-modem-low-r558.patch](low/assets/pdx256-modem-low-r558.patch) changes or adds five files in
  `frameworks/opt/telephony` and `packages/apps/Settings`. Use it from the root of the Android tree, first as
  `git apply --check FILE`, then as `git apply FILE`. It fits the commits in
  [docs/build-manifest.xml](../docs/build-manifest.xml).
- [low/assets/tele](low/assets/tele) has the two telephony files with the change already in them, for the tests.

## Tests

For a PC with Python 3.11 or later and a JDK 17 or later. They run the changed telephony code against small
stand-ins for Android. No phone and no radio are involved.

```sh
cd bringup
python3 -B -m unittest discover -s low
python3 -IB low/host/check.py low/assets/tele
```

Licences: the files in `low/` are under Apache-2.0 as in LineageOS ([text](low/LICENSE-Apache-2.0)), except
`low/assets554.py`. That file and this page are GPL-2.0-only ([text](low/COPYING)).
