# Why LineageOS did not start at first

In December 2026 the first builds restarted the phone again and again. There were two causes, one
behind the other. Neither was the kernel, the modem or the encrypted data. Both can come back in
anybody's build that puts LineageOS on Sony's `vendor`, so here they are, with their repairs.

## 1. Rules were cut out of the security policy

**What it looks like.** Sony's logo for a few seconds, then dark, then the logo again. The kernel
starts, and about one second later Android's `init` stops with `Failed to initialize property area`
and restarts the phone.

**Why.** LineageOS and Sony's vendor side each bring a part of the SELinux policy. The step that joined
them compiled the result with neverallow checking switched on. That fails with any LineageOS on this
vendor side: Android 16 has system properties that Android 15's vendor policy counts as its own, and
such a mixture breaks some of the neverallow rules. Instead of stopping, the step shortened or removed
36 allow rules until the compile passed. With them went the right of `init` to set up two of its 529
property areas, `virtual_face_prop` and `virtual_fingerprint_prop`.

**The repair.** Never edit the policy to make it pass. Neverallow rules test the source of one Android
version. They are not part of the policy that the phone uses, and Android itself switches the check off
for this case: `init` calls `secilc -m -M true -G -N`, and `-N` means "no neverallow check"
(`system/core/init/selinux.cpp`). Compile the unchanged files with the same options and put the result
into `odm`, or leave the compiled file out and let `init` do it on the phone.

**The package of 23 December 2026 and the LineageOS zip have this repair in the compiled file only.** The text
files behind it, `*.cil` in `system`, `system_ext`, `vendor` and `odm`, are still the shortened ones in both. That does no harm
while `init` uses the compiled file. It compiles the text files itself as soon as the policy of `system`,
`system_ext` or `product` is another one, and then the phone can restart again and again as before. So do
not mix partitions of these two with your own. Take `vendor` and `odm` from Sony's firmware.

**Check your images before you write them.** [policy_gate.py](../tools/policy_gate.py) finds out which
policy `init` will use, and whether it may set up every property area with it:

```sh
for p in system system_ext product vendor odm; do
    mkdir -p partitions/$p/etc
    debugfs -R "rdump /etc/selinux partitions/$p/etc" ${p}_b.img
done
python3 -I tools/policy_gate.py partitions
```

It needs `secilc` and `libsepol` 3.8 or later, because older ones cannot read a policy of Android 16.
Ubuntu 24.04 has 3.5. The Android tree has the source of newer ones: `m secilc libsepol` should build them
into `out/host/linux-x86` (not tried here). Name the two files with `--secilc` and `--libsepol`.

## 2. One permission was missing from a list

**What it looks like.** The LineageOS animation runs without end. `adb logcat -b crash` shows the same
error every few seconds:

```
java.lang.IllegalStateException: Signature|privileged permissions not in privileged permission allowlist:
{com.qualcomm.qti.telephonyservice (/system_ext/app/QtiTelephonyService): android.permission.MODIFY_AUDIO_ROUTING}
```

**Why.** `QtiTelephonyService` comes from Sony's firmware and is installed as an ordinary app. In that build
it still had the signature of an earlier test build, not the platform key of its own. Android then treats
it as a privileged app, most likely because it shares its user id with one. Every such permission of a
privileged app must be on a list, and LineageOS sets `ro.control_privapp_permissions=enforce`: if one is
missing, the system stops at every start. The build in which calls were tried first did not show this,
because there the app was signed with the key of the platform.

**The repair.** Sign the app with the platform key of your build: `certificate: "platform"` in its
`Android.bp`, in place of `preprocessed: true`.

The first try was only an entry in the list, in a file in `system_ext/etc/permissions`:

```xml
<privapp-permissions package="com.qualcomm.qti.telephonyservice">
    <permission name="android.permission.MODIFY_AUDIO_ROUTING"/>
</privapp-permissions>
```

That was not enough. LineageOS started with it, but after the data had been formatted the app crashed again
and again, because the security policy gives it its role only with the right signature. The platform key
ended that. The package of 23 December 2026 has both, the key and the entry.

## After that

LineageOS started on 22 December 2026, first with the data of Sony's Android and the next day with
freshly formatted data.

**Format the data when you change from Sony's Android to LineageOS.** With Sony's data the phone started,
but no app reached the network, and Google Play services that came with the data stopped the Bluetooth
settings. Both were gone after formatting. Going back is no better: after LineageOS had used the data,
Sony's Android did not start any more on the test phone.
