# SPDX-License-Identifier: Apache-2.0
# XQ-FS72 71.1.A.2.265, Android 16 framework partitions.
TARGET_ARCH := arm64
TARGET_ARCH_VARIANT := armv8-2a-dotprod
TARGET_CPU_ABI := arm64-v8a
TARGET_CPU_VARIANT := generic
TARGET_CPU_VARIANT_RUNTIME := oryon
TARGET_BOARD_PLATFORM := sun
TARGET_BOOTLOADER_BOARD_NAME := sun
BOARD_USES_QCOM_HARDWARE := true
# The full phone product feeds these dimensions to the Lineage boot animation.
TARGET_SCREEN_WIDTH := 1080
TARGET_SCREEN_HEIGHT := 2340
TARGET_SCREEN_DENSITY := 400
TARGET_NO_BOOTLOADER := true

# The boot chain belongs to the reference firmware. Omit boot sizes because
# Soong fsgen also uses them to infer boot and init_boot generation.
TARGET_NO_KERNEL := true
TARGET_KERNEL_VERSION := 6.6
BOARD_USES_GENERIC_KERNEL_IMAGE := true
BOARD_BOOT_HEADER_VERSION := 4
BOARD_INIT_BOOT_HEADER_VERSION := 4
BOARD_KERNEL_PAGESIZE := 4096
TARGET_USERIMAGES_USE_EXT4 := true
TARGET_USERIMAGES_USE_F2FS := true
BOARD_USES_METADATA_PARTITION := true
AB_OTA_UPDATER := true

# Both slots share this physical virtual A/B group limit. No super build.
BOARD_SUPER_PARTITION_SIZE := 19327352832
BOARD_SUPER_PARTITION_GROUPS := somc_dynamic_partitions
BOARD_SOMC_DYNAMIC_PARTITIONS_SIZE := 19323158528
BOARD_SOMC_DYNAMIC_PARTITIONS_PARTITION_LIST := odm product system system_dlkm system_ext vendor vendor_dlkm
BOARD_SYSTEMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_PRODUCTIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_SYSTEM_EXTIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_ODMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_VENDORIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_VENDOR_DLKMIMAGE_FILE_SYSTEM_TYPE := ext4
BOARD_SYSTEM_DLKMIMAGE_FILE_SYSTEM_TYPE := ext4
TARGET_COPY_OUT_ODM := odm
TARGET_COPY_OUT_PRODUCT := product
TARGET_COPY_OUT_SYSTEM_EXT := system_ext
TARGET_COPY_OUT_VENDOR := vendor
TARGET_COPY_OUT_SYSTEM_DLKM := system_dlkm
TARGET_COPY_OUT_VENDOR_DLKM := vendor_dlkm

# Leave room for a Google apps package. "false" comes first, because with virtual A/B the included file would
# otherwise choose 1.19 GB for product. The super partition of this phone has space for its 1.96 GB.
BOARD_PRODUCTIMAGE_MINIMAL_PARTITION_RESERVED_SIZE := false
-include vendor/lineage/config/BoardConfigReservedSize.mk

# Require the normal filesystem hash trees. No top-level signing or OTA.
# Never add --set_hashtree_disabled_flag or --set_verification_disabled_flag to BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS,
# as the trees of other Sony phones do. This bootloader refuses such a vbmeta ("Your device is corrupt") and
# marks the slot as unable to start.
BOARD_AVB_ENABLE := true
VENDOR_SECURITY_PATCH := 2026-09-01

# Framework-side contracts only. Stock device manifests are checked separately.
DEVICE_FRAMEWORK_COMPATIBILITY_MATRIX_FILE += \
    hardware/qcom-caf/common/vendor_framework_compatibility_matrix.xml \
    device/sony/pdx256_r42/framework_matrix.xml

include device/qcom/sepolicy_vndr/SEPolicy.mk

# Xperia 1 VII TW .265 framework compatibility for the retained vendor API.
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += device/sony/pdx256_r42/sepolicy/system_ext/private
