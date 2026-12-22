# SPDX-License-Identifier: GPL-2.0-only
"""Read packaged source files without extraction or checkout access."""
from pathlib import Path, PurePosixPath
import zipfile

# Standalone source export. Keep the original guard without the PC kit.
def need(ok, why):
    if not ok:
        raise ValueError(why)


def read(name):
    rel=PurePosixPath(name)
    need(not rel.is_absolute() and '..' not in rel.parts and str(rel)==name,'asset_path')
    archive=getattr(globals().get('__loader__'),'archive',None)
    if archive:
        with zipfile.ZipFile(archive) as z:
            return z.read('assets/'+name)
    return (Path(__file__).parent/'assets'/rel).read_bytes()


def telephony():
    return {f:read('tele/'+f) for f in ('DeviceStateMonitor.java','Pdx256LowDelay.java')}
