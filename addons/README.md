# The add-ons

Small apps and settings that LineageOS needs on this phone. Each folder builds an add-on for
[Magisk](https://github.com/topjohnwu/Magisk), so that it can be tried on a phone before it goes into the images.

| Folder | What it does | In the LineageOS zip? |
|---|---|---|
| `camera-button` | Holding the camera button buzzes and opens the camera, a quick press takes a screenshot. The switches are under Settings > System | yes |
| `settings` | Values that Sony keeps on its own side of Android, as overlays and properties: automatic brightness, a random Wi-Fi address and the hotspot, a button for each lens, calls over LTE, battery, vibration, volume | yes |
| `modem-switch` | For a phone with a failing modem. The modem stays off at every start, and a tile turns it on until the next restart. **While it is off there are no calls, no messages, no mobile data and no emergency calls** | no |

They are for this project's LineageOS on the Xperia 1 VII (`pdx256`), and refuse every other phone. `camera-button` and
`settings` are built into the images, so nobody who installs the zip needs these two as add-ons.

The app of `camera-button` runs inside Android's core process. If that process starts three times within ten minutes,
the third start goes without the app, so that a fault in it cannot keep the phone from starting.

## Build

It takes Linux on an Intel or AMD processor, Python 3.11 or later, and a JDK of version 17 or later. The first run
fetches four build tools from Google and Maven Central and compares each with its sum.

```sh
python3 addons/camera-button/build.py --out out
python3 addons/settings/build.py --out out
python3 addons/modem-switch/build.py --out out
```

Every build signs with a new key and throws it away. So two builds with the same JDK differ in their signatures only.

## Tests

```sh
python3 -B addons/camera-button/test_module.py       # the scripts of an add-on, in every shell at hand
python3 -B addons/settings/test_module.py
python3 -B addons/modem-switch/test_module.py        # takes one or two minutes
python3 -B addons/settings/test_check_images.py      # needs a JDK
python3 -B addons/test_apk.py                        # needs a JDK
python3 -B addons/camera-button/test_app.py          # the app in a simulated Android. Needs a JDK 21 or later and Maven
python3 -B addons/modem-switch/test_app.py           # the same
```

`addons/settings/check_images.py` compares the finished add-on with the images it is for.

## Licence

GPL-2.0-only ([text](../COPYING)).
