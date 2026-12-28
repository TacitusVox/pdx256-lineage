# SPDX-License-Identifier: GPL-2.0-only
# Magisk's installer reads this file after it has unpacked the add-on.
# Sony's files rename some of the phone's name entries by sales region, so any
# one of them will do.
getprop | grep -E '^\[ro\.(product|build)\.' | grep -qE 'pdx256|XQ-FS' ||
    abort "! This add-on is for the Xperia 1 VII (pdx256), not for $(getprop ro.product.model)."

# Android reads the signature of a system app again only if its date has changed,
# and files from a zip keep theirs.
touch "$MODPATH"/system/product/app/*/*.apk
# What Android remembers of the app's manifest goes by the date of its folder.
# Magisk makes that folder anew at every start, while this phone's clock still
# says 1971, so an update would keep the old manifest for good.
rm -f "${PDX256_CACHE:-/data/system/package_cache}"/*/Pdx256ModemSwitch-*

ui_print " "
ui_print "  From the next restart the modem is OFF at every start."
ui_print " "
ui_print "  While it is off: no calls, no texts, no mobile data,"
ui_print "  and NO EMERGENCY CALLS. GPS needs the modem too."
ui_print "  Wi-Fi, Bluetooth and everything else work."
ui_print " "
ui_print "  To switch it on: the Modem tile in the quick settings,"
ui_print "  also on the lock screen, or Action next to this add-on"
ui_print "  in the Magisk app. That can take a minute. The modem"
ui_print "  then stays on until the next restart."
ui_print " "
ui_print "  If the first start with this add-on does not finish,"
ui_print "  restart the phone. The add-on then switches itself off."
ui_print " "
