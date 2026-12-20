# SPDX-License-Identifier: GPL-2.0-only
"""Prove a four-file diff round trip with a local, synthetic Git object store."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile


def main():
    review = runpy.run_path(str(Path(__file__).resolve().parents[1] / "review_diff.py"))
    files = review["FILES"]
    source = review["SOURCE"]
    render = review["render"]
    with tempfile.TemporaryDirectory() as td:
        env = {"PATH": os.environ["PATH"], "HOME": td, "GIT_CONFIG_NOSYSTEM": "1"}

        def git(*args, data=None):
            return subprocess.check_output(["git", "-C", td, *args], input=data, env=env)
        git("init", "-q", "--template=")
        for name in files:
            path = Path(td, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = (source / name).read_bytes().splitlines(True)
            path.write_bytes(b"".join(lines[:1] + lines[2:17] + [b"/* fixture */\n"] + lines[21:]))
        git("add", *files)
        tree = git("write-tree").decode().strip()
        fake = git("-c", "user.name=Fixture", "-c", "user.email=sample@example.invalid",
                   "commit-tree", tree, "-m", "synthetic comparison").decode().strip()
        render.__globals__["BASE"] = fake
        patch = render(td)
        git("apply", "--check", "--whitespace=error", "-", data=patch)
        git("apply", "-", data=patch)
        for name in files:
            if Path(td, name).read_bytes() != (source / name).read_bytes():
                raise AssertionError(name)
    print("PASS  Synthetic four-file diff round trip")


if __name__ == "__main__":
    main()
