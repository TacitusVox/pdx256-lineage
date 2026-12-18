# SPDX-License-Identifier: Apache-2.0
$(call inherit-product, $(SRC_TARGET_DIR)/product/virtual_ab_ota/launch_with_vendor_ramdisk.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/emulated_storage.mk)

BOARD_SHIPPING_API_LEVEL := 202404
PRODUCT_SHIPPING_API_LEVEL := 35
PRODUCT_USE_DYNAMIC_PARTITIONS := true
PRODUCT_AAPT_CONFIG := normal
PRODUCT_AAPT_PREF_CONFIG := xxhdpi

# The QTI boot and health recovery variants ship in the branch's manifest.
PRODUCT_PACKAGES += \
    android.hardware.boot-service.qti.recovery \
    android.hardware.health-service.qti_recovery \
    android.hardware.fastboot-service.example_recovery \
    fastbootd

# Keep Lineage's generic USB state machine and add only the controller setup.
PRODUCT_COPY_FILES += \
    device/sony/pdx256/init/init.recovery.qcom.rc:$(TARGET_COPY_OUT_RECOVERY)/root/init.recovery.qcom.rc

PRODUCT_VENDOR_PROPERTIES += \
    ro.recovery.usb.vid=18D1 \
    ro.recovery.usb.adb.pid=D001 \
    ro.recovery.usb.fastboot.pid=4EE0

$(call soong_config_set_bool,recovery,target_recovery_uses_qti_drm,true)
