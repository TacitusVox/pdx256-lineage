# SPDX-License-Identifier: Apache-2.0
# Calls and mobile data. See README.md for what has to be there first. The product does not inherit this
# file by itself, because it needs files from Sony's firmware.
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

# With persist.dbg.volte_avail_ovr Android offers calls over LTE whatever the carrier's entry says. LineageOS
# sets it for the Xperia 1 VI too. Its two neighbours, for video and for calls over Wi-Fi, stay out: neither
# works here, and Android would offer them.
PRODUCT_SYSTEM_EXT_PROPERTIES += \
    ro.telephony.default_network=26 \
    ro.audio.ihaladaptervendorextension_enabled=true \
    persist.dbg.volte_avail_ovr=1
