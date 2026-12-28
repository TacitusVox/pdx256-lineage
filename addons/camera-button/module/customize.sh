# SPDX-License-Identifier: GPL-2.0-only
# Magisk's installer reads this file after it has unpacked the add-on.
# Sony's files rename some of the phone's name entries by sales region, so any
# one of them will do.
getprop | grep -E '^\[ro\.(product|build)\.' | grep -qE 'pdx256|XQ-FS' ||
    abort "! This add-on is for the Xperia 1 VII (pdx256), not for $(getprop ro.product.model)."
[ -f /system/framework/org.lineageos.platform-res.apk ] ||
    abort "! This add-on is for LineageOS. Sony's Android does all this by itself."

# Android notices a changed app by its date, and files from a zip keep theirs.
touch "$MODPATH"/system/product/app/*/*.apk "$MODPATH"/system/product/overlay/*.apk
# But what it remembers of the app's manifest goes by the date of the app's folder.
# Magisk makes that folder anew at every start, while this phone's clock still says
# 1971, so an update would keep the old manifest for good.
rm -f /data/system/package_cache/*/Pdx256CameraButton-*

ui_print " "
ui_print "  From the next restart, for the camera button:"
ui_print "  - quick press: a short buzz and a screenshot, if the screen"
ui_print "    is on"
ui_print "  - hold: a buzz, and the camera opens while you still hold it"
ui_print " "
ui_print "  Switches: Settings > System > Camera button, and"
ui_print "  Settings > System > Buttons > Launch camera."
ui_print " "
if [ -d /product/app/Pdx256CameraButton ] && [ ! -d /data/adb/modules/pdx256-camera-button ]; then
    ui_print "  This LineageOS has all of that built in. The add-on only puts"
    ui_print "  its own version in that place. Without the add-on, the"
    ui_print "  built-in one is back."
else
    ui_print "  If a start with it does not finish, the next one goes without"
    ui_print "  it. If that happens twice, it switches itself off. The list"
    ui_print "  of modules in the Magisk app says so each time."
fi
grep -qs CAMERA /data/system/devices/keylayout/gpio-keys.kl \
        /product/usr/keylayout/gpio-keys.kl /odm/usr/keylayout/gpio-keys.kl || {
    ui_print " "
    ui_print "  ! Android does not know the button yet. Install the device"
    ui_print "  ! fixes too, or none of this will do anything."
}
ui_print " "
