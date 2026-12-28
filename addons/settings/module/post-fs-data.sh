#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Some of these files change values that Android reads while it starts, and a wrong
# one could keep the phone from starting. So this add-on sits one start out after a
# start that did not finish: the modem can cause that too. If the next start with it
# does not finish either, it switches itself off. Magisk reads "skip_mount" and
# "disable" after this script. The lines of system.prop stay in a start without the
# files: none of them can stop Android.
cd "${0%/*}" || exit

# In front of the description, where the Magisk app shows it. Without it nobody could
# tell a start without the add-on from an add-on that does not work.
say() { sed -i -e 's/^description=\[[^]]*\] /description=/' -e "s/^description=/&$1/" module.prop; }

if [ ! -e starting ]; then
    rm -f skip_mount
    touch starting
    ! grep -q '^description=\[' module.prop || say ''
elif [ ! -e failed ]; then
    mv starting failed
    touch skip_mount
    say '[Not in use now, because the last start did not finish. If it is switched on here, the next restart brings it back.] '
else
    rm starting failed
    touch disable
    say '[It switched itself off: two starts with it did not finish. Switch it on here to try again.] '
fi
