# SPDX-License-Identifier: GPL-2.0-only
"""Keep all pre-R5.54a Bazel actions and shared output links out of this build."""
import os
from pathlib import Path
import re
import stat
# Standalone source export. Keep the original guard without the PC kit.
def need(ok, why):
    if not ok:
        raise ValueError(why)

RUN = re.compile(r'pdx256-lineage-r554a-[a-z0-9_]{8}')
CACHE = 'private-kleaf-out'
LEAF = 'android15-6.6'
TARGET = '/work/src/out'
TOOLS = ('bash','perl','rsync','sh')


def _directory(p):
    s=p.lstat()
    need(stat.S_ISDIR(s.st_mode) and p.resolve(strict=True)==p and
         s.st_uid==os.getuid(),'kernel_output_directory')
    return s


def _id(p):
    s=_directory(p)
    return str(s.st_dev)+':'+str(s.st_ino)


def _private(p):
    need(stat.S_IMODE(_directory(p).st_mode)==0o700,'private_build_output')


def previous(base):
    """Examine fixed names with lstat only. Never resolve a tool link."""
    location=base/'src/out'
    _directory(location)
    for part in (LEAF,'common','host_tools'):
        location=location/part
        if not os.path.lexists(location):
            return []
        _directory(location)
    return [name for name in TOOLS if (location/name).is_symlink()]


def create(root,out):
    need(out.parent==root and RUN.fullmatch(out.name),'wrong_output_run')
    _private(out)
    cache=out/CACHE
    cache.mkdir(mode=0o700)
    (cache/LEAF).mkdir(mode=0o700)
    return _id(cache)


# Inspect both mount points in the same process namespace that will run Kleaf.
# The original output tree has no alternate bind. Old execroot strings cannot
# cause the compiler to resolve the old host_tools directory in this namespace.
PROBE = """
set -eu
[ "$PWD" = /work/src ]
[ "$(/usr/bin/stat -c '%d:%i' /work/src/out)" = "$1" ]
[ "$(/usr/bin/stat -c '%d:%i' /work/src/out/android15-6.6)" = "$2" ]
if [ "$3" = kleaf ]; then
    [ ! -e /work/src/out/android15-6.6/common ] && [ ! -L /work/src/out/android15-6.6/common ] || exit 41
fi
shift 3
exec "$@"
"""


def command(base,work,step,ns,args,report):
    """Add a per-run cache and a separate initially empty per-build scratch mount."""
    out=work.parent
    need(base.name=='pdx256-kernel-r553' and out.parent==base.parent
         and RUN.fullmatch(out.name) and (work.name=='kernel'
              or re.fullmatch(r'reference-[a-z0-9_]{8}',work.name))
         and step in ('kleaf','symbols'),'wrong_kernel_build_scope')
    _private(base)
    _private(out)
    _private(work)
    cache=out/CACHE
    scratch=work/'private-kleaf-scratch'
    _private(cache)
    _private(cache/LEAF)
    prior=previous(base)
    need(not os.path.samefile(base/'src/out',cache),'kernel_cache_alias')
    if step=='kleaf':
        scratch.mkdir(mode=0o700)
        report['isolation']=dict(hidden_original_out=True,previous_links=prior,
              shared_new_cache=True,empty_branch_per_build=True,tools_removed=False)
    _private(scratch)
    if step=='kleaf':
        need(not any(scratch.iterdir()),'dirty_kernel_scratch')
    need(ns.count('--chdir')==1 and '--unshare-all' in ns and '--share-net' not in ns,
         'unexpected_kernel_namespace')
    i=ns.index('--chdir')
    return [*ns[:i],'--bind',str(cache),TARGET,'--bind',str(scratch),TARGET+'/'+LEAF,
            *ns[i:],'/usr/bin/bash','--noprofile','--norc','-c',PROBE,'r554a',
            _id(cache),_id(scratch),step,*args]
