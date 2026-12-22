"""Shared test helpers: synthetic PE files, a fake Steam library, fake HTTP."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import struct
import sys
import types
import zipfile
from typing import Callable, Dict, Iterable, Optional, Union

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))

from hdrdeck.net import Download, HttpError  # noqa: E402
from hdrdeck.util import sha256_file  # noqa: E402


def fixture(name: str) -> str:
    with open(os.path.join(FIXTURES, name), "r", encoding="utf-8") as fh:
        return fh.read()


def _align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def build_pe(
    is64: bool = True,
    dll: bool = False,
    imports: Iterable[str] = (),
    delay_imports: Iterable[str] = (),
    subsystem: int = 2,
    padding: int = 0,
    marker: bytes = b"",
) -> bytes:
    """Builds a minimal but structurally valid PE image with an import table."""
    imports, delay_imports = list(imports), list(delay_imports)
    sect_rva, file_align = 0x1000, 0x200
    imp_size = 20 * (len(imports) + 1) if imports else 0
    dly_size = 32 * (len(delay_imports) + 1) if delay_imports else 0
    str_off = imp_size + dly_size
    strings = b""
    name_rvas = []
    for name in imports + delay_imports:
        name_rvas.append(sect_rva + str_off + len(strings))
        strings += name.encode() + b"\0"
    data = bytearray()
    for i in range(len(imports)):
        data += struct.pack("<IIIII", 0, 0, 0, name_rvas[i], 0)
    if imports:
        data += b"\0" * 20
    for j in range(len(delay_imports)):
        data += struct.pack("<IIIIIIII", 1, name_rvas[len(imports) + j], 0, 0, 0, 0, 0, 0)
    if delay_imports:
        data += b"\0" * 32
    data += strings + marker
    raw_size = _align(max(len(data), 1), file_align)
    data = bytes(data).ljust(raw_size, b"\0")

    opt_size = 240 if is64 else 224
    machine = 0x8664 if is64 else 0x14C
    characteristics = 0x0002 | (0x2000 if dll else 0) | (0 if is64 else 0x0100)
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, opt_size, characteristics)
    opt = bytearray(opt_size)
    struct.pack_into("<H", opt, 0, 0x20B if is64 else 0x10B)
    if is64:
        struct.pack_into("<Q", opt, 24, 0x140000000)
    else:
        struct.pack_into("<I", opt, 28, 0x400000)
    struct.pack_into("<II", opt, 32, 0x1000, file_align)
    struct.pack_into("<I", opt, 56, sect_rva + _align(raw_size, 0x1000))
    struct.pack_into("<I", opt, 60, 0x200)
    struct.pack_into("<H", opt, 68, subsystem)
    ndirs_off = 108 if is64 else 92
    struct.pack_into("<I", opt, ndirs_off, 16)
    if imports:
        struct.pack_into("<II", opt, ndirs_off + 4 + 8, sect_rva, imp_size)
    if delay_imports:
        struct.pack_into("<II", opt, ndirs_off + 4 + 13 * 8, sect_rva + imp_size, dly_size)
    section = struct.pack("<8sIIIIIIHHI", b".idata", raw_size, sect_rva, raw_size, 0x200, 0, 0, 0, 0, 0xC0000040)
    header = bytearray(0x200)
    header[0:2] = b"MZ"
    struct.pack_into("<I", header, 0x3C, 0x40)
    pe_header = b"PE\0\0" + coff + bytes(opt) + section
    header[0x40:0x40 + len(pe_header)] = pe_header
    return bytes(header) + data + b"\0" * padding


def write(path: str, content: Union[bytes, str] = b"") -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(path, mode) as fh:
        fh.write(content)
    return path


def reshade_installer(marker: bytes = b"crosire") -> bytes:
    """Fake ReShade_Setup_*_Addon.exe: an EXE stub with a ZIP appended."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ReShade64.dll", build_pe(True, dll=True, marker=marker + b"-64"))
        zf.writestr("ReShade32.dll", build_pe(False, dll=True, marker=marker + b"-32"))
    return build_pe(False, padding=4096) + buf.getvalue()


def addon(is64: bool = True, marker: bytes = b"renodx") -> bytes:
    return build_pe(is64, dll=True, imports=["kernel32.dll"], marker=marker)


class FakeHttp:
    """Serves canned responses: {url: bytes | (status, bytes) | callable}."""

    def __init__(self, routes: Optional[Dict[str, object]] = None) -> None:
        self.routes: Dict[str, object] = dict(routes or {})
        self.requests = []
        self.heads = []

    def _resolve(self, url: str, headers):
        self.requests.append((url, dict(headers or {})))
        if url not in self.routes:
            return 404, b"not found"
        value = self.routes[url]
        if callable(value):
            value = value(url, headers or {})
        if isinstance(value, tuple):
            return value
        if isinstance(value, str):
            value = value.encode()
        return 200, value

    async def get_bytes(self, url, headers=None, accept_error_body=False, timeout=None):
        status, body = self._resolve(url, headers)
        if status >= 400 and not accept_error_body:
            raise HttpError(url, status)
        return status, body, url

    async def get_text(self, url, headers=None, accept_error_body=False, timeout=None):
        status, body, _ = await self.get_bytes(url, headers, accept_error_body)
        return status, body.decode("utf-8", "replace")

    async def download(self, url, dest, headers=None, progress=None, max_bytes=0):
        status, body = self._resolve(url, headers)
        if status >= 400:
            raise HttpError(url, status)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(body)
        if progress:
            await progress(len(body), len(body))
        # Like a real server: an ETag that changes with the file.
        etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
        return Download(path=dest, size=len(body), sha256=sha256_file(dest), final_url=url, remote={"etag": etag})

    async def remote_info(self, url, headers=None):
        self.heads.append(url)
        if url not in self.routes:
            return None
        value = self.routes[url]
        if callable(value):
            value = value(url, headers or {})
        status, body = value if isinstance(value, tuple) else (200, value.encode() if isinstance(value, str) else value)
        if status >= 400:
            return None
        return {"etag": '"' + hashlib.sha256(body).hexdigest()[:16] + '"', "length": str(len(body))}


def acf(appid: int, name: str, installdir: str, flags: int = 4, buildid: str = "100") -> str:
    return (
        '"AppState"\n{\n'
        f'\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"StateFlags"\t\t"{flags}"\n'
        f'\t"installdir"\t\t"{installdir}"\n\t"buildid"\t\t"{buildid}"\n\t"LastUpdated"\t\t"1700000000"\n'
        '\t"SizeOnDisk"\t\t"1234"\n}\n'
    )


def make_steam(home: str, sdcard: Optional[str] = None) -> Dict[str, str]:
    """Creates ~/.local/share/Steam with an optional second library."""
    steam_root = os.path.join(home, ".local", "share", "Steam")
    os.makedirs(os.path.join(steam_root, "steamapps", "common"), exist_ok=True)
    libs = {"0": steam_root}
    if sdcard:
        os.makedirs(os.path.join(sdcard, "steamapps", "common"), exist_ok=True)
        libs["1"] = sdcard
    body = '"libraryfolders"\n{\n'
    for key, path in libs.items():
        body += f'\t"{key}"\n\t{{\n\t\t"path"\t\t"{path}"\n\t\t"label"\t\t""\n\t\t"apps"\n\t\t{{\n\t\t}}\n\t}}\n'
    body += "}\n"
    write(os.path.join(steam_root, "steamapps", "libraryfolders.vdf"), body)
    # ~/.steam/steam symlink like on a real Deck (must not create duplicates)
    os.makedirs(os.path.join(home, ".steam"), exist_ok=True)
    os.symlink(steam_root, os.path.join(home, ".steam", "steam"))
    return {"root": steam_root, "sdcard": sdcard or ""}


def add_game(library: str, appid: int, name: str, installdir: str, files: Dict[str, bytes], flags: int = 4) -> str:
    write(os.path.join(library, "steamapps", f"appmanifest_{appid}.acf"), acf(appid, name, installdir, flags))
    root = os.path.join(library, "steamapps", "common", installdir)
    os.makedirs(root, exist_ok=True)
    for rel, content in files.items():
        if rel.endswith("/"):
            os.makedirs(os.path.join(root, rel), exist_ok=True)
        else:
            write(os.path.join(root, rel), content)
    return root


def binary_vdf(tree: Dict[str, object]) -> bytes:
    """Binary KeyValues, as in Steam's shortcuts.vdf."""
    out = b""
    for key, value in tree.items():
        name = key.encode() + b"\0"
        if isinstance(value, dict):
            out += b"\0" + name + binary_vdf(value)
        elif isinstance(value, int):
            out += b"\2" + name + struct.pack("<i", value)
        else:
            out += b"\1" + name + str(value).encode() + b"\0"
    return out + b"\x08"


def write_shortcuts(steam_root: str, entries: Iterable[Dict[str, object]], account: str = "1001") -> str:
    """userdata/<account>/config/shortcuts.vdf with these non-Steam games."""
    data = binary_vdf({"shortcuts": {str(i): e for i, e in enumerate(entries)}})
    return write(os.path.join(steam_root, "userdata", account, "config", "shortcuts.vdf"), data)


def signed(appid: int) -> int:
    """Shortcut ids are stored as signed 32-bit numbers."""
    return appid - (1 << 32) if appid >= 1 << 31 else appid


def install_decky_stub(home: str, settings: str, runtime: str) -> types.ModuleType:
    module = types.ModuleType("decky")
    module.DECKY_USER_HOME = home
    module.HOME = home
    module.DECKY_PLUGIN_SETTINGS_DIR = settings
    module.DECKY_PLUGIN_RUNTIME_DIR = runtime
    module.DECKY_PLUGIN_LOG_DIR = runtime
    module.DECKY_PLUGIN_VERSION = "test"
    module.logger = logging.getLogger("decky-test")
    module.events = []

    async def emit(event: str, *args) -> None:
        module.events.append((event, args))

    module.emit = emit
    sys.modules["decky"] = module
    return module


GameFiles = Dict[str, bytes]
FileFactory = Callable[[], GameFiles]


def with_version(data: bytes, major: int, minor: int, patch: int, build: int = 0) -> bytes:
    """Appends a DWORD-aligned VS_FIXEDFILEINFO (what pe.file_version looks for)."""
    data += b"\0" * ((4 - len(data) % 4) % 4)
    return data + struct.pack("<IIII", 0xFEEF04BD, 0x00010000, (major << 16) | minor, (patch << 16) | build)


def luma_zip(
    is64: bool = True,
    project: str = "Mafia III",
    extras: Optional[Dict[str, bytes]] = None,
    reshade: Optional[bytes] = None,
    addon_name: Optional[str] = None,
    entries: Optional[Dict[str, bytes]] = None,
) -> bytes:
    """A Luma release zip laid out like Luma's Scripts/package.ps1 makes them."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if reshade is None:
            reshade = with_version(build_pe(is64, dll=True, marker=b"crosire-luma"), 6, 8, 0, 1)
        if reshade:
            zf.writestr("dxgi.dll", reshade)
        zf.writestr(addon_name or f"Luma-{project}.addon", build_pe(is64, dll=True, marker=b"luma-" + project.encode()))
        zf.writestr("Luma/d3dcompiler_47.dll" if is64 else "Luma/d3dcompiler_47_x32.dll", build_pe(is64, dll=True, marker=b"d3dcompiler"))
        zf.writestr("Luma/Global/Common.hlsl", "// common")
        zf.writestr(f"Luma/{project}/Tonemap.hlsl", "// tonemap")
        zf.writestr("Licenses/Luma_LICENSE.md", "license")
        for name, content in (extras or {}).items():
            zf.writestr(name, content)
        for name, content in (entries or {}).items():
            zf.writestr(name, content)
    return buf.getvalue()
