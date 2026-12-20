# SPDX-License-Identifier: GPL-2.0-only
"""Exercise pause and enable against the disposable platform fixture."""
import fcntl
import hashlib
from pathlib import Path
import runpy
import subprocess
import tempfile

folder=Path(__file__).resolve().parent
fx=runpy.run_path(str(folder/"platform_tests.py"))
source=fx['rewrite']((folder/'platform.sh').read_text()+(folder/'switch.sh').read_text())
bound=source.replace('@BOOTSHA@',hashlib.sha256(fx['BOOT']).hexdigest()).replace('@KID@',fx['KID'])

with tempfile.TemporaryDirectory() as td:
    root=Path(td)
    private, public=fx['fixture'](root,'normal')
    gate=private/'cancel'
    def call(command,allowed,paused,text=bound):
        p=subprocess.run(['/bin/sh'],input=text+'\n'+command+'\n',text=True,cwd=root,
                         capture_output=True,timeout=10,env={'R':td,'NODE':'remoteproc4','CASE':'normal','COUNT':'101'})
        assert (p.returncode==0)==allowed and gate.is_dir()==paused and not p.stderr,(command,p)
        assert not (root/'bad').exists() and 'send ' not in (root/'trace').read_text()
    call('switch_off',False,False,source)
    call('switch_off',True,True)
    call('switch_off',True,True)
    call('switch_on',False,True,source)
    with (private/'lease').open('r+') as fd:
        fcntl.flock(fd,fcntl.LOCK_EX)
        call('switch_on',False,True)
    lock=private/'inflight'
    lock.mkdir()
    call('switch_on',False,True)
    assert lock.is_dir()
    lock.rmdir()
    old=private.parent/'xperia-mss-v14'
    old.mkdir()
    call('switch_on',False,True)
    old.rmdir()
    call('switch_on',True,False)
    assert not (private/'session').exists()
    assert (public/'events.txt').read_text()=='v2 recorder\n'
    print("PASS  8 offline switch checks, no modem actions")
