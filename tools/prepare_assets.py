#!/usr/bin/env python3
"""Copy the stock pieces needed by repack_twrp.py into TWRP/assets/stock.

Sources:
  TWRP/work/stock_recovery_ramdisk/      (already extracted stock ramdisk)
  TWRP/work/stock_recovery_kernel.bin    (stock recovery Image.gz)
  TWRP/work/recovery_vendor.cpio         (merged vendor cpio, for size estimate)
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys

from bootimg_tools import sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
TWRP_DIR = os.path.dirname(HERE)
NZONE_DIR = os.path.dirname(TWRP_DIR)

STOCK_RAMDISK_DIR = os.path.join(TWRP_DIR, "work", "stock_recovery_ramdisk")
STOCK_KERNEL = os.path.join(TWRP_DIR, "work", "stock_recovery_kernel.bin")
STOCK_VENDOR_CPIO = os.path.join(TWRP_DIR, "work", "recovery_vendor.cpio")
STOCK_RAMDISK_IMAGE = os.path.join(
    NZONE_DIR,
    "ROM",
    "baseline-2026-09-02",
    "2026-09-02_COCO-AN00_11.0.1.170_rooted-baseline",
    "01-boot-chain",
    "recovery_ramdisk-current.img",
)
if not os.path.exists(STOCK_RAMDISK_IMAGE):
    _c = sorted(glob.glob(os.path.join(NZONE_DIR, "ROM", "baseline-*", "*", "01-boot-chain", "recovery_ramdisk-current.img")))
    if _c:
        STOCK_RAMDISK_IMAGE = _c[-1]
ASSETS_DIR = os.path.join(TWRP_DIR, "assets", "stock")
DEVICE_DIR = os.path.join(TWRP_DIR, "device", "huawei", "huawei_mt6853")
PREBUILT_KERNEL = os.path.join(DEVICE_DIR, "prebuilt", "kernel")

FILES = [
    "sepolicy",
    "plat_file_contexts",
    "plat_property_contexts",
    "plat_service_contexts",
    "plat_seapp_contexts",
    "plat_hwservice_contexts",
    "vendor_file_contexts",
    "vendor_property_contexts",
    "vendor_seapp_contexts",
    "vendor_hwservice_contexts",
    "vndservice_contexts",
    "prop.default",
]

BINARIES = [
    ("sbin/mkfs.f2fs", "mkfs.f2fs"),
    ("sbin/fsck.f2fs_s", "fsck.f2fs_s"),
    ("sbin/resizf2fs", "resizf2fs"),
]


def copy(src: str, dst: str) -> None:
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    print(f"  {os.path.relpath(src, NZONE_DIR)} -> {os.path.relpath(dst, NZONE_DIR)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock-ramdisk-dir", default=STOCK_RAMDISK_DIR)
    ap.add_argument("--stock-kernel", default=STOCK_KERNEL)
    ap.add_argument("--assets-dir", default=ASSETS_DIR)
    ap.add_argument("--device-dir", default=DEVICE_DIR)
    args = ap.parse_args()

    if not os.path.isdir(args.stock_ramdisk_dir):
        print(f"stock ramdisk dir not found: {args.stock_ramdisk_dir}", file=sys.stderr)
        print("run the extraction step first (see BUILD.md)", file=sys.stderr)
        return 2

    os.makedirs(args.assets_dir, exist_ok=True)
    print("copying policy/contexts/props:")
    for name in FILES:
        copy(os.path.join(args.stock_ramdisk_dir, name), os.path.join(args.assets_dir, name))

    print("copying static f2fs tools:")
    for src_rel, dst_name in BINARIES:
        copy(os.path.join(args.stock_ramdisk_dir, src_rel), os.path.join(args.assets_dir, dst_name))

    print("extracting 2048-byte stock recovery_ramdisk header for CI:")
    if os.path.exists(STOCK_RAMDISK_IMAGE):
        header = open(STOCK_RAMDISK_IMAGE, "rb").read(2048)
        if len(header) == 2048:
            with open(os.path.join(args.assets_dir, "recovery_ramdisk_header.bin"), "wb") as fh:
                fh.write(header)
            print(f"  wrote recovery_ramdisk_header.bin ({len(header)} B) from {STOCK_RAMDISK_IMAGE}")
        else:
            print("  WARN: stock image shorter than 2048 bytes")
    else:
        print("  WARN: stock recovery_ramdisk image not found; header not regenerated")

    print("copying stock recovery kernel (build-only; repack drops it):")
    prebuilt = os.path.join(args.device_dir, "prebuilt", "kernel")
    copy(args.stock_kernel, prebuilt)

    manifest = os.path.join(args.assets_dir, "MANIFEST.txt")
    with open(manifest, "w", encoding="utf-8") as fh:
        fh.write("Stock assets for NZONE S7 Pro TWRP repack\n")
        fh.write(f"generated: {__import__('datetime').datetime.now().isoformat(timespec='seconds')}\n\n")
        for name in sorted(os.listdir(args.assets_dir)):
            path = os.path.join(args.assets_dir, name)
            if os.path.isfile(path):
                fh.write(f"{sha256_file(path)}  {os.path.getsize(path):>10}  {name}\n")
        fh.write(f"\nkernel: {sha256_file(prebuilt)}  {os.path.getsize(prebuilt)}\n")
        if os.path.exists(STOCK_VENDOR_CPIO):
            fh.write(
                f"vendor_cpio: {sha256_file(STOCK_VENDOR_CPIO)}  "
                f"{os.path.getsize(STOCK_VENDOR_CPIO)}\n"
            )
    print(f"\nwrote {os.path.relpath(manifest, NZONE_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
