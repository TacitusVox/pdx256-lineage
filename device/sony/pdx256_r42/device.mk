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

# R4.5 private IMS Java prerequisites.
PRODUCT_PACKAGES += pdx256_ims45_qti_telephony_hidl_wrapper \
    pdx256_ims45_qti_telephony_hidl_wrapper_xml \
    pdx256_ims45_qti_telephony_utils \
    pdx256_ims45_qti_telephony_utils_xml \
    pdx256_ims45_ims_ext_common \
    pdx256_ims45_ims_ext_common_xml
