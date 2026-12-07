#!/usr/bin/env python3
"""Inspect a boot/recovery image or a repacked recovery_ramdisk image."""
from __future__ import annotations

import argparse
import os
import sys

from bootimg_tools import (
    decompress_ramdisk,
    extract_ramdisk_blob,
    parse_boot_header,
    read_cpio,
    read_file,
    sha256_file,
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--list", action="store_true", help="list all ramdisk entries")
    ap.add_argument("--grep", default="", help="only list entries containing this substring")
    ap.add_argument("--list-limit", type=int, default=80)
    args = ap.parse_args()

    data = read_file(args.image)
    hdr = parse_boot_header(data)
    print(f"file:        {args.image}")
    print(f"size:        {len(data):,}")
    print(f"sha256:      {sha256_file(args.image)}")
    print(f"magic:       ANDROID! v{hdr['header_version']}")
    print(f"page_size:   {hdr['page_size']}")
    print(f"kernel:      {hdr['kernel_size']:,} @ 0x{hdr['kernel_addr']:08x}")
    print(f"ramdisk:     {hdr['ramdisk_size']:,} @ 0x{hdr['ramdisk_addr']:08x}")
    print(f"tags:        0x{hdr['tags_addr']:08x}")
    print(f"cmdline:     {hdr['cmdline']}")

    blob = extract_ramdisk_blob(data)
    cpio, comp = decompress_ramdisk(blob)
    print(f"ramdisk:     {comp}, compressed={len(blob):,}, cpio={len(cpio):,}")
    entries = read_cpio(cpio)
    print(f"entries:     {len(entries)}")

    if args.list or args.grep:
        needle = args.grep
        shown = 0
        for e in entries:
            if needle and needle not in e.name:
                continue
            kind = "d" if e.is_dir else ("l" if e.is_symlink else "-")
            extra = ""
            if e.is_symlink:
                extra = " -> " + e.data.decode("utf-8", "replace")
            print(f"  {kind} {oct(e.mode & 0o7777):>5} {len(e.data):>9}  {e.name}{extra}")
            shown += 1
            if not args.list and shown >= args.list_limit:
                print(f"  ... ({len(entries)} entries total)")
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
