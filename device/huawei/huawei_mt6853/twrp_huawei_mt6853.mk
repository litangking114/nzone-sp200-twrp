#
# TWRP product for huawei_mt6853 (NZONE S7 Pro / SP200-M / COCO-AN00)
#
$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)

$(call inherit-product, vendor/twrp/config/common.mk)
$(call inherit-product, device/huawei/huawei_mt6853/device.mk)

PRODUCT_DEVICE := huawei_mt6853
PRODUCT_NAME := twrp_huawei_mt6853
PRODUCT_BRAND := Huawei
PRODUCT_MODEL := SP200
PRODUCT_MANUFACTURER := HUAWEI

PRODUCT_GMS_CLIENTID_BASE := android-huawei

PRODUCT_BUILD_PROP_OVERRIDES += \
    PRIVATE_BUILD_DESC="SP200-user 10 QP1A.190711.020 eng.root.20220510.192706 dev-keys"

BUILD_FINGERPRINT := Huawei/COCO-AN00/COCO-AN00:10/QP1A.190711.020/root202205101935:user/dev-keys
