# SPDX-License-Identifier: Apache-2.0
$(call inherit-product, $(SRC_TARGET_DIR)/product/virtual_ab_ota/launch_with_vendor_ramdisk.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/emulated_storage.mk)

BOARD_SHIPPING_API_LEVEL := 202404
PRODUCT_SHIPPING_API_LEVEL := 35
PRODUCT_USE_DYNAMIC_PARTITIONS := true
PRODUCT_AAPT_CONFIG := normal
PRODUCT_AAPT_PREF_CONFIG := xxhdpi

# Android 15 launch with GKI 6.6. The branch cannot derive this flag when
# no boot image is generated. Check the stock kernel separately after build.
PRODUCT_ENABLE_UFFD_GC := true

# Java libraries of Qualcomm's telephony, from Sony's firmware. See vendor/pdx256_private_r45.
PRODUCT_PACKAGES += pdx256_ims45_qti_telephony_hidl_wrapper \
    pdx256_ims45_qti_telephony_hidl_wrapper_xml \
    pdx256_ims45_qti_telephony_utils \
    pdx256_ims45_qti_telephony_utils_xml \
    pdx256_ims45_ims_ext_common \
    pdx256_ims45_ims_ext_common_xml

# Start file and key map of this phone. The build finds product.prop beside this file by itself.
PRODUCT_COPY_FILES += \
    device/sony/pdx256_r42/init/pdx256.rc:$(TARGET_COPY_OUT_PRODUCT)/etc/init/pdx256.rc \
    device/sony/pdx256_r42/keylayout/gpio-keys.kl:$(TARGET_COPY_OUT_PRODUCT)/usr/keylayout/gpio-keys.kl
