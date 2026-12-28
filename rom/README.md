# The installer in the LineageOS zip

A recovery starts the zip and it installs itself. Unpacked on a PC, it does the same with `fastboot`. This folder is
the source of that part.

| File | What it is |
|---|---|
| `update-binary` | the installer, a shell script. It writes to the slot that the recovery runs from |
| `super.c` | `pdx256-super`, for what a shell cannot do: change the table of the partitions in `super`, and compare an image before and after it is written |
| `build.sh` | builds `pdx256-super` for the phone |
| `flash.sh` | the way from a PC, for a phone whose recovery cannot install the zip. It cannot see Sony's firmware, so it asks before it writes |
| `README.txt` | the guide in the zip |
| `NOTICE.txt`, `licenses/` | licences that go into the zip |
| `test_*` | the tests |

Words like `@VERSION@` are filled in when a zip is packed. The program that packs it is not here, because it needs the
finished images and Sony's firmware. The source of the kernel is in [kernel](../kernel) and
[experiments/mss](../experiments/mss).

## What the installer refuses

It refuses before it writes anything. It says why, and what to do next where something can be done:

- a zip that is damaged or cannot be read to its end
- a phone that does not call itself `pdx256` or `XQ-FS`, and a running Android
- another firmware of Sony than 71.1.A.2.265, if another Android is on the phone. It looks at the partition of the
  modem, which no ROM writes. Over this project's LineageOS it only shows what the modem says. `flash.sh` cannot look
  at all, so it asks
- an update of the installed Android that is not finished
- a recovery without its signature, because Android would not start beside it
- partitions with another size, and too little room in `super`

It never changes the active slot, erases no data and leaves the recovery alone. What is on the phone already is
skipped, so an installation that broke off can be repeated.

There is no `updater-script` beside it, on purpose. OrangeFox reads that file to tell whether a zip is a ROM, and most of
its builds change the boot images after one.

## Build `pdx256-super`

On Ubuntu 24.04, with the packages `gcc-aarch64-linux-gnu`, `git` and `curl`. The result is byte for byte the program in the zip.

```sh
git clone --depth 1 --branch v1.3.1 https://github.com/madler/zlib
curl -O http://ports.ubuntu.com/ubuntu-ports/pool/universe/m/musl/musl-dev_1.2.4-2_arm64.deb
dpkg-deb -x musl-dev_1.2.4-2_arm64.deb unpacked
mkdir musl
ln -s ../unpacked/usr/include/aarch64-linux-musl musl/include
ln -s ../unpacked/usr/lib/aarch64-linux-musl musl/lib
sh rom/build.sh zlib musl
sha256sum rom/pdx256-super      # c4fa5c98cc6241e6f00e35717d7575b55c5495782f921d15245eaf5f5e22bae8
```

## Tests

They need no phone, but `gcc`, the headers of zlib, `unzip` and `flock`. With `mksh` installed they use the same kind of
shell as the recoveries. Each takes up to two minutes.

```sh
python3 -I rom/test_super.py        # the table, against a second implementation of its format
python3 -I rom/test_device.py       # storage that fails, cables that come loose, power that goes
python3 -I rom/test_installer.py    # the whole installer with a real zip and stand-ins for the phone
```

## Licence

MIT ([text](licenses/MIT.txt)). [NOTICE.txt](NOTICE.txt) names the two libraries inside `pdx256-super`, zlib and musl.
