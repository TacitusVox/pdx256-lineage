LineageOS @VERSION@ (Android 16) for the Sony Xperia 1 VII XQ-FS72 (pdx256)
UNOFFICIAL and EXPERIMENTAL. Built on @DATE@ by one person with one phone.

When it was packed, nobody had installed this zip on a phone yet. What has been seen since
stands on its page: https://github.com/TacitusVox/pdx256-lineage/releases

Read all of this first and keep it open on a second screen. The installation erases the phone,
and a mistake can leave it unable to start. Get the files for BACK TO SONY'S ANDROID first.


NEVER

  - Never lock the bootloader while LineageOS is on the phone. It would not start any more.
  - Never flash vbmeta with --disable-verity or --disable-verification, although many guides and
    Magisk's own manual say so. This phone then shows "Your device is corrupt" and switches itself
    off.
  - Never change the active slot unless this text tells you to. The other slot can be empty.
  - In the recovery never tick "Metadata" under Advanced Wipe: the key to your data is there.
    Leave "Install TWRP App" alone, and in other recoveries every option that patches the boot
    image or switches off verification.


WORDS AND KEYS

  Slot         Most partitions exist twice, as a and b. The phone runs from one of the two, the
               active slot. LineageOS goes there.
  Recovery     A small system beside Android. Phone off, cable out, hold volume down and power.
  Fastbootd    The fastboot mode of the recovery: Reboot > Fastboot. The fastboot commands below
               are for this mode, except where they say "blue light".
  Blue light   Sony's own fastboot mode. Phone off, hold volume up, plug in the cable.
  Force off    Hold volume up and power until the phone has vibrated three times.


BEFORE YOU BEGIN

On the phone, in this order
  1. It has to be an XQ-FS72. Other models were never tried, and the installer cannot tell them
     apart. Calls, messages and mobile data have to work in Sony's Android: what fails there
     fails here too.
  2. Save your files somewhere else. Firmware from a PC, step 4, erases the phone. So does step 5.
  3. Remove the Google account and the screen lock in the settings. Otherwise the theft
     protection stays on, and LineageOS later takes no PIN and no app. If you use Google Messages,
     switch RCS chats off in its settings too. Otherwise messages from other people can go to the
     old Android for days, where nobody reads them.
  4. Sony's firmware has to be @FIRMWARE@: Settings > About phone > Build number. In a
     recovery the installer refuses every other version of Sony's Android. flash.sh, the way from
     a PC, cannot see the version: it asks you. So look at it now. Do not let the phone update
     itself: it may go past this version. Sony has had Android 17 for this model since October
     2026.
     If yours is older, write this one from a PC, as in BACK TO SONY'S ANDROID, and start it once
     without signing in. XperiFirm may offer only the newest version. If you cannot get this one,
     stop here and leave the bootloader as it is.
     If yours is newer, stop here too. Nobody has gone back from there, and a locked phone may
     refuse to start an older Android.
  5. Unlock the bootloader as Sony describes it. This erases the phone, and Sony gives it no more
     updates.
     https://opendevices.sony.net/aosp-on-xperia-open-devices/get-started/unlock-bootloader/
     In the set-up that follows, sign in nowhere and set no screen lock.
  6. Charge the battery. The recovery cannot read its level.

On the PC
  - adb and fastboot: https://developer.android.com/tools/releases/platform-tools
    On Windows each mode of the phone can need its own driver. If "adb devices" or "fastboot
    devices" shows nothing, look in the device manager. If the PC does not know the two
    commands, it does not know their folder: add the folder where you unpacked them to PATH.
  - On Windows also Git Bash, for flash.sh only. It comes with Git for Windows:
    https://gitforwindows.org. Enter all other commands in the Command Prompt: Git Bash makes a
    Windows path out of a word like /tmp/recovery.log.
  - This zip as it was downloaded. Safari on a Mac unpacks it by itself: use another browser, and
    do not pack the folder again. The file with .sha256 behind the name holds its check sum.
  - TWRP for this phone: https://github.com/TacitusVox/pdx256-twrp. OrangeFox from the same place
    starts, but nobody has installed a zip or formatted the data with it on a phone.
  - If you want Google apps: MindTheGapps for Android 16 and arm64, from
    https://github.com/MindTheGapps/16.0.0-arm64/releases. Other packages were never tried.


INSTALL

A. Sony's Android is on the phone
  TWRP was never started with Sony's own kernel. So LineageOS comes first, from the PC.
  1. Unpack this zip. That takes 6.5 GB. Put recovery.img from the TWRP package into the same
     folder, and nothing else from there.
  2. In Sony's Android switch on USB debugging, plug in the cable, and allow the PC on the
     phone's screen. On the PC:
         adb reboot fastboot
  3. In the unpacked folder, on Linux, on a Mac, or in Git Bash on Windows:
         bash flash.sh check
     This writes nothing. It has to end with OK and a NOTE that names Sony's firmware. On Windows
     right-click in the folder and choose "Open Git Bash here". The bash of PowerShell is another
     one and does not see the phone.
  4. Then this, as one line:
         bash flash.sh && fastboot flash recovery recovery.img
     flash.sh cannot see Sony's firmware version. It asks you, and writes only after you have
     typed yes. TWRP is written only after flash.sh has said DONE. If it says STOP, do what
     stands beside it, then enter the line again. Do not write TWRP before that: it takes the
     place of Sony's recovery, and you need that one to try again.
  5. Force off, cable out, and start the recovery with the keys. "fastboot reboot recovery" is
     not enough here: it shows Sony's recovery, which is still running. Red lines about /data
     are normal. Open Mount. If System and Vendor are not in the list, the recovery started too
     early: force off and start it again before you go on.
  6. Go on with C.

B. TWRP is on the phone, and it starts
  1. Start the recovery. Red lines about /data are normal.
  2. Advanced > ADB Sideload, swipe, and on the PC:
         adb sideload @ZIP@
     Or put the zip on an SD card and choose Install.
  3. Wait until the phone says "LineageOS is installed on slot ...". Go by the phone and not by
     the PC: adb ends in the same way when the installer has stopped. Its percentage covers two
     readings of the zip, one to check it and one to install, and does not reach 100.
     The screen goes dark after a minute. Press the power key once, briefly.
  4. Go on with C.

C. Before the first start
  1. Google apps, if you want them: in the recovery, in the same way as the zip in B. After the
     zip press Back, not Reboot System. Android gives them their permissions only at the first
     start after a new zip. Whoever wants them after that start has to wait for the next zip, or
     format the data once more.
  2. Only if another Android was on the phone, Sony's or any other: Wipe > Format Data, and type
     yes. This erases the internal storage, not the SD card. "Swipe to Factory Reset" is not
     enough. Without this step LineageOS may start over Sony's data, but its apps get no network,
     and Sony's Android cannot read that data any more either.
     Do this last. To install something after it, choose Reboot > Recovery first.
  3. Reboot > System. The warning about the unlocked bootloader comes at every start. The first
     start takes some minutes, and the phone may restart once.
  If Google says that the phone is not certified, register it there and restart it:
  https://www.google.com/android/uncertified

In OrangeFox the entries are Menu > ADB & Sideload, Files, and Menu > Reboot.


UPDATE

  The Updater in the settings does not know this phone. New zips are on the Releases page of
  https://github.com/TacitusVox/pdx256-lineage
  1. Save your files.
  2. Install the new zip as in B. If it needs another Sony firmware, it stops and says so.
  3. If you had Google apps, or want them from now on, install them before the next start. Every
     time, because the zip replaces the whole system. After the zip press Back, not Reboot
     System. If you had them and Android starts once without them, it deletes their data.
  4. Reboot > System. Never format the data for an update: it stays.
  5. If you had Magisk, put it in again, with the init_boot.img of the new zip. A patched file
     from before can take the Google apps out again.
  6. Automatic brightness stays as you had it. To switch it on: Settings > Display > Adaptive
     brightness.
  Never install an older zip over newer data. The key to the data follows the newest security
  update that has run, and an older Android cannot open it. If it happened, install the newer zip
  again.
  If you use add-ons of this project in Magisk: remove every one whose work is in the list under
  WHAT IS IN IT. The old add-on would cover the newer part of the images.


ROOT WITH MAGISK, after the first start

  1. Install the Magisk app, 31.1 or newer. Copy init_boot.img from this zip to the phone, let the
     app patch that file, and copy the result to the PC. Never take Sony's init_boot: with it the
     Google apps vanish without a message, and Android deletes their data.
  2. In the recovery choose Reboot > Fastboot. On the PC, with the name of your file:
         fastboot flash init_boot magisk_patched-12345.img
         fastboot reboot
     The blue light refuses init_boot.
  3. Open the app. If it asks for an additional set-up, agree.
  To take Magisk out, write init_boot.img from this zip in the same way. In the Magisk app never
  choose "Install to inactive slot": that changes the active slot.
  Never tried on a phone: step 1 with the init_boot.img of this zip, because the image for the
  test phone was put together on a PC, and Magisk's own installation in a recovery.


IF SOMETHING GOES WRONG

The installer says STOPPED. The reason stands beside it.
  "LineageOS is not complete now"
      Do not restart and do not switch off, unless the reason asks for it: the recovery needs
      images of this zip to start. Install the zip again right away.
  "This zip needs Sony's firmware" or "The modem in slot ..."
      Most likely the firmware is another version. If it is older, write the right one from a PC
      first, as in BACK TO SONY'S ANDROID, and start it once without signing in. If it is newer,
      stop here: see step 4 under BEFORE YOU BEGIN.
      Only if somebody changed the active slot before, your Android is in the other one. Go back
      to it in the blue light, start it, and begin again. X stands for its letter:
         fastboot set_active X
  "Slot ... holds no whole Android"
      Did the phone go off during an installation? Its firmware was checked before that. On the PC:
         adb shell touch /tmp/any-firmware
      Then install the zip again. If no installation was broken off, see "The modem in slot ...".
  "An update of the installed Android is not finished"
      Start Android, wait some minutes, and begin again. If Android does not start, only Sony's
      firmware from a PC helps, as in BACK TO SONY'S ANDROID. Format Data is refused then.
  For people who help testing: "adb shell touch /tmp/any-firmware" switches the check of the
  firmware off until the recovery restarts. Wi-Fi, calls or the start of Android may fail then.

A package cannot mount a partition
      The recovery closes the partitions when it formats the data and in its fastboot mode. Choose
      Reboot > Recovery and install the package again.

The phone went off during an installation
      Start the recovery with the keys and begin again: the zip, then the Google apps. Repeating
      only the Google apps can leave broken files, and their installer does not say so.

The cable came loose or the PC went to sleep while Google apps were being installed
      Begin again with the zip in the same way, even if the recovery said "Done!". Their installer
      does not notice that a part is missing.

The recovery says that no OS is installed
      It looked before the installation. Go by the words of the installer.

The camera app closes at every start
      A photo effect that was chosen in an older build is still stored. Settings > Apps > Camera >
      Storage: clear the storage. Your pictures stay.

LineageOS stopped starting after Magisk, a module or another change
      Write init_boot.img from this zip, as in ROOT WITH MAGISK. If that is not enough, install
      this zip again, and the Google apps if you had them. Your data stays.

"Your device is corrupt"
      Somebody wrote a changed vbmeta. Unpack this zip. In the blue light "fastboot getvar
      current-slot" shows your slot. Write its letter in place of X, and keep this order:
         fastboot flash vbmeta_X vbmeta.img
         fastboot set_active X

The phone returns to the recovery, or speaks of "Android Rescue Party"
      Android gave up: it crashed again and again, or it could not open its data. The recovery then
      suggests to format. First try what keeps your data. After an installation that was broken
      off: repeat it. After Magisk, a module or another change: see "LineageOS stopped starting"
      above. After an older zip: install the newer one again.
      If Format Data was left out after another Android, or if nothing else helps: Wipe > Format
      Data. It erases the phone.

LineageOS takes no PIN and no app
      The theft protection of the old Android is still on. Install the zip and the Google apps
      again, format the data, and sign in with the account that was on the phone before.

The logo stays when the recovery should start
      Force off, then press power alone. If the logo stays again, the phone was sent to the
      recovery by a command, and it remembers that until a recovery has run. Then put Sony's
      recovery back: Newflasher in a folder with only the file recovery_*.sin of the firmware, by
      steps 1 and 3 of BACK TO SONY'S ANDROID. Do not change the slot for this. Start it with the
      keys and choose "Reboot system now". Nobody has tried this here. "adb reboot fastboot" does
      not help: that is a part of the same recovery.
      If TWRP never starts and LineageOS is new on the phone, erase the data with Sony's recovery.
      Android's own recovery calls that "Wipe data/factory reset". It was done once on the test
      phone, and LineageOS started.

You want to erase the phone, or sell it
      First remove the Google account and the screen lock in the settings. The theft protection
      stays on otherwise, because Format Data does not reach it. Then Wipe > Format Data in the
      recovery. "Erase all data" in the settings cannot finish with the recoveries that were
      published until December 2026.


BACK TO SONY'S ANDROID

  This erases the phone. Nobody has done it from LineageOS yet. If LineageOS still starts, first
  remove the Google account and the screen lock in its settings. Otherwise Sony's Android may let
  nobody in without that account.
  1. XperiFirm downloads Sony's firmware for the XQ-FS72, Newflasher writes it. Both are programs
     of other people, on the XDA forum. Take @FIRMWARE@ if XperiFirm still has it. If it has
     only a newer one, that should bring Sony's Android back too, but nobody has tried it, and
     this zip does not fit on it.
  2. In the blue light: fastboot getvar current-slot
     If it says a, go on with step 3. If it says b, slot a has to become active first: Sony's
     package has a system for slot a only, and Newflasher stays on the active slot. The test
     phone did not start after that with b active.
     Do this only if your phone ran from slot a until you switched it yourself:
         fastboot set_active a      A locked phone refuses this. Unlocking erases it.
     In every other case slot a can be old or empty, and a phone on such a slot may not start at
     all. Then do not switch, and ask first, at the address under REPORT A PROBLEM.
  3. Phone off, hold volume down, plug in the cable: green light. Start Newflasher in the folder of
     the firmware. When it asks about keeping userdata, answer n. It asks more than that: at the
     question how to end, p switches the phone off, and y at "dump trim area" only saves a copy
     on the PC. Other versions of it may ask in other words.
  4. Start Sony's Android once. Only after that may you lock the bootloader.


KNOWN PROBLEMS

  - Nobody has tried an emergency call. Do not rely on this phone in an emergency.
@TEXTS@
@CALLS@
  - Wi-Fi calling and eSIM do not work. If your only line is an eSIM, move it to another phone
    before you begin.
  - There is no always-on display, no lighting up for notifications, no charging limit and no
    wireless display (Miracast).
  - The modem of the test phone crashes many times a day. A healthy phone should not show this. If
    yours restarts by itself, please report it.
@MODEM@
  - The PIN step of the first set-up asks for the PIN without end. Skip it there and set the PIN
    in Settings > Security.
  - On the test phone video turned white at times, under Sony's Android too. Please report it if
    you see it.
  - A watch that can control the phone may light the screen every 11 seconds. Settings > Connected
    devices > the watch: switch off "Input device". Pairing the watch again switches it on again.
  - The recovery cannot open the encrypted data: no backup of it, and no files from it.
  - Apps that ask Google whether the phone is unchanged, such as banking apps, may refuse to run.
  - Not tried: picture messages (MMS), Bluetooth headphones, hands-free sets and keyboards, the
    microphone of a headset, NFC, wireless charging, a hotspot with 5 GHz, Wi-Fi 7 and 6 GHz.


REPORT A PROBLEM

  At https://github.com/TacitusVox/pdx256-lineage/issues or where you found this zip. Say what you
  did, the words on the screen, the name of the zip, the slot and Sony's firmware. If the
  installation failed, fetch the log before you leave the recovery:
         adb pull /tmp/recovery.log
  Before you post it, delete the lines with ro.serialno and ro.boot.serialno. They hold the serial
  number of your phone. A bug report from Android holds far more about you: do not post one.


WHAT HAS BEEN TRIED

  This was true when the zip was packed. The page named at the top says what came after that.
  On the test phone, an XQ-FS72 with a faulty modem
    - Images like these, from the zip before this one, by sideload in TWRP over an older build,
      and MindTheGapps after them. LineageOS started, and the data was still there. That zip's
      installer restarted the phone at its very end, after it had written and compared
      everything. This one has another last step.
    - The older build, with the same kernel and the same parts of Sony, written from a PC, with
      and without Google apps and Magisk.
    - The change that lets text messages arrive, made by hand in the older build.
    - TWRP: a small zip by sideload and from the menu, Format Data, its fastboot mode.
  In a virtual phone on a PC, with the start parts of TWRP and of OrangeFox
    - This installer to its end, with small images. The one before it with images like these.
      Android's first stages started from the result. The virtual phone has no screen, no modem
      and no Android behind them.
  Never on a phone
    - This installer to its end, flash.sh, the Magisk app with init_boot.img of this zip, the
      way back to Sony's Android, and every other model.


WHAT IS IN IT

  LineageOS @VERSION@ with these changes:
@REPAIRS@
  - Settings > Network & internet > Modem LOW hint. This is an experiment: it can delay or hold
    back one message to the modem. It was never shown to help. Leave it on "Stock".
  - The text files of the security policy in system and system_ext, *.cil, were shortened during
    the first trials. Android does not read them here: it uses the compiled policy in odm.
    Builders: see docs/boot-loop.md at the address of this project.
  No root and no Google apps. The partitions have room for them.

  These parts are from Sony's firmware. Most of them are not free software and belong to Sony or
  its suppliers. The kernel modules are GPL-2.0, see the next section.
  vendor_dlkm, system_dlkm, vendor_boot, dtbo
                  as in Sony's firmware @FIRMWARE@
  vendor          the same, with one changed file: /etc/selinux/vendor_sepolicy.cil
  odm             the same, with five changed files in /etc/selinux: odm_sepolicy.cil,
                  precompiled_sepolicy and its three check sums
  init_boot       the same, with a list of partitions added, fstab.qcom, in the two places where
                  Android looks for it. It lets a package change system, system_ext and product
  system_ext      /priv-app/ims/ims.apk
                  /app/QtiTelephonyService/QtiTelephonyService.apk, signed again
                  /framework/pdx256-qti-telephony-hidl-wrapper.jar
                  /framework/pdx256-qti-telephony-utils.jar
                  /lib64/libimscamera_jni.so
                  /lib64/libimsmedia_jni.so
  product         /framework/pdx256-ims-ext-common.jar
@RADIO@@SCREEN@

LICENCES AND SOURCE CODE

  Kernel       boot.img is Google's Android Common Kernel 6.6.127 with changes. GPL-2.0. The folder
               source/kernel has the changes, names Google's source and tells how to build it.
  Modules      Those in vendor_dlkm, system_dlkm and vendor_boot are GPL-2.0 as well, and as Sony
               ships them. The ones in system_dlkm are Google's build of the same source as the
               kernel. For the others Sony has published "Open source archive for @FIRMWARE@":
        https://opendevices.sony.net/aosp-on-xperia-open-devices/downloads/open-source-archives/
               Sony says that it publishes the source of its GPL and LGPL software there. So this
               is also the place for some libraries in vendor, such as libnetfilter_conntrack and
               libnl. Nobody here has compared the archive with the modules or these libraries.
  LineageOS    https://github.com/LineageOS, branch lineage-23.2, and for the parts that LineageOS
               takes over unchanged https://android.googlesource.com. The phone names the exact
               commit of every project in /product/etc/build-manifest.xml. The projects with
               remote="aosp" in that file are at Google's address. Most of it is Apache-2.0. The
               licences are in etc/NOTICE.xml.gz of each image, except for some programs: bash,
               nano and rsync in system_ext are GPL-3.0. htop there is GPL-2.0, and so are the
               NTFS programs in system, such as mount.ntfs. The calendar in product, Etar, is
               GPL-3.0. vim and unrar in system_ext have licences of their own. They are in the
               folders external/vim and external/unrar of the source.
  Installer    META-INF/com/google/android/update-binary, flash.sh and pdx256-super are this
               project's, MIT. The source of pdx256-super and the notices of the libraries in it
               are in the folder source.
  Add-ons      The app for the camera button and the packages with settings, Pdx256*.apk, are this
               project's, GPL-2.0. Their source is at the address below, in the folders addons
               and experiments/radio. That of the Modem LOW hint is in the folder bringup,
               Apache-2.0.
  This project https://github.com/TacitusVox/pdx256-lineage
  The texts of GPL-2.0, GPL-3.0 and MIT are in the folder licenses.


THE IMAGES, in the order of writing: bytes, SHA-256
@TABLE@
