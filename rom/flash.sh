#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Installs LineageOS from a PC, with the phone in fastbootd: Reboot > Fastboot in the recovery,
# or "adb reboot fastboot" while Android runs. For Linux, macOS, and Git Bash on Windows.
#   bash flash.sh check    reads only: compares the phone with the images
#   bash flash.sh          the same, asks about Sony's firmware, then writes every image to the slot the phone runs from
# It erases no data, selects no slot and does not restart the phone.
set -u
cd "$(dirname "$0")" || exit 1
FB=${FASTBOOT:-fastboot}
SUPER_BYTES=@SUPER@
FIRMWARE=@FIRMWARE@
# name:bytes:lies in super, in the order of writing
PARTS="@PARTS@"
MARGIN=@MARGIN@
changed=
# This ends a transfer that was cut off. Until then the phone takes every command for the rest of the image.
again="Start the fastboot mode of the phone again: in TWRP and OrangeFox Enable ADB, then Enable Fastboot; in Sony's recovery Enter recovery, then Enter fastboot. Then run this again."
stop() { echo "STOP | $1"; exit 1; }
# Unlike the zip, this does not forbid a restart: fastbootd writes a start image only when it has all of it, so that the
# recovery stays whole.
broken() {
 [ -n "$changed" ] || stop "$1. Nothing was changed."
 stop "$1. LineageOS is not complete now, but the recovery still works. $again"
}
var() { "$FB" getvar "$1" 2>&1 | tr -d '\r' | sed -n "s/^\((bootloader) \)\{0,1\}$1: *//p" | head -n 1; }
size() { s=$(var "partition-size:$1"); [ -n "$s" ] || return 1; echo "$((s))"; }
sums() { if command -v sha256sum > /dev/null; then sha256sum --status -c "$1"; else shasum -a 256 --status -c "$1"; fi; }
each() {
 for row in $PARTS; do
  IFS=: read -r name bytes logical <<ROW
$row
ROW
  part=$name$S
  "$1"
 done
}
# The phone names no size for a partition that is missing, and none for one that is in use.
same() {
 case "$logical$(var "is-logical:$part")" in
 1yes | 0no) ;;
 1) stop "the phone has no partition $part. Somebody has deleted it. This puts it back: fastboot create-logical-partition $part 0    Then run this again. Nothing was written." ;;
 0) stop "the phone has no partition $part. Nothing was written." ;;
 *) stop "$part does not lie where an XQ-FS72 has it. Nothing was written." ;;
 esac
 s=$(size "$part") || stop "the phone does not tell the size of $part. $again Nothing was written."
 [ "$logical" = 1 ] || [ "$s" = "$bytes" ] || stop "$part has $s bytes on the phone and $bytes here. Nothing was written."
 grow=$((grow + logical * (bytes - s)))
}
free() {
 all=$("$FB" getvar all 2>&1 | tr -d '\r' | sed 's/^(bootloader) //')
 case "$state$all" in none*) ;; *-cow:*) stop "$unfinished" ;; esac
 used=0 away=
 for p in $(printf '%s\n' "$all" | sed -n 's/^is-logical:\([A-Za-z0-9_-]*\): *yes *$/\1/p'); do
  s=$(printf '%s\n' "$all" | sed -n "s/^partition-size:$p: *\(0x[0-9A-Fa-f]*\) *$/\1/p" | head -n 1)
  [ -n "$s" ] || stop "the phone did not report the size of $p. Nothing was written."
  used=$((used + s))
  # "scratch" of adb remount, for example
  case $p in *_a | *_b) ;; *) away="$away${away:+; }fastboot delete-logical-partition $p" ;; esac
 done
 [ "$used" -gt 0 ] || stop "the phone did not list the partitions in super. Nothing was written."
 [ $((used + grow + MARGIN)) -le "$SUPER_BYTES" ] ||
  stop "super has too little room: $(((used + grow) / 1000000)) of $((SUPER_BYTES / 1000000)) MB would be in use.${away:+ Part of that belongs to neither slot. If you do not need it, this takes it out: $away    Then run this again.} Nothing was written."
}
seen() {
 command -v "$FB" > /dev/null || stop "there is no program '$FB' here. Install Android's platform tools, or name yours: FASTBOOT=/path/to/fastboot bash flash.sh"
 list=$("$FB" devices 2> /dev/null | tr -d '\r')
 case "$list" in
 '') stop "fastboot sees no phone. Look at the cable, and on Windows at the driver. The phone has to show fastbootd: in the recovery Reboot > Fastboot, or from Android adb reboot fastboot" ;;
 *permission*) stop "fastboot may not open the phone. On Linux the udev rules for Android phones are missing." ;;
 *$'\n'*) stop "more than one phone is connected. Leave only the one that is meant." ;;
 esac
}
# After a transfer that was cut off, the phone does not answer. If the cable was pulled as well, it answers once more with
# the old error and then never again: hence two questions.
answers() {
 for n in 1 2; do
  "$FB" getvar is-userspace > /dev/null 2>&1 & ask=$!
  for ((t = 0; t < 40; t++)); do kill -0 $ask 2> /dev/null || continue 2; sleep 0.2; done
  kill $ask
  wait $ask 2> /dev/null
  return 1
 done
}
check() {
 seen
 answers || stop "the phone is connected and does not answer. That is so after a transfer that was cut off. $again Nothing was written."
 echo "     | comparing the images with their list, which can take a minute"
 sums SHA256SUMS || stop "an image here is not the one that was packed. Unpack the zip again. Nothing was written."
 [ "$(var is-userspace)" = yes ] || stop "the phone is in the bootloader and not in fastbootd: fastboot reboot fastboot"
 s=$(size super) || stop "the phone does not tell the size of super. $again Nothing was written."
 [ "$s" = "$SUPER_BYTES" ] || stop "this is not an Xperia 1 VII: super has $s bytes. Nothing was written."
 s=$(var product)
 case "$s" in '' | *pdx256* | *XQ-FS*) ;; *) stop "this is not an Xperia 1 VII: the phone calls itself $s. Nothing was written." ;; esac
 S=$(var current-slot)
 case "$S" in a | _a) S=_a ;; b | _b) S=_b ;; *) stop "the phone does not say which slot it runs from. Nothing was written." ;; esac
 unfinished="an update of the installed Android is not finished. Start Android and wait some minutes. Then look at its firmware again: it has to be $FIRMWARE. Nothing was written."
 state=$(var snapshot-update-status)
 case "$state" in
 none) ;;
 '') echo "NOTE | This recovery cannot say whether an update of Android is unfinished. If yours was updated lately, start it and wait some minutes first." ;;
 *) stop "$unfinished" ;;
 esac
 grow=0
 each same
 free
 echo "OK   | the images are complete and fit on slot ${S#_}"
 echo "NOTE | They need Sony's firmware $FIRMWARE (Settings > About phone > Build number). This way cannot look at it."
}
shrink() { [ "$logical" = 0 ] || [ "$(size "$part")" -le "$bytes" ] || resize; }
enlarge() { [ "$logical" = 0 ] || [ "$(size "$part")" -ge "$bytes" ] || resize; }
resize() {
 "$FB" resize-logical-partition "$part" "$bytes" || broken "the phone did not resize $part"
 changed=1
}
put() {
 echo "     | $part"
 changed=1
 "$FB" flash "$part" "$name.img" || broken "writing $part failed"
}
case "${1:-flash}" in
check) check ;;
flash) check
 # fastbootd tells nothing about Sony's firmware. Over another version the phone may not start, so the owner has to say it.
 echo "ASK  | Is that the firmware of this phone? Over another one LineageOS may not start, and what is on the phone now is gone."
 printf '     | Type yes to write, anything else to stop: '
 read -r answer || answer=
 [ "$answer" = yes ] || { echo; stop "you did not type yes. Nothing was written."; }
 trap 'echo; changed=1; broken "you ended it"' INT
 each shrink
 each enlarge
 echo "     | Writing takes some minutes. Leave the cable alone."
 echo "     | Some versions of fastboot say \"Invalid sparse file format\". That is normal: do not stop this."
 each put
 echo "DONE | LineageOS is on slot ${S#_}. Do not start it yet: now the recovery."
 echo "     | TWRP or OrangeFox is on the phone:  fastboot reboot recovery"
 echo "     | Sony's recovery is on the phone:    fastboot flash recovery recovery.img"
 echo "     |   Then force the phone off, pull the cable, and start the recovery with volume down and power."
 echo "     | There, if you want Google apps, install them. If they were installed before, install the same package again:"
 echo "     |   if Android starts once without it, it deletes their data."
 echo "     | Last, and only if anything but this LineageOS was on the phone: Wipe > Format Data. It erases the phone."
 echo "     | To install anything after that, choose Reboot > Recovery first." ;;
*) echo "use: bash flash.sh [check]"; exit 2 ;;
esac
