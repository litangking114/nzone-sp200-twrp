#!/usr/bin/env python3
"""Android boot image + newc cpio helpers for the NZONE TWRP port.

Only stdlib is required for gzip/xz/raw; lz4 needs the optional `lz4` package.
"""
from __future__ import annotations

import gzip
import hashlib
import lzma
import os
import stat
import struct
import time
import zlib
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

BOOT_MAGIC = b"ANDROID!"
CPIO_MAGIC = (b"070701", b"070702")


def align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def parse_boot_header(data: bytes) -> dict:
    if len(data) < 48 or data[:8] != BOOT_MAGIC:
        raise ValueError("not an Android boot image (missing ANDROID! magic)")
    (
        kernel_size,
        kernel_addr,
        ramdisk_size,
        ramdisk_addr,
        second_size,
        second_addr,
        tags_addr,
        page_size,
    ) = struct.unpack_from("<8I", data, 8)
    header_version = struct.unpack_from("<I", data, 40)[0]
    os_version = struct.unpack_from("<I", data, 44)[0]
    name = data[48:64].split(b"\0", 1)[0].decode("utf-8", "replace")
    cmdline = data[64:576].split(b"\0", 1)[0].decode("utf-8", "replace")
    if page_size not in (2048, 4096, 8192, 16384):
        raise ValueError(f"unexpected page size {page_size}")
    ramdisk_offset = page_size + align(kernel_size, page_size)
    return {
        "kernel_size": kernel_size,
        "kernel_addr": kernel_addr,
        "ramdisk_size": ramdisk_size,
        "ramdisk_addr": ramdisk_addr,
        "second_size": second_size,
        "second_addr": second_addr,
        "tags_addr": tags_addr,
        "page_size": page_size,
        "header_version": header_version,
        "os_version": os_version,
        "name": name,
        "cmdline": cmdline,
        "ramdisk_offset": ramdisk_offset,
    }


def extract_ramdisk_blob(image: bytes) -> bytes:
    hdr = parse_boot_header(image)
    start = hdr["ramdisk_offset"]
    end = start + hdr["ramdisk_size"]
    if end > len(image):
        raise ValueError("ramdisk extends past end of image")
    return image[start:end]


def decompress_ramdisk(blob: bytes) -> Tuple[bytes, str]:
    if blob[:2] == b"\x1f\x8b":
        # Use zlib wbits=31: handles the slightly odd gzip headers Huawei uses.
        try:
            return zlib.decompress(blob, 31), "gzip"
        except zlib.error:
            return gzip.decompress(blob), "gzip"
    if blob[:4] == b"\x28\xb5\x2f\xfd":
        try:
            import lz4.frame  # type: ignore
        except ImportError as exc:
            raise RuntimeError("ramdisk is lz4; install python lz4 or convert it first") from exc
        return lz4.frame.decompress(blob), "lz4"
    if blob[:6] == b"\xfd7zXZ\x00":
        return lzma.decompress(blob), "xz"
    if blob[:6] in CPIO_MAGIC:
        return blob, "raw"
    raise ValueError(f"unsupported ramdisk compression magic {blob[:8].hex()}")


def compress_ramdisk_gzip(data: bytes, level: int = 9) -> bytes:
    return gzip.compress(data, compresslevel=level, mtime=0)


@dataclass
class CpioEntry:
    name: str
    mode: int
    data: bytes = b""
    uid: int = 0
    gid: int = 0
    nlink: int = 1
    mtime: int = 0
    ino: int = 0
    devmajor: int = 0
    devminor: int = 0
    rdevmajor: int = 0
    rdevminor: int = 0
    check: int = 0

    @property
    def type_bits(self) -> int:
        return stat.S_IFMT(self.mode)

    @property
    def is_dir(self) -> bool:
        return self.type_bits == stat.S_IFDIR

    @property
    def is_symlink(self) -> bool:
        return self.type_bits == stat.S_IFLNK

    @property
    def is_reg(self) -> bool:
        return self.type_bits == stat.S_IFREG

    def text(self) -> str:
        return self.data.decode("utf-8", "replace")

    def __repr__(self) -> str:
        return f"CpioEntry({self.name!r}, mode={oct(self.mode)}, size={len(self.data)})"


def read_cpio(data: bytes) -> List[CpioEntry]:
    entries: List[CpioEntry] = []
    i = 0
    n = len(data)
    while i + 110 <= n:
        hdr = data[i : i + 110]
        magic = hdr[:6]
        if magic not in CPIO_MAGIC:
            # allow trailing zero padding
            if any(data[i:]):
                raise ValueError(f"bad cpio magic at 0x{i:x}: {hdr[:16].hex()}")
            break
        fields = [int(hdr[6 + 8 * j : 6 + 8 * (j + 1)], 16) for j in range(13)]
        (
            ino,
            mode,
            uid,
            gid,
            nlink,
            mtime,
            size,
            devmajor,
            devminor,
            rdevmajor,
            rdevminor,
            namesize,
            check,
        ) = fields
        i += 110
        name = data[i : i + namesize - 1].decode("utf-8", "surrogateescape")
        i += namesize
        i = align(i, 4)
        body = data[i : i + size]
        if len(body) != size:
            raise ValueError(f"truncated cpio entry {name!r}")
        i += size
        i = align(i, 4)
        if name == "TRAILER!!!":
            break
        entries.append(
            CpioEntry(
                name=name,
                mode=mode,
                data=body,
                uid=uid,
                gid=gid,
                nlink=nlink,
                mtime=mtime,
                ino=ino,
                devmajor=devmajor,
                devminor=devminor,
                rdevmajor=rdevmajor,
                rdevminor=rdevminor,
                check=check,
            )
        )
    return entries


def write_cpio(entries: Iterable[CpioEntry]) -> bytes:
    # Directories first (by depth), then the rest in original order.  This keeps
    # the kernel initramfs unpacker happy when we add new nested paths.
    entries = list(entries)
    dirs = [e for e in entries if e.is_dir]
    dirs.sort(key=lambda e: (e.name.count("/"), e.name))
    rest = [e for e in entries if not e.is_dir]
    ordered = dirs + rest

    out = bytearray()
    next_ino = max([e.ino for e in entries] + [0]) + 1
    used_names = set()
    for e in ordered:
        name = e.name.lstrip("/")
        if not name or name in used_names:
            continue
        used_names.add(name)
        if e.ino == 0:
            e.ino = next_ino
            next_ino += 1
        name_b = name.encode("utf-8", "surrogateescape") + b"\0"
        fields = [
            e.ino & 0xFFFFFFFF,
            e.mode & 0xFFFFFFFF,
            e.uid & 0xFFFFFFFF,
            e.gid & 0xFFFFFFFF,
            max(1, e.nlink) & 0xFFFFFFFF,
            e.mtime & 0xFFFFFFFF,
            len(e.data) & 0xFFFFFFFF,
            e.devmajor & 0xFFFFFFFF,
            e.devminor & 0xFFFFFFFF,
            e.rdevmajor & 0xFFFFFFFF,
            e.rdevminor & 0xFFFFFFFF,
            len(name_b) & 0xFFFFFFFF,
            e.check & 0xFFFFFFFF,
        ]
        out += b"070701" + b"".join(f"{v:08x}".encode() for v in fields)
        out += name_b
        out += b"\0" * (align(len(out), 4) - len(out))
        out += e.data
        out += b"\0" * (align(len(out), 4) - len(out))

    name_b = b"TRAILER!!!\0"
    fields = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(name_b), 0]
    out += b"070701" + b"".join(f"{v:08x}".encode() for v in fields)
    out += name_b
    out += b"\0" * (align(len(out), 4) - len(out))
    return bytes(out)


class Ramdisk:
    def __init__(self, entries: List[CpioEntry]):
        self.entries: Dict[str, CpioEntry] = {}
        self.order: List[str] = []
        for e in entries:
            name = normalize(e.name)
            if not name:
                continue
            if name not in self.entries:
                self.order.append(name)
            self.entries[name] = e
            e.name = name

    def __contains__(self, name: str) -> bool:
        return normalize(name) in self.entries

    def get(self, name: str) -> Optional[CpioEntry]:
        return self.entries.get(normalize(name))

    def require(self, name: str) -> CpioEntry:
        e = self.get(name)
        if e is None:
            raise KeyError(f"missing required ramdisk entry: {name}")
        return e

    def ensure_dir(self, name: str, mode: int = 0o755) -> None:
        name = normalize(name)
        if not name:
            return
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            if sub not in self.entries:
                e = CpioEntry(sub, stat.S_IFDIR | mode)
                self.entries[sub] = e
                self.order.append(sub)

    def set_file(self, name: str, data: bytes, mode: int = 0o644, uid: int = 0, gid: int = 0) -> None:
        name = normalize(name)
        parent = os.path.dirname(name)
        self.ensure_dir(parent)
        old = self.entries.get(name)
        if old is None:
            e = CpioEntry(name, stat.S_IFREG | (mode & 0o7777), data=data, uid=uid, gid=gid)
            self.entries[name] = e
            self.order.append(name)
        else:
            old.mode = stat.S_IFREG | (mode & 0o7777)
            old.data = data
            old.uid = uid
            old.gid = gid

    def set_symlink(self, name: str, target: str) -> None:
        name = normalize(name)
        self.ensure_dir(os.path.dirname(name))
        old = self.entries.get(name)
        if old is None:
            e = CpioEntry(name, stat.S_IFLNK | 0o777, data=target.encode())
            self.entries[name] = e
            self.order.append(name)
        else:
            old.mode = stat.S_IFLNK | 0o777
            old.data = target.encode()

    def remove(self, name: str) -> None:
        name = normalize(name)
        if name in self.entries:
            del self.entries[name]
            self.order = [n for n in self.order if n != name]

    def names(self) -> List[str]:
        return list(self.order)

    def to_bytes(self) -> bytes:
        entries = []
        for name in self.order:
            e = self.entries.get(name)
            if e is not None:
                entries.append(e)
        # include any entry that was added directly to the dict
        for name, e in self.entries.items():
            if name not in self.order:
                entries.append(e)
        return write_cpio(entries)


def normalize(name: str) -> str:
    name = name.replace("\\", "/").strip()
    while name.startswith("./"):
        name = name[2:]
    name = name.lstrip("/")
    while name.endswith("/") and name:
        name = name[:-1]
    return name


def read_file(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def write_file(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_ramdisk_only_image(stock_header: bytes, gz_ramdisk: bytes, partition_size: int) -> bytes:
    """Clone a v0 stock header, set ramdisk_size, append gzip, pad to partition."""
    if len(stock_header) < 2048:
        raise ValueError("stock header must be at least 2048 bytes")
    header = bytearray(stock_header[:2048])
    if header[:8] != BOOT_MAGIC:
        raise ValueError("stock header missing ANDROID! magic")
    (kernel_size,) = struct.unpack_from("<I", header, 8)
    (page_size,) = struct.unpack_from("<I", header, 36)
    (header_version,) = struct.unpack_from("<I", header, 40)
    if kernel_size != 0:
        raise ValueError(f"stock header kernel_size={kernel_size}, expected 0")
    if page_size != 2048:
        raise ValueError(f"stock header page_size={page_size}, expected 2048")
    if header_version != 0:
        raise ValueError(f"stock header version={header_version}, expected 0")
    struct.pack_into("<I", header, 16, len(gz_ramdisk) & 0xFFFFFFFF)
    image = bytes(header) + gz_ramdisk
    if len(image) > partition_size:
        raise ValueError(
            f"image too large: {len(image):,} > {partition_size:,} "
            f"(ramdisk {len(gz_ramdisk):,})"
        )
    image += b"\0" * (partition_size - len(image))
    return image
