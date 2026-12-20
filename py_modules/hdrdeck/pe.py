"""Tiny Windows PE reader: bitness and imported DLLs (incl. delay-loaded).

Only the header, section table and import name strings are read, so even a
multi-gigabyte game executable is parsed in a few milliseconds.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from typing import BinaryIO, List, Optional, Tuple

MACHINE_I386 = 0x014C
MACHINE_AMD64 = 0x8664
MACHINE_ARM64 = 0xAA64

_MAX_DESCRIPTORS = 512


@dataclass
class PeInfo:
    machine: int
    is64: bool
    is_dll: bool
    subsystem: int
    imports: List[str] = field(default_factory=list)

    @property
    def gui(self) -> bool:
        return self.subsystem == 2


class _Reader:
    def __init__(self, fh: BinaryIO) -> None:
        self.fh = fh

    def read(self, offset: int, size: int) -> bytes:
        self.fh.seek(offset)
        return self.fh.read(size)

    def cstr(self, offset: int, limit: int = 256) -> str:
        raw = self.read(offset, limit)
        end = raw.find(b"\0")
        return (raw if end < 0 else raw[:end]).decode("ascii", "replace")


def _rva_to_offset(rva: int, sections: List[Tuple[int, int, int, int]], header_size: int) -> Optional[int]:
    for va, vsize, raw_size, raw_ptr in sections:
        if va <= rva < va + max(vsize, raw_size):
            return rva - va + raw_ptr
    if rva < header_size:
        return rva
    return None


def parse(path: str) -> Optional[PeInfo]:
    try:
        with open(path, "rb") as fh:
            return _parse(_Reader(fh))
    except (OSError, struct.error, ValueError):
        return None


def _parse(r: _Reader) -> Optional[PeInfo]:
    dos = r.read(0, 64)
    if len(dos) < 64 or dos[:2] != b"MZ":
        return None
    e_lfanew = struct.unpack_from("<I", dos, 0x3C)[0]
    if r.read(e_lfanew, 4) != b"PE\0\0":
        return None
    coff = r.read(e_lfanew + 4, 20)
    machine, nsections, _, _, _, opt_size, characteristics = struct.unpack("<HHIIIHH", coff)
    opt_off = e_lfanew + 24
    opt = r.read(opt_off, opt_size)
    if len(opt) < 2:
        return None
    magic = struct.unpack_from("<H", opt, 0)[0]
    if magic == 0x20B:
        is64 = True
        image_base = struct.unpack_from("<Q", opt, 24)[0]
        ndirs_off, dirs_off = 108, 112
    elif magic == 0x10B:
        is64 = False
        image_base = struct.unpack_from("<I", opt, 28)[0]
        ndirs_off, dirs_off = 92, 96
    else:
        return None
    header_size = struct.unpack_from("<I", opt, 60)[0]
    subsystem = struct.unpack_from("<H", opt, 68)[0]
    ndirs = struct.unpack_from("<I", opt, ndirs_off)[0] if len(opt) >= ndirs_off + 4 else 0

    def directory(index: int) -> Tuple[int, int]:
        off = dirs_off + index * 8
        if index >= ndirs or len(opt) < off + 8:
            return 0, 0
        return struct.unpack_from("<II", opt, off)

    sect_raw = r.read(opt_off + opt_size, 40 * nsections)
    sections = []
    for i in range(min(nsections, len(sect_raw) // 40)):
        vsize, va, raw_size, raw_ptr = struct.unpack_from("<IIII", sect_raw, i * 40 + 8)
        sections.append((va, vsize, raw_size, raw_ptr))

    info = PeInfo(
        machine=machine,
        is64=is64 or machine in (MACHINE_AMD64, MACHINE_ARM64),
        is_dll=bool(characteristics & 0x2000),
        subsystem=subsystem,
    )
    seen = set()

    def add(name: str) -> None:
        name = name.strip().lower()
        if name and name not in seen:
            seen.add(name)
            info.imports.append(name)

    imp_rva, imp_size = directory(1)
    if imp_rva and imp_size:
        base = _rva_to_offset(imp_rva, sections, header_size)
        if base is not None:
            for i in range(_MAX_DESCRIPTORS):
                desc = r.read(base + i * 20, 20)
                if len(desc) < 20 or desc == b"\0" * 20:
                    break
                name_rva = struct.unpack_from("<I", desc, 12)[0]
                off = _rva_to_offset(name_rva, sections, header_size)
                if off is not None:
                    add(r.cstr(off))

    dly_rva, dly_size = directory(13)
    if dly_rva and dly_size:
        base = _rva_to_offset(dly_rva, sections, header_size)
        if base is not None:
            for i in range(_MAX_DESCRIPTORS):
                desc = r.read(base + i * 32, 32)
                if len(desc) < 32 or desc == b"\0" * 32:
                    break
                attributes, name_ptr = struct.unpack_from("<II", desc, 0)
                if not attributes & 1 and name_ptr >= image_base:
                    name_ptr -= image_base  # old style: virtual address, not RVA
                off = _rva_to_offset(name_ptr, sections, header_size)
                if off is not None:
                    add(r.cstr(off))
    return info


# Graphics API markers in import tables.
API_BY_IMPORT = {
    "d3d8.dll": "dx8",
    "d3d9.dll": "dx9",
    "d3d10.dll": "dx10",
    "d3d10_1.dll": "dx10",
    "d3d11.dll": "dx11",
    "d3d12.dll": "dx12",
    "dxgi.dll": "dxgi",
    "opengl32.dll": "opengl",
    "vulkan-1.dll": "vulkan",
    "ddraw.dll": "ddraw",
}


def graphics_apis(info: Optional[PeInfo]) -> List[str]:
    if info is None:
        return []
    found = []
    for name in info.imports:
        api = API_BY_IMPORT.get(name)
        if api and api not in found:
            found.append(api)
    return found


_FIXED_FILE_INFO = b"\xbd\x04\xef\xfe"  # VS_FIXEDFILEINFO.dwSignature


def file_version(path: str, limit: int = 128 * 1024 * 1024) -> Optional[str]:
    """The version in a DLL's version resource, e.g. "6.8.0"; None without one.

    Looks for the VS_FIXEDFILEINFO structure by its signature instead of walking
    the resource tree. The structure is DWORD-aligned and its version is 1.0,
    which rules out the same four bytes turning up by chance in code or data.
    """
    try:
        if os.path.getsize(path) > limit:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    start = 0
    while True:
        i = data.find(_FIXED_FILE_INFO, start)
        if i < 0 or i + 16 > len(data):
            return None
        if i % 4 == 0:
            struc_version, ms, ls = struct.unpack_from("<III", data, i + 4)
            if struc_version == 0x00010000:
                return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}"
        start = i + 1
