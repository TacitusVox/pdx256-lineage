#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Summarize a local Android bugreport ZIP without reading unrelated entries."""
import argparse
import re
import zipfile
import zlib
from collections import Counter

LIMIT = 256 * 1024 * 1024
LINE_LIMIT = 512 * 1024
MSS = r"4080000\.remoteproc-mss(?![\w.-])"
HANDLED = re.compile(r"handling crash #([0-9]{1,10}) in " + MSS)
MARKERS = {
    "detected": re.compile(r"crash detected in " + MSS),
    "parked": re.compile(MSS + r" parked after crash #[0-9]+"),
    "managed starts": re.compile(r"managed MSS start #[0-9]+ after crash #[0-9]+"),
    "up": re.compile(r"remote processor " + MSS + r" is now up"),
    "QPORT": re.compile(r"\bQPORT(?:\(|_|\b)"),
}
RESET = re.compile(r"\b(?:RIL_)?UNSOL_MODEM_RESTART\b|\bonModemReset\b|\bmodemReset:|\bmodemRestart\b", re.I)
SECONDS = re.compile(r"^(?:<\d{1,3}>)?\[\s*(\d{1,10}\.\d{1,9})\]")
WALL = re.compile(r"^(?:\d{4}-)?(\d\d-\d\d \d\d:\d\d:\d\d)(?:\.\d+)?\s")
SECTION = re.compile(r"^------ (SYSTEM PROPERTIES|PROCESSES AND THREADS|PROCESSES|RADIO LOG|KERNEL LOG)(?: \([^\n]*\))? ------$")
WORKER = re.compile(r"(?:^|\s)(?:\S*/)?(?:a?sh)\s+/data/adb/xperia-mss-v15/watch\.sh(?:\s|$)")
PROPS = {
    "ro.gsid.image_running": "1",
    "ro.semc.version.sw_revision": "71.1.A.2.265",
    "ro.lineage.version": None,
}
PROP = re.compile(r"^\[([.a-z_0-9]+)\]: \[([^\]]*)\]$")


def entry(z):
    """Use only the named text report. Never extract files or inspect screenshots."""
    files = z.infolist()
    names = [f for f in files if re.fullmatch(r"bugreport-[^/\\\x00]+\.txt", f.filename)]
    refs = [f for f in files if f.filename == "main_entry.txt"]
    if len(refs) > 1 or (refs and refs[0].file_size > 4096):
        raise ValueError
    if refs:
        name = z.read(refs[0]).decode("utf-8").strip()
        names = [f for f in names if f.filename == name]
    if len(names) != 1 or not 0 < names[0].file_size <= LIMIT:
        raise ValueError
    return names[0]


def read_lines(stream):
    while raw := stream.readline(LINE_LIMIT + 1):
        if len(raw) > LINE_LIMIT:
            raise ValueError
        yield raw.decode("utf-8", "replace").rstrip("\r\n")


def analyze(lines):
    section = ""
    counts = Counter()
    props = {}
    times = {}
    highest = 0
    seen = set()
    for line in lines:
        if line.startswith("------ "):
            header = SECTION.fullmatch(line)
            section = header[1] if header else ""
            if section:
                seen.add(section)
            continue
        if line.startswith("--------- "):
            if section in ("RADIO LOG", "KERNEL LOG"):
                if not re.fullmatch(r"--------- (?:beginning of|switch to) " + section.split()[0].lower(), line):
                    section = ""
            continue
        if section == "SYSTEM PROPERTIES":
            m = PROP.fullmatch(line)
            if m and m[1] in PROPS:
                expected = PROPS[m[1]]
                props[m[1]] = bool(m[2]) if expected is None else m[2] == expected
        elif section in ("PROCESSES AND THREADS", "PROCESSES"):
            if line.strip():
                counts["process lines"] += 1
                counts["magiskd"] += bool(re.search(r"\bmagiskd\b", line))
                counts["worker"] += bool(WORKER.search(line))
        elif section in ("KERNEL LOG", "RADIO LOG"):
            mono = SECONDS.match(line) if section == "KERNEL LOG" else None
            wall = WALL.match(line)
            if not (mono or wall):
                continue
            clock = "kernel seconds" if mono else section.lower() + " wall time"
            t = float(mono[1]) if mono else wall[1]
            times[clock] = (times.get(clock, (t, t))[0], t)
            counts[section] += 1
            if section == "RADIO LOG":
                counts["reset mentions"] += bool(RESET.search(line))
                continue
            m = HANDLED.search(line)
            if m:
                highest = max(highest, int(m[1]))
                counts["handled"] += 1
            for key, regex in MARKERS.items():
                counts[key] += bool(regex.search(line))
    return seen, props, times, counts, highest


def summarize(path):
    with zipfile.ZipFile(path) as z, z.open(entry(z)) as fp:
        seen, props, times, c, highest = analyze(read_lines(fp))
    if not seen:
        raise ValueError
    def flag(name):
        return {True: "yes", False: "no", None: "unseen"}[props.get(name)]
    yield "Lineage property={} | DSU flag set={} | Sony .265 sw_revision match={}".format(
        flag("ro.lineage.version"), flag("ro.gsid.image_running"), flag("ro.semc.version.sw_revision"))
    if c["process lines"]:
        yield f"Process snapshot | magiskd visible={bool(c['magiskd'])} | full R2 worker command visible={bool(c['worker'])}"
    else:
        yield "Process snapshot unavailable"
    yield "Worker lease and kernel arming unverified. The Sony worker requires the .265 revision property."
    for clock, bounds in times.items():
        yield f"Retained {clock} | first={bounds[0]} last={bounds[1]}"
    if c["KERNEL LOG"]:
        yield f"Kernel rows={c['KERNEL LOG']} | MSS handled lines={c['handled']} | highest handled #={highest or 'unseen'}"
        yield " | ".join(f"{key}={c[key]}" for key in MARKERS)
    else:
        yield "Current kernel log unavailable or unrecognized"
    if c["RADIO LOG"]:
        yield f"Radio rows={c['RADIO LOG']} | reset mentions={c['reset mentions']}"
    else:
        yield "Radio log unavailable or unrecognized"
    yield "Rows may overlap or be missing. Only a live MSS counter can establish the instance total."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", help="local bugreport ZIP, kept private")
    args = parser.parse_args()
    try:
        for line in summarize(args.report):
            print(line)
    except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        parser.error("Cannot read a single supported Android text report in this ZIP.")


if __name__ == "__main__":
    main()
