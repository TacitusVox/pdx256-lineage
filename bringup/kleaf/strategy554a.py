# SPDX-License-Identifier: GPL-2.0-only
"""Classify the bounded Kleaf diagnostic excerpt. No log text is exported."""
import re

# A syntactically valid mnemonic could still be private. Report known literals only.
_KNOWN = {name.encode("ascii"): name for name in (
    "KernelUapiHeaders", "DdkHeadersArchive", "DdkHeaders", "DdkModule",
    "KernelBuild", "KernelBuildConfig", "KernelBuildAbi", "KernelConfig",
    "KernelEnv", "KernelHeaders", "KernelHeadersArchive", "MergedKernelUapiHeaders",
    "KernelModule", "KernelModulesInstall", "KernelModuleGroup", "KernelModules",
    "KernelImages", "KernelImage", "KernelUnstrippedModulesArchive",
    "KernelBuildMixedTree", "KernelBuildModulesPrepare", "ModulesPrepare",
    "SystemDlkmImage", "VendorDlkmImage", "Initramfs", "BootImages", "Genrule",
)}
_ANSI = re.compile(rb"\x1b\[[0-9;]*[a-zA-Z]")
_ACTION = re.compile(rb"\berror executing ([^\s]{1,128}) command\b", re.I)
_GUARD = re.compile(rb"^\s*(?:FATAL:\s*)?this action must be executed in a sandbox\b", re.I)
_SANDBOX = re.compile(rb"/(?:sandbox|linux-sandbox|processwrapper-sandbox|bazel-working-directory)/")
_ROOT = re.compile(rb"/execroot/[A-Za-z0-9_.+-]+/?$")


def describe(raw: bytes) -> dict:
    """Action names describe all errors in the excerpt, without inferring causality."""
    actions = set()
    locations = set()
    for line in _ANSI.sub(b"", raw).splitlines():
        for match in _ACTION.finditer(line):
            actions.add(_KNOWN.get(match[1], "other"))
        if _GUARD.match(line):
            path = line.partition(b"Actual:")[2].strip()
            label = "unknown"
            if path.startswith(b"/") and _ROOT.search(path):
                label = "sandbox" if _SANDBOX.search(path) else "plain_execroot"
            locations.add(label)
    return dict(sandbox_guard_failed=bool(locations),
                working_directory=next(iter(locations)) if len(locations) == 1 else "unknown",
                action_mnemonics=sorted(actions))
