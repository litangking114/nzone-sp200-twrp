#
# Copyright (C) 2026 The Android Open Source Project
#
LOCAL_PATH := $(call my-dir)

ifeq ($(TARGET_DEVICE),huawei_mt6853)
include $(call all-subdir-makefiles,$(LOCAL_PATH))
endif
