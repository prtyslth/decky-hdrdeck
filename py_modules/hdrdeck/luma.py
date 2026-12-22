"""Luma Framework mods: the wiki's mod list, matching games, and the release zips.

Luma (https://github.com/Filoppi/Luma-Framework) is a ReShade add-on framework
with HDR mods for single games, like RenoDX. A Luma release zip holds the
add-on ("Luma-<Game>.addon", for 32- and 64-bit alike), a "Luma" folder with
its shaders, sometimes upscaler DLLs (nvngx_dlss.dll, ...) and, as dxgi.dll,
the ReShade build the add-on was compiled against. ReShade refuses add-ons
built for a newer add-on API than its own, so Luma games get that bundled
ReShade instead of the one HDRDeck downloads from reshade.me.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from . import gameinfo, pe
from .renodx import (
    _HEADING_RE,
    Catalog,
    GenericMod,
    Match,
    Mod,
    Overrides,
    _clean,
    _is_separator,
    _split_row,
    find_named,
)
from .util import normalize_name

WIKI_URL = "https://raw.githubusercontent.com/wiki/Filoppi/Luma-Framework/Home.md"
WIKI_PAGE = "https://github.com/Filoppi/Luma-Framework/wiki"
RELEASES_PAGE = "https://github.com/Filoppi/Luma-Framework/releases"
UNREAL_ID = "unreal"
# Mod choices (game prefs "mod_choice"): "luma:<wiki name>", "luma-generic:<id>"
CHOICE_PREFIX = "luma:"
GENERIC_PREFIX = "luma-generic:"

_URL_RE = re.compile(r"\((https?://[^)\s]+)\)")
_ZIP_RE = re.compile(
    r"^https://github\.com/Filoppi/Luma-Framework/releases/(?:latest/download|download/[^/]+)/[^/?#]+\.zip$",
    re.IGNORECASE,
)
ADDON_EXTS = (".addon", ".addon64", ".addon32")
RESHADE_NAME = "dxgi.dll"  # what the zips call their ReShade
SKIPPED_DIRS = ("licenses",)  # license texts, not needed in the game folder
MAX_ENTRIES = 20000
MAX_BYTES = 1024 * 1024 * 1024


class LumaError(Exception):
    pass


# ---------------------------------------------------------------------------
# Wiki parsing
# ---------------------------------------------------------------------------


def _status(cell: str) -> str:
    if "\U0001f6a7" in cell or ":construction:" in cell:
        return "wip"
    if "\u2705" in cell or ":white_check_mark:" in cell:
        return "done"
    return "planned" if "\U0001f4a1" in cell else "wip"


def _col(header: List[str], *names: str) -> Optional[int]:
    for i, h in enumerate(header):
        if any(n in h for n in names):
            return i
    return None


def _assign(mod: Mod, url: str) -> None:
    lower = url.lower()
    if "img.shields.io" in lower:
        return
    if _ZIP_RE.match(url):
        if lower.endswith("-x32.zip"):
            mod.url32 = mod.url32 or url
        else:
            mod.url64 = mod.url64 or url
    elif "nexusmods.com" in lower:
        mod.nexus = mod.nexus or url
    elif "discord.gg" in lower or "discord.com" in lower:
        mod.discord = mod.discord or url


def _mod_row(cells: List[str], header: List[str]) -> Optional[Mod]:
    def cell(i: Optional[int]) -> str:
        return cells[i] if i is not None and i < len(cells) else ""

    name = _clean(cells[0]) if cells else ""
    if not name:
        return None
    mod = Mod(name=name, maintainer=_clean(cell(_col(header, "author"))))
    for url in _URL_RE.findall(cell(_col(header, "download", "link"))):
        _assign(mod, url)
    mod.status = _status(cell(_col(header, "status")))
    mod.notes = _clean(cell(_col(header, "note")))
    features = _URL_RE.findall(cell(_col(header, "feature")))
    mod.page = features[0] if features else WIKI_PAGE
    return mod


def _unreal_row(cells: List[str], header: List[str]) -> Optional[Dict[str, str]]:
    def cell(i: Optional[int]) -> str:
        return cells[i] if i is not None and i < len(cells) else ""

    name = _clean(cells[0]) if cells else ""
    if not name:
        return None
    hdr = cell(_col(header, "new hdr")) + cell(_col(header, "legacy hdr"))
    if "\u2705" in hdr:
        status = "done"
    elif "\U0001f6a7" in hdr:
        status = "wip"
    elif "\u26d4" in hdr:
        status = "broken"
    else:
        status = "unknown"
    notes = _clean(cell(_col(header, "notes")))
    version = _clean(cell(_col(header, "ue version")))
    if version:
        notes = (notes + "\n" if notes else "") + f"Unreal Engine {version}"
    return {"name": name, "status": status, "notes": notes}


def parse_wiki(markdown: str) -> Catalog:
    """The "Completed Mods" table and the generic Unreal Engine mod of Luma's wiki home page.

    The "WIP Mods" table only lists planned mods without downloads, so it is skipped.
    """
    catalog = Catalog(source="luma-wiki")
    unreal = GenericMod(id=UNREAL_ID, title="Unreal Engine")
    area = ""
    header: Optional[List[str]] = None
    in_code = False
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            header = None
            if len(heading.group(1)) == 1:
                title = _clean(heading.group(2)).lower()
                area = "mods" if title.startswith("completed") else "unreal" if title.startswith("unreal") else ""
            continue
        if not line.lstrip().startswith("|"):
            header = None
            if area == "unreal":
                for url in _URL_RE.findall(line):
                    if _ZIP_RE.match(url):
                        if url.lower().endswith("-x32.zip"):
                            unreal.url32 = unreal.url32 or url
                        else:
                            unreal.url64 = unreal.url64 or url
            continue
        cells = _split_row(line)
        if header is None:
            header = [_clean(c).lower() for c in cells]
            continue
        if _is_separator(cells):
            continue
        if area == "mods" and _col(header, "download", "link") is not None:
            mod = _mod_row(cells, header)
            if mod:
                catalog.mods.append(mod)
        elif area == "unreal":
            entry = _unreal_row(cells, header)
            if entry:
                unreal.games.append(entry)
    if unreal.url64 or unreal.url32:
        catalog.generics[UNREAL_ID] = unreal
    return catalog


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def _from_mod(mod: Mod, reason: str, manual: bool = False) -> Match:
    return Match(
        kind="luma", mod_name=mod.name, title=mod.name, maintainer=mod.maintainer, status=mod.status,
        notes=mod.notes, url64=mod.url64, url32=mod.url32, nexus=mod.nexus, discord=mod.discord,
        page=mod.page, reason=reason, manual=manual,
    )


def _from_generic(generic: GenericMod, entry: Optional[Dict[str, str]], reason: str, manual: bool = False) -> Match:
    entry = entry or {}
    return Match(
        kind="luma", generic_id=generic.id, title=f"Generic: {generic.title}", status=entry.get("status", ""),
        notes=entry.get("notes", ""), url64=generic.url64, url32=generic.url32, page=WIKI_PAGE + "#unreal-engine",
        reason=reason, manual=manual,
    )


def _generic_entry(names: Iterable[str], generic: GenericMod) -> Optional[Dict[str, str]]:
    wanted = {normalize_name(n) for n in names if n}
    for entry in generic.games:
        if normalize_name(entry["name"]) in wanted:
            return entry
    return None


def _game_notes(overrides: Overrides, game_name: str) -> str:
    """RHI's extra Luma notes for a game, with the link they point to."""
    value = overrides.get("lumaGameNotes", game_name)
    if not isinstance(value, dict):
        return str(value or "")
    text = str(value.get("notes") or "").strip()
    url = value.get("notesUrl")
    return f"{text} {url}".strip() if isinstance(url, str) and url.startswith("http") else text


def match_game(
    game_name: str, installdir: str, catalog: Catalog, overrides: Overrides, choice: Optional[str] = None
) -> Optional[Match]:
    """The game's Luma mod, or None. `choice` is the user's pick ("luma:<name>", "luma-generic:<id>")."""
    names = [game_name, installdir]
    result: Optional[Match] = None
    if choice and choice.startswith(GENERIC_PREFIX):
        generic = catalog.generics.get(choice[len(GENERIC_PREFIX):])
        if generic:
            result = _from_generic(generic, _generic_entry(names, generic), "chosen by you", manual=True)
    elif choice and choice.startswith(CHOICE_PREFIX):
        mod = catalog.find_mod(choice[len(CHOICE_PREFIX):])
        if mod:
            result = _from_mod(mod, "chosen by you", manual=True)
    if result is None:
        mapped = overrides.get("lumaNameOverrides", game_name)
        mod = catalog.find_mod(mapped) if isinstance(mapped, str) and mapped else None
        if mod:
            result = _from_mod(mod, "RHI name mapping")
    if result is None:
        mod, level = find_named(names, catalog)
        if mod:
            result = _from_mod(mod, level)
    if result is None:
        generic = catalog.generics.get(UNREAL_ID)
        entry = _generic_entry(names, generic) if generic else None
        if generic and entry:
            result = _from_generic(generic, entry, "listed on the wiki")
    if result is None:
        return None
    extra = _game_notes(overrides, game_name)
    if extra and extra not in result.notes:
        result.notes = (result.notes + "\n\n" + extra).strip()
    return result


def needs_dgvoodoo(overrides: Overrides, game_name: str) -> bool:
    """Luma mods for some DX9 games need dgVoodoo (DX9 to DX11), which HDRDeck does not install."""
    return bool(overrides.get("lumaRequiresDgVoodoo", game_name))


def install_warning(overrides: Overrides, game_name: str) -> str:
    """RHI's warning before installing Luma in this game (work-in-progress mods, "-dx11" needed, ...)."""
    value = overrides.get("installWarnings", game_name)
    return str(value.get("luma") or "") if isinstance(value, dict) else ""


# What auto_blocker finds that does not stop an install, but should be read first.
CAUTIONS = {
    "generic mod": "Generic Luma mod for its engine: check the notes and the game's settings",
    "work in progress": "The Luma mod is still in progress and may have problems",
    "warning": "Read the note about its Luma mod first",
    "OptiScaler installed": "Luma next to OptiScaler or HelixSR Scaler is untested",
}


def auto_blocker(
    match: Match, overrides: Overrides, game_name: str, dll_name: Optional[str], is64: bool, loader: bool = False
) -> Optional[str]:
    """What speaks against this Luma mod; None when nothing does.

    First what rules an install out, then what only needs a look first (CAUTIONS).
    `loader`: OptiScaler / HelixSR Scaler is in the game. Luma zips can bring
    their own nvngx_dlss.dll, and that combination is untested.
    """
    if needs_dgvoodoo(overrides, game_name):
        return "needs dgVoodoo"
    if not (match.url64 if is64 else match.url32):
        return "no download"
    if dll_name != "dxgi.dll":
        return "not DX10/11/12"
    if match.status == "broken":
        return "broken"
    if match.generic_id:
        return "generic mod"
    if match.status != "done":
        return "work in progress"
    if install_warning(overrides, game_name):
        return "warning"
    if loader:
        return "OptiScaler installed"
    return None


def prefer(renodx: Match, luma: Optional[Match], blocker: Optional[str]) -> bool:
    """Automatic: Luma only where RenoDX has nothing better.

    A RenoDX mod made for the game, or a generic one the RenoDX wiki lists for
    it, wins. Luma wins over a generic RenoDX mod picked only by the game's
    engine, a RenoDX mod without a direct download, and no RenoDX mod at all.

    With no RenoDX mod at all, Luma is the only way to HDR: then it is offered
    with a caution too, and also when the user has to get it (or dgVoodoo).
    """
    if luma is None:
        return False
    if renodx.kind == "none" and blocker:
        by_hand = blocker == "no download" and luma.status == "done" and not luma.downloadable
        return by_hand or blocker == "needs dgVoodoo" or blocker in CAUTIONS
    if blocker:
        return False
    if renodx.kind == "named" and renodx.downloadable:
        return False
    if renodx.kind == "generic" and renodx.reason != "engine detected":
        return False
    return True


def choices(catalog: Catalog) -> List[Dict[str, str]]:
    """Dropdown entries for the "Mod" setting."""
    out = [
        {"id": GENERIC_PREFIX + g.id, "label": f"Luma: Generic {g.title}"}
        for g in catalog.generics.values()
        if g.url64 or g.url32
    ]
    for mod in sorted(catalog.mods, key=lambda m: m.name.lower()):
        suffix = "" if mod.downloadable else " (manual download)"
        out.append({"id": CHOICE_PREFIX + mod.name, "label": f"Luma: {mod.name}{suffix}"})
    return out


# ---------------------------------------------------------------------------
# Release zips
# ---------------------------------------------------------------------------


@dataclass
class Package:
    """A Luma zip unpacked into `root`."""

    root: str
    addon: str  # file name of the add-on, at the root
    reshade: str  # path of the bundled ReShade DLL
    reshade_version: Optional[str]
    files: List[str] = field(default_factory=list)  # everything else to install, "/"-separated, relative to root


def _safe_parts(name: str) -> Optional[List[str]]:
    """The path parts of a zip entry, or None if it would leave the target folder."""
    name = name.replace("\\", "/")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return None
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return parts


def unpack(zip_path: str, dest: str, is64: bool) -> Package:
    """Checks a Luma zip and unpacks it into `dest` (emptied first).

    Raises LumaError unless it has exactly one Luma add-on and a ReShade DLL at
    its root, both for the game's bitness, and only plain files inside it.
    """
    try:
        archive = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as err:
        raise LumaError(f"The Luma download is not a valid zip file ({err}).") from err
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_BYTES:
            raise LumaError("The Luma zip is unexpectedly large.")
        plan = []
        for info in infos:
            if info.is_dir():
                continue
            parts = _safe_parts(info.filename)
            if parts is None:
                raise LumaError(f"The Luma zip contains an unsafe path: {info.filename}")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise LumaError(f"The Luma zip contains a link: {info.filename}")
            if len(parts) > 1 and parts[0].lower() in SKIPPED_DIRS:
                continue
            plan.append((info, parts))
        roots = [parts[0] for _, parts in plan if len(parts) == 1]
        addons = [n for n in roots if n.lower().endswith(ADDON_EXTS) and n.lower().startswith("luma")]
        if len(addons) != 1:
            raise LumaError("The zip does not contain exactly one Luma add-on.")
        reshade = next((n for n in roots if n.lower() == RESHADE_NAME), None)
        if not reshade:
            raise LumaError("The zip does not contain Luma's ReShade (dxgi.dll).")
        seen = set()
        for info, parts in plan:
            rel = "/".join(parts)
            if rel.lower() in seen:
                raise LumaError(f"The Luma zip contains {rel} twice.")
            seen.add(rel.lower())
            target = os.path.join(dest, *parts)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
    bits = "64" if is64 else "32"
    for name, what in ((addons[0], "add-on"), (reshade, "ReShade")):
        info = pe.parse(os.path.join(dest, name))
        if info is None or not info.is_dll:
            raise LumaError(f"The Luma {what} ({name}) is not a valid DLL.")
        if info.is64 != is64:
            raise LumaError(
                f"The Luma {what} is {'64' if info.is64 else '32'}-bit, but the game is {bits}-bit. "
                f"Pick the {bits}-bit Luma mod under Advanced options."
            )
    reshade_path = os.path.join(dest, reshade)
    if gameinfo.identify_dll(reshade_path) != "ReShade":
        raise LumaError("The dxgi.dll in the Luma zip is not ReShade.")
    files = sorted("/".join(parts) for _, parts in plan if "/".join(parts) not in (addons[0], reshade))
    return Package(root=dest, addon=addons[0], reshade=reshade_path, reshade_version=pe.file_version(reshade_path), files=files)
