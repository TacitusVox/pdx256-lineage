# SPDX-License-Identifier: GPL-2.0-only
"""Write a unified diff against the exact Android common base to stdout."""
import argparse
import difflib
import os
from pathlib import Path
import subprocess
import sys

BASE = "41ff9038d2aa956980600d81634432b2571fcf97"
SOURCE = Path(__file__).resolve().parent / "src"
FILES = tuple("drivers/remoteproc/remoteproc_" + suffix
              for suffix in ("cdev.c", "core.c", "internal.h", "sysfs.c"))


def render(repository):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", str(repository), *args],
            env={"PATH": os.environ["PATH"], "GIT_NO_LAZY_FETCH": "1",
                 "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                 "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"},
        )

    if git("rev-parse", "--verify", BASE + "^{commit}").strip() != BASE.encode():
        raise ValueError("The expected Android common base is unavailable")
    chunks = []
    for name in FILES:
        original = git("cat-file", "blob", BASE + ":" + name)
        modified = (SOURCE / name).read_bytes()
        if not original or not modified or original == modified:
            raise ValueError("Expected a modified file for " + name)
        if not original.endswith(b"\n") or not modified.endswith(b"\n"):
            raise ValueError("File lacks a trailing newline at " + name)
        chunks.extend(difflib.diff_bytes(
            difflib.unified_diff, original.splitlines(True), modified.splitlines(True),
            ("a/" + name).encode(), ("b/" + name).encode(),
        ))
    return b"".join(chunks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("common", type=Path, help="local Android kernel/common Git repository")
    try:
        patch = render(parser.parse_args().common)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Could not produce a complete diff. {error}")
    sys.stdout.buffer.write(patch)
