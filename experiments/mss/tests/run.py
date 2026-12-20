#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Compile the policy and its real call sites against deterministic host doubles."""
from pathlib import Path
import subprocess as sp
import sys
import tempfile

here=Path(__file__).resolve().parent

def function(s,name):
    a=s.index('\n'+name+'(')+1
    return s[a:s.index('\n}',a)+2]+'\n'

def model(src):
    p=Path(src)/'drivers/remoteproc'
    core=(p/'remoteproc_core.c').read_text()
    cdev=(p/'remoteproc_cdev.c').read_text()
    text=(here/'mock.h').read_text()
    text+=core[core.index('enum mss_mode {'):core.index('static int rproc_boot_recovery(')]
    for name in ['static int rproc_boot_recovery','int rproc_trigger_recovery',
                 'static void rproc_crash_handler_work','static int rproc_do_boot',
                 'int rproc_mss_start','int rproc_boot','static int mss_shutdown_locked',
                 'int rproc_mss_stop','bool rproc_mss_close','static int rproc_do_shutdown',
                 'int rproc_user_shutdown','int rproc_shutdown','int rproc_set_firmware']:
        text+=function(core,name)
    for name in ['static int rproc_cdev_open','static ssize_t rproc_cdev_write','static int rproc_cdev_release']:
        text+=function(cdev,name)
    return text

def build(text, folder, flags=()):
    src=Path(folder)/'run.c'
    exe=src.with_suffix('')
    src.write_text(text)
    sp.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-parameter',
            '-Wno-sign-compare','-O2',*flags,str(src),'-o',str(exe)],check=True)
    return exe

if __name__=='__main__':
    text=model(sys.argv[1])+(here/'cases.c').read_text()
    with tempfile.TemporaryDirectory() as tmp:
        sp.run([str(build(text,tmp))],check=True)
