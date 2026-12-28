# Four changed kernel files for the modem's restart

The kernel in the published images contains the four files in
[src/drivers/remoteproc](src/drivers/remoteproc). They replace the files of the same names in
Google's Android Common Kernel at commit `41ff9038d2aa956980600d81634432b2571fcf97`. What else the
kernel was built from, and how to build it, is in [kernel/](../../kernel).

## What they are for

When the modem of this phone crashes, the kernel normally starts it again within seconds. If that
start fails, the kernel stops and the whole phone restarts. The experiment let the modem rest for at
least a minute first and then started it under the control of a program that runs as root. The hope
was that fewer starts would fail.

**No benefit was seen.** On one phone with a modem fault, under Sony's Android, 3 of 17 delayed starts
failed, against 14 of 112 immediate ones. That is too little to say whether the delay changes anything.
Its price is certain: a delayed start kept the phone without service for 100 seconds and more, an
immediate one usually for about 4 seconds. The experiment is over.

## In the published kernel it is switched off

The setting is `stock` after every start, only root can change it, and nothing in the images does.
Switched off, the files behave like Google's: on a PC, 60,000 random sequences of calls gave the same
results with both versions, except that the changed one also frees a wake lock that the original
forgets when one crash is reported twice. The test phone reported this state under LineageOS on
23 December 2026:

```
xperia_mss        stock votes=1 crashes=0
xperia_mss_diag   v1.5 arm=shutdown-on-close arm-managed=ready close=1 opens=1 starter=1 managed=0 draining=0
```

Both are files of the modem's entry under `/sys/class/remoteproc`. One difference stays and is
useful: if the program that holds the modem goes away in the middle of a crash, the modem is switched
off when the restart is over. With Google's files it would run on without an owner.

A setting of Android decides whether a crashed modem may restart alone at all. It is missing in the
package of 23 December, so there every modem crash restarts the phone, with or without these files.
See [the README](../../README.md#what-is-wrong-with-the-package-of-23-december-2026).

## What is here

| Folder | Content |
|---|---|
| `src/` | the four files, complete |
| `helper/` | the program that controlled the experiment. It asks for a property of Sony's Android and for slot A, so it does nothing under LineageOS. Its launcher holds placeholders and cannot be installed as it is |
| `tests/` | tests for a PC, with stand-ins for the clock, the modem and Android |

`review_diff.py` prints the changes as one patch. It needs a local clone of `kernel/common` that has
the commit above:

```sh
python3 -IB review_diff.py /path/to/kernel/common
```

## Tests

On Linux, with Python 3.10 or later, Git, a C compiler named `cc`, `sh`, Bash, awk and util-linux.
No phone.

```sh
python3 -IB check.py
```

They cover repeated crashes, wrong input, two programs at the same time and restarts that come too
early. They cannot tell anything about the real modem.

## Licence

GPL-2.0-only, see [COPYING](COPYING). The copyright notices of the original files are unchanged, and
each file says that it was modified.
