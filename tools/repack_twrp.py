#!/usr/bin/env python3
"""Turn a TWRP recovery.img into a stock-header ramdisk-only image for NZONE.

What it does:
  1. extracts TWRP's recovery ramdisk (v0/v1/v2, gzip/lz4/xz);
  2. patches TWRP init.rc to use configfs (sys.usb.configfs=1);
  3. injects stock SELinux policy/contexts (the kernel cannot be permissive);
  4. injects init.recovery.{mt6853,qcom}.rc, dmnodes.sh, loophack.sh;
  5. installs the stock static f2fs tools as /system/bin/{make_f2fs,fsck.f2fs,resize.f2fs};
  6. installs /system/etc/twrp.fstab + /system/etc/recovery.fstab;
  7. pre-places /linkerconfig/ld.config.txt (init cannot write rootfs files);
  8. writes /prop.default with ro.adb.secure=0 / ro.debuggable=1;
  9. clones the stock recovery_ramdisk v0 header, replaces the payload, pads to 32 MiB;
 10. validates the result and prints merge-size estimates for LK's ramdisk_merge.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import stat
import sys
import time

from bootimg_tools import (
    Ramdisk,
    build_ramdisk_only_image,
    compress_ramdisk_gzip,
    decompress_ramdisk,
    extract_ramdisk_blob,
    parse_boot_header,
    read_cpio,
    read_file,
    sha256_file,
    write_file,
)

HERE = os.path.dirname(os.path.abspath(__file__))
TWRP_DIR = os.path.dirname(HERE)
NZONE_DIR = os.path.dirname(TWRP_DIR)
DEVICE_DIR = os.path.join(TWRP_DIR, "device", "huawei", "huawei_mt6853")
DEFAULT_ASSETS = os.path.join(TWRP_DIR, "assets", "stock")
DEFAULT_DEVICE_ROOT = os.path.join(DEVICE_DIR, "recovery", "root")
DEFAULT_FSTAB = os.path.join(DEVICE_DIR, "recovery.fstab")
DEFAULT_OUT = os.path.join(TWRP_DIR, "out", "twrp_recovery_ramdisk.img")
DEFAULT_VENDOR_CPIO = os.path.join(TWRP_DIR, "work", "recovery_vendor.cpio")
DEFAULT_STOCK_IMAGE = os.path.join(
    NZONE_DIR,
    "ROM",
    "baseline-2026-09-02",
    "2026-09-02_COCO-AN00_11.0.1.170_rooted-baseline",
    "01-boot-chain",
    "recovery_ramdisk-current.img",
)
if not os.path.exists(DEFAULT_STOCK_IMAGE):
    _candidates = sorted(
        glob.glob(os.path.join(NZONE_DIR, "ROM", "baseline-*", "*", "01-boot-chain", "recovery_ramdisk-current.img"))
    )
    if _candidates:
        DEFAULT_STOCK_IMAGE = _candidates[-1]
    else:
        DEFAULT_STOCK_IMAGE = ""
DEFAULT_STOCK_HEADER = os.path.join(TWRP_DIR, "assets", "stock", "recovery_ramdisk_header.bin")

POLICY_FILES = [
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
]

MERGE_LIMIT = 96_746_240  # stock recovery_ramdisk cpio + recovery_vendor cpio
F2FS_TOOLS = [
    # TWRP prefers /system/bin/mkfs.f2fs and calls it as "mkfs.f2fs <dev> <sectors>";
    # provide both names so it never falls back to the "-g android" make_f2fs wrapper.
    ("mkfs.f2fs", "mkfs.f2fs"),
    ("mkfs.f2fs", "make_f2fs"),
    ("fsck.f2fs_s", "fsck.f2fs"),
    ("resizf2fs", "resize.f2fs"),
]


def resolve_entry(rd: Ramdisk, name: str, depth: int = 0):
    """Return (real_path, content) following a cpio symlink once/recursively."""
    if depth > 8:
        return None
    e = rd.get(name)
    if e is None:
        return None
    if e.is_symlink:
        target = e.data.decode("utf-8", "replace")
        if target.startswith("/"):
            target = target[1:]
        else:
            target = os.path.normpath(os.path.join(os.path.dirname(name), target)).replace("\\", "/")
        return resolve_entry(rd, target, depth + 1)
    return name, e.data


def find_init_rc(rd: Ramdisk):
    """TWRP 11 installs init.rc either at /init.rc or /system/etc/init/hw/init.rc."""
    for name in ("init.rc", "system/etc/init/hw/init.rc"):
        found = resolve_entry(rd, name)
        if found is not None:
            return found
    return None


def patch_init_rc(rd: Ramdisk) -> str:
    found = find_init_rc(rd)
    if found is None:
        raise SystemExit("TWRP ramdisk has no init.rc (root or system/etc/init/hw)")
    name, data = found
    text = data.decode("utf-8", "replace")
    new, n = re.subn(r"(setprop\s+sys\.usb\.configfs\s+)0\b", r"\g<1>1", text)
    if n == 0:
        print(f"  WARN: no 'setprop sys.usb.configfs 0' in {name}")
    else:
        print(f"  patched {name}: sys.usb.configfs 0 -> 1 ({n}x)")
    rd.set_file(name, new.encode("utf-8"), mode=0o750)
    if name != "init.rc":
        # Cover the case where the bootloader sets ro.boot.init_rc=/init.rc.
        if rd.get("init.rc") is None:
            rd.set_symlink("init.rc", "/" + name)
            print("  + /init.rc -> /" + name)
    return name


def patch_prop_default(rd: Ramdisk) -> None:
    found = resolve_entry(rd, "prop.default")
    if found is None:
        found = resolve_entry(rd, "default.prop")
    if found is None:
        name, text = "prop.default", ""
        print("  WARN: no prop.default/default.prop; creating one")
    else:
        name, data = found
        text = data.decode("utf-8", "replace")
    keep = []
    for line in text.splitlines():
        if re.match(r"\s*(ro\.adb\.secure|ro\.debuggable|ro\.secure)\s*=", line):
            continue
        keep.append(line)
    keep += ["ro.adb.secure=0", "ro.debuggable=1", "ro.secure=0"]
    body = ("\n".join(keep).rstrip("\n") + "\n").encode()

    # Android init always reads /prop.default; keep the canonical name even if
    # TWRP shipped the values in a real /default.prop file.
    rd.set_file("prop.default", body, mode=0o644)
    dp = rd.get("default.prop")
    if dp is not None and not dp.is_symlink and dp.name != "prop.default":
        rd.set_file("default.prop", body, mode=0o644)
    print(f"  + /prop.default (ro.adb.secure=0, ro.debuggable=1)")


def relocate_recovery_binary(rd: Ramdisk) -> None:
    """Move TWRP's recovery binary from /system/bin to /sbin.

    Stock recovery policy has the recovery domain's only file entrypoint as
    ``rootfs``; a binary under /system is labeled system_file and setexeccon()
    would be rejected.  /sbin is rootfs, exactly like the stock recovery binary.
    Also patch init.recovery.service.rc to the new path.
    """
    found = resolve_entry(rd, "system/bin/recovery")
    if found is None:
        raise SystemExit("TWRP ramdisk has no /system/bin/recovery")
    name, data = found
    mode = (rd.require(name).mode & 0o777) | 0o500  # ensure owner read+exec even on Windows-built ramdisks
    rd.remove("system/bin/recovery")
    rd.set_file("sbin/recovery", data, mode=mode)
    print(f"  moved /{name} -> /sbin/recovery (mode {oct(mode)})")

    svc = resolve_entry(rd, "init.recovery.service.rc")
    if svc is None:
        rd.set_file(
            "init.recovery.service.rc",
            (
                "on boot\n\n"
                "service recovery /sbin/recovery\n"
                "    socket recovery stream 422 system system\n"
                "    seclabel u:r:recovery:s0\n"
            ).encode(),
            mode=0o644,
        )
        print("  + /init.recovery.service.rc (created)")
    else:
        svc_name, svc_data = svc
        text = svc_data.decode("utf-8", "replace")
        if "/system/bin/recovery" in text:
            text = text.replace("/system/bin/recovery", "/sbin/recovery")
            rd.set_file(svc_name, text.encode(), mode=0o644)
            print("  patched init.recovery.service.rc -> /sbin/recovery")
        else:
            print("  WARN: init.recovery.service.rc does not reference /system/bin/recovery")


def inject_device_root(rd: Ramdisk, root: str) -> None:
    for name, dst, mode in [
        ("init.recovery.mt6853.rc", "init.recovery.mt6853.rc", 0o644),
        ("init.recovery.qcom.rc", "init.recovery.qcom.rc", 0o644),
        ("sbin/dmnodes.sh", "sbin/dmnodes.sh", 0o755),
        ("sbin/loophack.sh", "sbin/loophack.sh", 0o755),
    ]:
        src = os.path.join(root, name)
        if not os.path.exists(src):
            raise SystemExit(f"missing device file: {src}")
        data = read_file(src)
        if dst.endswith((".sh", ".rc")):
            data = data.replace(b"\r\n", b"\n")
        rd.set_file(dst, data, mode=mode)
        print(f"  + {dst}")


def inject_policy(rd: Ramdisk, assets: str) -> None:
    for name in POLICY_FILES:
        src = os.path.join(assets, name)
        if not os.path.exists(src):
            print(f"  WARN: missing asset {name}")
            continue
        rd.set_file(name, read_file(src), mode=0o644)
    print(f"  + /sepolicy + {len(POLICY_FILES) - 1} context files (stock)")


def inject_property_contexts(rd: Ramdisk) -> None:
    """Let recovery set TWRP's own props (twrp.* / ro.twrp.*).

    Stock policy only grants recovery write access to recovery_prop, not
    default_prop.  Without this, TWRP's crash_counter etc. are denied.
    """
    found = resolve_entry(rd, "plat_property_contexts")
    if found is None:
        print("  WARN: no plat_property_contexts; skip twrp.* property contexts")
        return
    name, data = found
    text = data.decode("utf-8", "replace").rstrip("\n")
    extra = "\ntwrp. u:object_r:recovery_prop:s0\nro.twrp. u:object_r:recovery_prop:s0\n"
    if "twrp." not in text:
        rd.set_file(name, (text + extra).encode(), mode=0o644)
        print("  + twrp.* -> recovery_prop in plat_property_contexts")


def inject_fstab(rd: Ramdisk, fstab: str) -> None:
    data = read_file(fstab).replace(b"\r\n", b"\n")
    rd.set_file("system/etc/twrp.fstab", data, mode=0o644)
    rd.set_file("system/etc/recovery.fstab", data, mode=0o644)
    # Usually /etc is a symlink to /system/etc created by TWRP init.  If this
    # particular ramdisk ships a real /etc directory, put the files there too.
    etc = rd.get("etc")
    if etc is not None and etc.is_dir:
        rd.set_file("etc/twrp.fstab", data, mode=0o644)
        rd.set_file("etc/recovery.fstab", data, mode=0o644)
        print("  + /system/etc/twrp.fstab + /etc/twrp.fstab (real /etc dir)")
    else:
        print("  + /system/etc/twrp.fstab (+ recovery.fstab fallback)")


def preplace_ld_config(rd: Ramdisk) -> None:
    found = resolve_entry(rd, "system/etc/ld.config.txt")
    if found is None:
        print("  WARN: TWRP ramdisk has no /system/etc/ld.config.txt; skip pre-place")
        return
    _, data = found
    rd.ensure_dir("linkerconfig")
    rd.set_file("linkerconfig/ld.config.txt", data, mode=0o444)
    print("  + /linkerconfig/ld.config.txt")


def inject_f2fs_tools(rd: Ramdisk, assets: str) -> None:
    for src_name, dst_name in F2FS_TOOLS:
        src = os.path.join(assets, src_name)
        if not os.path.exists(src):
            print(f"  WARN: missing f2fs asset {src_name}")
            continue
        rd.set_file(f"system/bin/{dst_name}", read_file(src), mode=0o755)
    print("  + /system/bin/{mkfs.f2fs,make_f2fs,fsck.f2fs,resize.f2fs} (stock static)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--twrp-image", required=True, help="TWRP recovery.img built from source")
    ap.add_argument("--stock-image", default=DEFAULT_STOCK_IMAGE, help="stock recovery_ramdisk image (uses its first 2048-byte header)")
    ap.add_argument("--stock-header", default=DEFAULT_STOCK_HEADER, help="2048-byte v0 header fallback for CI")
    ap.add_argument("--assets-dir", default=DEFAULT_ASSETS)
    ap.add_argument("--device-root", default=DEFAULT_DEVICE_ROOT)
    ap.add_argument("--fstab", default=DEFAULT_FSTAB)
    ap.add_argument("--vendor-cpio", default=DEFAULT_VENDOR_CPIO)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--partition-size", type=int, default=33_554_432)
    ap.add_argument("--gzip-level", type=int, default=9)
    ap.add_argument("--skip-validate", action="store_true")
    args = ap.parse_args()

    for p in (args.twrp_image, args.fstab):
        if not os.path.exists(p):
            raise SystemExit(f"missing input: {p}")
    if not os.path.isdir(args.assets_dir):
        raise SystemExit(f"missing assets dir: {args.assets_dir}")
    if not os.path.isdir(args.device_root):
        raise SystemExit(f"missing device root: {args.device_root}")

    print(f"[1/8] reading TWRP image: {args.twrp_image}")
    twrp_image = read_file(args.twrp_image)
    hdr = parse_boot_header(twrp_image)
    print(
        f"      header v{hdr['header_version']} page={hdr['page_size']} "
        f"kernel={hdr['kernel_size']} ramdisk={hdr['ramdisk_size']}"
    )
    blob = extract_ramdisk_blob(twrp_image)
    cpio_data, compression = decompress_ramdisk(blob)
    print(f"      ramdisk compression={compression}, cpio={len(cpio_data):,} bytes")
    rd = Ramdisk(read_cpio(cpio_data))

    print("[2/8] patching init.rc + prop.default")
    patch_init_rc(rd)
    patch_prop_default(rd)

    print("[3/8] relocating recovery binary + injecting device root files")
    relocate_recovery_binary(rd)
    inject_device_root(rd, args.device_root)

    print("[4/8] injecting stock SELinux policy/contexts")
    inject_policy(rd, args.assets_dir)
    inject_property_contexts(rd)

    print("[5/8] injecting fstab + ld.config + f2fs tools")
    inject_fstab(rd, args.fstab)
    preplace_ld_config(rd)
    inject_f2fs_tools(rd, args.assets_dir)

    # Keep /vendor as an empty directory; LK's ramdisk_merge fills it from
    # recovery_vendor.  Never mount the recovery_vendor partition here.
    rd.ensure_dir("vendor")
    rd.ensure_dir("sbin")
    rd.ensure_dir("system/bin")

    print("[6/8] packing ramdisk")
    new_cpio = rd.to_bytes()
    gz = compress_ramdisk_gzip(new_cpio, args.gzip_level)
    print(f"      cpio={len(new_cpio):,} gzip={len(gz):,} ({len(gz)/len(new_cpio)*100:.1f}%)")
    if len(gz) > args.partition_size - 2048:
        raise SystemExit(
            f"gzip ramdisk too large for partition: {len(gz):,} > {args.partition_size - 2048:,}\n"
            "trim TW_EXTRA_LANGUAGES/theme or remove unused files"
        )

    print("[7/8] cloning stock v0 header and building image")
    if args.stock_image and os.path.exists(args.stock_image):
        stock = read_file(args.stock_image)
        stock_header = stock[:2048]
        header_source = args.stock_image
    elif os.path.exists(args.stock_header):
        stock_header = read_file(args.stock_header)[:2048]
        header_source = args.stock_header
    else:
        raise SystemExit(
            "no stock image or 2048-byte header found; pass --stock-image or --stock-header"
        )
    shdr = parse_boot_header(stock_header)
    print(
        f"      header source: {header_source}\n"
        f"      stock header v{shdr['header_version']} page={shdr['page_size']} "
        f"kernel={shdr['kernel_size']} ramdisk={shdr['ramdisk_size']} "
        f"cmdline={shdr['cmdline'][:48]!r}..."
    )
    image = build_ramdisk_only_image(stock_header, gz, args.partition_size)
    write_file(args.out, image)
    print(f"      wrote {args.out} ({len(image):,} bytes)")

    vendor_size = os.path.getsize(args.vendor_cpio) if os.path.exists(args.vendor_cpio) else 0
    merge_size = len(new_cpio) + vendor_size
    print("[8/8] validation / merge budget")
    print(f"      cpio + vendor = {len(new_cpio):,} + {vendor_size:,} = {merge_size:,}")
    if vendor_size:
        if merge_size > MERGE_LIMIT:
            print(
                f"      WARN: merge estimate exceeds stock's {MERGE_LIMIT:,} bytes; "
                "LK's work buffer may reject it. Trim languages/theme."
            )
        else:
            print(f"      OK: below stock merge size ({MERGE_LIMIT:,})")

    if not args.skip_validate:
        out_image = read_file(args.out)
        oh = parse_boot_header(out_image)
        if oh["kernel_size"] != 0 or oh["page_size"] != 2048 or oh["header_version"] != 0:
            raise SystemExit("output header validation failed")
        ob = extract_ramdisk_blob(out_image)
        ocpio, ocomp = decompress_ramdisk(ob)
        ord_ = Ramdisk(read_cpio(ocpio))
        required = [
            "sbin/recovery",
            "sbin/dmnodes.sh",
            "init.recovery.mt6853.rc",
            "init.recovery.qcom.rc",
            "sepolicy",
            "plat_file_contexts",
            "vendor_file_contexts",
            "system/etc/twrp.fstab",
            "system/bin/mkfs.f2fs",
            "system/bin/make_f2fs",
            "system/bin/fsck.f2fs",
            "system/bin/resize.f2fs",
        ]
        missing = [n for n in required if n not in ord_.entries]
        if missing:
            raise SystemExit(f"validation missing files: {missing}")
        init_found = find_init_rc(ord_)
        if init_found is None:
            raise SystemExit("output ramdisk has no init.rc")
        if "sys.usb.configfs 1" not in init_found[1].decode("utf-8", "replace"):
            raise SystemExit(f"{init_found[0]} was not patched to configfs=1")
        prop = ord_.require("prop.default").text()
        if "ro.adb.secure=0" not in prop:
            raise SystemExit("prop.default missing ro.adb.secure=0")
        print(f"      OK: output header v0, kernel_size=0, ramdisk={oh['ramdisk_size']:,}, {ocomp}")
        print(f"      OK: required files present ({len(ord_.entries)} entries)")
        if "linkerconfig/ld.config.txt" not in ord_.entries:
            print("      WARN: /linkerconfig/ld.config.txt not present")

    sha = sha256_file(args.out)
    manifest = args.out + ".manifest.txt"
    with open(manifest, "w", encoding="utf-8") as fh:
        fh.write(f"output: {args.out}\n")
        fh.write(f"sha256: {sha}\n")
        fh.write(f"size: {os.path.getsize(args.out)}\n")
        fh.write(f"twrp_image: {args.twrp_image}\n")
        fh.write(f"twrp_image_sha256: {sha256_file(args.twrp_image)}\n")
        fh.write(f"header_source: {header_source}\n")
        fh.write(f"header_sha256: {sha256_file(header_source) if os.path.exists(header_source) else ''}\n")
        fh.write(f"stock_image: {args.stock_image or '(none, used header)'}\n")
        fh.write(f"cpio: {len(new_cpio)}\n")
        fh.write(f"gzip: {len(gz)}\n")
        fh.write(f"vendor_cpio: {vendor_size}\n")
        fh.write(f"merge_estimate: {merge_size}\n")
        fh.write(f"generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    print(f"\nsha256: {sha}")
    print(f"manifest: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
