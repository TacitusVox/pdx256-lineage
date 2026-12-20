# SPDX-License-Identifier: Apache-2.0
# Optional private product integration. See README.md for prerequisites.
# The base guest intentionally never inherits this fragment.
ifeq ($(wildcard vendor/pdx256_private_r45/radio-private.mk),)
$(error Provide the matching private IMS and QtiTelephonyService modules first)
endif
$(call inherit-product, vendor/pdx256_private_r45/radio-private.mk)

PRODUCT_PACKAGES += \
    Pdx256ImsMmTelOverlay \
    Pdx256VoLteFrameworkOverlay \
    qtiaudiohalvendorextn \
    libaudiohalvendorextn

# This RRO replaces an entire XML resource. Opt in only after reviewing the
# compiled CarrierConfig, including other overlays and carrier-specific rules.
ifeq ($(PDX256_EMPTY_VENDOR_CARRIER_CONFIG_VERIFIED),true)
PRODUCT_PACKAGES += Pdx256VoLteCarrierOverlay
endif

PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.telephony.default_network=26 \
    ro.audio.ihaladaptervendorextension_enabled=true
