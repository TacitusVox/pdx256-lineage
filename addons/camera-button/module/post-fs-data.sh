#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# The key handler runs in Android's core process, where a fault could keep the
# phone from starting. So it sits one start out after a start that did not
# finish: the modem can cause that too. If the next start with it does not finish
# either, the add-on switches itself off. LineageOS loads the handler because the
# overlay names it, so it is the overlay that goes. The app stays: if an app is
# missing at a start, Android forgets its settings, and the quick press would be on
# again. Magisk collects the add-on's files after this script.
cd "${0%/*}" || exit

# In front of the description, where the Magisk app shows it. Without it nobody could
# tell a start without the add-on from an add-on that does not work.
say() { sed -i -e 's/^description=\[[^]]*\] /description=/' -e "s/^description=/&$1/" module.prop; }

if [ ! -e starting ]; then
    [ ! -d overlay ] || mv overlay system/product/overlay
    touch starting
    ! grep -q '^description=\[' module.prop || say ''
elif [ ! -e failed ]; then
    mv starting failed
    mv system/product/overlay overlay
    say '[Not in use now, because the last start did not finish. If it is switched on here, the next restart brings it back.] '
else
    rm starting failed
    touch disable
    say '[It switched itself off: two starts with it did not finish. Switch it on here to try again.] '
fi
