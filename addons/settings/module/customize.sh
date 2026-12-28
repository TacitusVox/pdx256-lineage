# SPDX-License-Identifier: GPL-2.0-only
# Magisk's installer reads this file after it has unpacked the add-on.
# Sony's files rename some of the phone's name entries by sales region, so any
# one of them will do.
getprop | grep -E '^\[ro\.(product|build)\.' | grep -qE 'pdx256|XQ-FS' ||
    abort "! This add-on is for the Xperia 1 VII (pdx256), not for $(getprop ro.product.model)."
[ -f /system/framework/org.lineageos.platform-res.apk ] ||
    abort "! This add-on is for LineageOS. Sony's Android does all this by itself."

# Sony's table for this screen is on the phone under a name that Android does not
# look for. Android would not start if the lowest brightness of the add-on lay
# below the table or the highest one above it, so look at both ends first.
table=/vendor/etc/displayconfig/display_id_147.xml
folder=$MODPATH/system/product/etc
grep -q '<value>0\.0013</value>' "$table" && grep -q '<value>1\.0</value>' "$table" ||
    abort "! Sony's table for the screen is missing or is another one. Nothing is changed.
  Please report this, and which images you installed."
mkdir -p "$folder/displayconfig"
cp "$table" "$folder/displayconfig/display_port_147.xml" ||
    abort "! Sony's table for the screen could not be copied. Nothing is changed."
set_perm_recursive "$folder" 0 0 0755 0644

# Android notices a changed app by its date, and files from a zip keep theirs.
touch "$MODPATH"/system/product/overlay/*.apk "$MODPATH"/system/system_ext/overlay/*.apk

ui_print " "
ui_print "  From the next restart:"
ui_print "  - Automatic brightness. Turn it on once:"
ui_print "    Settings > Display > Adaptive brightness."
ui_print "    The slider alone gets darker than before at the left"
ui_print "    end and less bright at the right end: full brightness"
ui_print "    is for sunshine, and automatic brightness uses it."
ui_print "  - Wi-Fi shows each network another address. A router"
ui_print "    that only lets known devices in has to let the"
ui_print "    phone in again."
ui_print "  - The camera has a button for each back lens."
ui_print "  - Smooth display and vibration can be set."
ui_print "  - Volume has smaller steps: 30 instead of 15 for music"
ui_print "    and 8 instead of 5 for calls. Both are quieter at first."
ui_print "  - Calls over LTE are offered with every carrier."
ui_print " "
if [ -f /product/overlay/Pdx256Screen.apk ] && [ ! -d /data/adb/modules/pdx256-settings ]; then
    ui_print "  This LineageOS has all of that built in. The add-on only puts"
    ui_print "  its own version in that place. Without the add-on, the"
    ui_print "  built-in one is back."
else
    ui_print "  If a start with it does not finish, the next one goes without"
    ui_print "  it. If that happens twice, it switches itself off. The list"
    ui_print "  of modules in the Magisk app says so each time."
fi
ui_print " "
