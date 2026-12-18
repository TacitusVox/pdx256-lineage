#!/usr/bin/env bash
# For an existing trusted Lineage 23.2 source checkout. No repo sync or device I/O.
set -e
if [[ $# != 2 || ( "$1" != --check && "$1" != --build ) ]]; then
    echo "Usage: bash tools/recovery-build.sh --check|--build /path/to/lineage-23.2" >&2
    exit 2
fi
mode=$1
project=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
cd -P -- "$2"
top=$PWD
host_python=$(command -v python3)
export TOP="$top"
unset USE_LEFTOVERS LINEAGE_FIXUP_COMMON_OUT BUILD_VAR_CACHE_READY TARGET_PRODUCT TARGET_BUILD_VARIANT TARGET_RELEASE
unset ANDROID_BUILD_TOP ANDROID_PRODUCT_OUT LINEAGE_BUILD TARGET_BUILD_APPS
for item in build/make/core/envsetup.mk build/make/shell_utils.sh vendor/lineage/build/envsetup.sh \
    device/qcom/sepolicy_vndr/sm8750/SEPolicy.mk hardware/qcom-caf/common/BoardConfigQcom.mk \
    build/envsetup.sh build/soong/soong_ui.bash build/make/core/board_config.mk build/make/core/Makefile \
    vendor/lineage/config/version.mk vendor/lineage/vars/aosp_target_release vendor/lineage/config/common_full_phone.mk \
    bootable/recovery/etc/init.rc device/qcom/sepolicy_vndr/SEPolicy.mk \
    hardware/qcom-caf/bootctrl/aidl/Android.bp vendor/qcom/opensource/healthd-ext/aidl/Android.bp \
    hardware/interfaces/fastboot/aidl/default/Android.bp external/avb/test/data/testkey_rsa4096.pem; do
    [[ -f "$item" ]] || { echo "Missing $item under the checkout" >&2; exit 2; }
done
trap 'echo "Checkout check failed at line $LINENO | $BASH_COMMAND" >&2' ERR
grep -qx 'aosp_target_release=bp4a' vendor/lineage/vars/aosp_target_release || {
    echo 'Unexpected target release. This project was checked against lineage-23.2 bp4a.' >&2
    exit 2
}
grep -Fq 'name: "android.hardware.boot-service.qti.recovery"' hardware/qcom-caf/bootctrl/aidl/Android.bp
grep -Fq 'name: "android.hardware.health-service.qti_recovery"' vendor/qcom/opensource/healthd-ext/aidl/Android.bp
grep -Fq 'name: "android.hardware.fastboot-service.example_recovery"' hardware/interfaces/fastboot/aidl/default/Android.bp
grep -Fq 'import /init.recovery.${ro.hardware}.rc' bootable/recovery/etc/init.rc
grep -Fq 'function _lunch_meat()' build/envsetup.sh
grep -Eq '^PRODUCT_VERSION_MAJOR[[:space:]]*:?=[[:space:]]*23[[:space:]]*$' vendor/lineage/config/version.mk || { echo 'Expected LineageOS 23' >&2; exit 2; }
grep -Eq '^PRODUCT_VERSION_MINOR[[:space:]]*:?=[[:space:]]*2[[:space:]]*$' vendor/lineage/config/version.mk || { echo 'Expected LineageOS 23.2' >&2; exit 2; }
sha256sum --quiet --check - <<'PINS'
3e2b822cf2dcb40ab45cbc42c59a738df9da78cf215ef2abc26ac2f1706e93bd  hardware/qcom-caf/bootctrl/aidl/android.hardware.boot-service.qti.recovery.rc
c13e5e848cc7cc267d02f2c9e1d59aa540dd71bd3b6b303be9e4784ee1edd7f0  vendor/qcom/opensource/healthd-ext/aidl/android.hardware.health-service.qti_recovery.rc
a8a6a6d89d14c941c13aae75d5844004d0952e09de7b9934c8ec4dd4a9141bf1  hardware/interfaces/fastboot/aidl/default/android.hardware.fastboot-service.example_recovery.rc
PINS
grep -Eq '^[[:space:]]*class_start hal[[:space:]]*$' bootable/recovery/etc/init.rc
if grep -Eq '^[[:space:]]*(class_start early_hal|start vendor.boot-qti)[[:space:]]*$' bootable/recovery/etc/init.rc; then
    echo 'Review changed boot control startup.' >&2
    exit 2
fi
for service in recovery adbd fastbootd; do
    grep -Eq "^[[:space:]]*service $service /system/bin/$service([[:space:]]|$)" bootable/recovery/etc/init.rc
done
trap - ERR
tree=device/sony/pdx256
for path in device device/sony "$tree"; do
    [[ ! -L "$path" ]] || { echo "Refusing symlink at $path" >&2; exit 2; }
done
if [[ -e "$tree" || -L "$tree" ]]; then
    diff -qr --exclude=.git "$project/$tree" "$tree" || {
        echo 'Existing device tree differs. Nothing overwritten.' >&2
        exit 2
    }
fi
if [[ "$mode" == --check ]]; then
    echo 'Source prerequisites found. No files copied or targets built.'
    exit 0
fi
# Soong must see the relative spelling. envsetup exports an absolute PRODUCT_OUT.
unset OUT_DIR_COMMON_BASE
export OUT_DIR=out-pdx256
[[ ! -L "$OUT_DIR" && ( ! -e "$OUT_DIR" || -d "$OUT_DIR" ) ]] || {
    echo 'Refusing a linked or non-directory Android output.' >&2
    exit 2
}
pdx_out_rel=$OUT_DIR
pdx_expected_out="$top/$pdx_out_rel/target/product/pdx256"
jobs=${PDX_JOBS:-4}
[[ "$jobs" =~ ^[1-9][0-9]?$ ]] || { echo 'PDX_JOBS must be 1 to 99' >&2; exit 2; }
if [[ ! -e "$tree" ]]; then
    python3 -I -c 'import sys, shutil; shutil.copytree(sys.argv[1],sys.argv[2])' "$project/$tree" "$tree"
fi
# The QTI GPT helper directly requests generated_kernel_headers. Soong's cc
# mutator and the lineageVarsPlugin Make export both need the same tar path.
pdx_headers=$("$host_python" -IB "$project/tools/recovery_uapi.py" "$pdx_out_rel")
[[ -s "$pdx_headers" ]] || { echo 'Missing local ARM64 header archive' >&2; exit 2; }
unset INLINE_KERNEL_BUILDING
export TARGET_PREBUILT_KERNEL_HEADERS="$pdx_headers"
# Android shell functions expect to handle nonzero intermediate results.
set +e
source build/envsetup.sh || { echo 'envsetup failed' >&2; exit 1; }
# Reproduce the target identity normally set by Lineage check_product.
export LINEAGE_BUILD=pdx256 SKIP_KERNEL_BUILD=true
# Use the pinned branch's environment setup directly to avoid roomservice sync.
_lunch_meat lineage_pdx256 bp4a userdebug || { echo 'Product selection failed' >&2; exit 1; }
[[ "$TARGET_PRODUCT" == lineage_pdx256 && "$LINEAGE_BUILD" == pdx256 ]] || { echo 'Wrong Lineage product' >&2; exit 1; }
[[ "$(_get_build_var_cached TARGET_DEVICE)" == pdx256 ]] || { echo "Unexpected TARGET_DEVICE" >&2; exit 1; }
[[ "$(_get_build_var_cached BUILDING_RECOVERY_IMAGE)" == true ]] || { echo "Unexpected BUILDING_RECOVERY_IMAGE" >&2; exit 1; }
[[ "$(_get_build_var_cached BOARD_EXCLUDE_KERNEL_FROM_RECOVERY_IMAGE)" == true ]] || { echo "Unexpected BOARD_EXCLUDE_KERNEL_FROM_RECOVERY_IMAGE" >&2; exit 1; }
# Query the value Lineage exports to its generator, not just our shell variable.
pdx_export=$(_get_build_var_cached SOONG_CONFIG_lineageVarsPlugin_TARGET_PREBUILT_KERNEL_HEADERS)
if [[ "$pdx_export" != "$pdx_headers" || "$TARGET_PREBUILT_KERNEL_HEADERS" != "$pdx_headers" ]]; then
    echo "Unexpected Lineage header export. Check vendor/lineage/config/BoardConfigSoong.mk." >&2
    exit 2
fi
export TARGET_PREBUILT_KERNEL_HEADERS="$pdx_headers"
echo "Recovery headers | prebuilt_kernel_headers selected for QTI boot control"
out=$ANDROID_PRODUCT_OUT
[[ -n "$out" ]] || { echo 'Missing ANDROID_PRODUCT_OUT' >&2; exit 1; }
if [[ "$OUT_DIR" != "$pdx_out_rel" || "$out" != "$pdx_expected_out" ]]; then
    echo "Unexpected output after product selection | OUT_DIR=$OUT_DIR | actual=$out | expected=$pdx_expected_out" >&2
    exit 1
fi
build/soong/soong_ui.bash --make-mode -j"$jobs" recoveryimage || exit 1
cd "$top" || exit 1
[[ -s "$out/recovery.img" ]] || { echo 'No recovery.img after Soong returned success' >&2; exit 1; }
echo "Compiled local candidate at $out/recovery.img"
echo "Experimental output only. Image comparison and boot validation are separate. Do not flash."
