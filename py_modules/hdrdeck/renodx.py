"""RenoDX mod catalog: parsing the official wiki mod list and matching games.

Primary source is the RenoDX wiki "Mods" page (markdown, fetched raw). If that
cannot be parsed, the JSON database maintained by RHI is used instead. RHI's
remote manifest is used (optionally) for game-name fix-ups and per-game
overrides, the same way RHI uses it on Windows.
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .net import Http
from .util import load_json, name_tokens, normalize_name, save_json

WIKI_URL = "https://raw.githubusercontent.com/wiki/clshortfuse/renodx/Mods.md"
WIKI_PAGE = "https://github.com/clshortfuse/renodx/wiki/Mods"
RHI_DB_URL = "https://raw.githubusercontent.com/RankFTW/rhi-repo/main/database/RenoDXdb.json"
RHI_MANIFEST_URL = "https://raw.githubusercontent.com/RankFTW/RHI/main/manifest.json"
# RHI's per-game setup for the generic "Unreal Engine Extended" mod (how RHI configures it on Windows)
RHI_UNREAL_URL = "https://raw.githubusercontent.com/RankFTW/rhi-repo/main/database/RenoDXdb-unreal.json"

REFRESH_INTERVAL = 6 * 3600
RETRY_INTERVAL = 120  # after a failed refresh
FETCH_TIMEOUT = 20.0

DEFAULT_GENERICS = {
    "ue-extended": ("Unreal Engine Extended", "https://marat569.github.io/renodx/renodx-ue-extended.addon64", None),
    "unrealengine": ("Unreal Engine (legacy)", "https://clshortfuse.github.io/renodx/renodx-unrealengine.addon64", None),
    "unityengine": (
        "Unity Engine",
        "https://notvoosh.github.io/renodx-unity/renodx-unityengine.addon64",
        "https://notvoosh.github.io/renodx-unity/renodx-unityengine.addon32",
    ),
    "sourceengine": (
        "Source Engine",
        "https://github.com/CommandGenius/renodx/releases/download/snapshot/renodx-sourceengine.addon64",
        "https://github.com/CommandGenius/renodx/releases/download/snapshot/renodx-sourceengine.addon32",
    ),
}

# Words that may follow a title without making it a different game.
EDITION_WORDS = {
    "goty", "game", "of", "the", "year", "edition", "definitive", "enhanced", "complete", "deluxe",
    "directors", "director", "cut", "ultimate", "anniversary", "gold", "premium", "standard", "digital",
    "special", "collectors", "collector", "extended", "full", "version", "hd", "pc", "steam", "and",
}


@dataclass
class Mod:
    name: str
    maintainer: str = ""
    status: str = "done"  # "done" | "wip"
    notes: str = ""
    url64: Optional[str] = None
    url32: Optional[str] = None
    nexus: Optional[str] = None
    discord: Optional[str] = None
    page: Optional[str] = None

    @property
    def downloadable(self) -> bool:
        return bool(self.url64 or self.url32)


@dataclass
class GenericMod:
    id: str
    title: str
    url64: Optional[str] = None
    url32: Optional[str] = None
    games: List[Dict[str, str]] = field(default_factory=list)  # {"name", "status", "notes"}


@dataclass
class Catalog:
    mods: List[Mod] = field(default_factory=list)
    generics: Dict[str, GenericMod] = field(default_factory=dict)
    source: str = "none"
    fetched_at: float = 0.0
    _index: Optional["_Index"] = field(default=None, init=False, repr=False, compare=False)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mods": [asdict(m) for m in self.mods],
            "generics": {k: asdict(v) for k, v in self.generics.items()},
            "source": self.source,
            "fetched_at": self.fetched_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Catalog":
        cat = cls(source=data.get("source", "cache"), fetched_at=float(data.get("fetched_at") or 0))
        known = set(Mod.__dataclass_fields__)
        cat.mods = [Mod(**{k: v for k, v in m.items() if k in known}) for m in data.get("mods", [])]
        for key, g in (data.get("generics") or {}).items():
            cat.generics[key] = GenericMod(
                id=g.get("id", key), title=g.get("title", key), url64=g.get("url64"), url32=g.get("url32"), games=g.get("games") or []
            )
        return cat

    @property
    def index(self) -> "_Index":
        """Lookup tables for matching, built once per catalog."""
        if self._index is None:
            self._index = _Index(self)
        return self._index

    def find_mod(self, name: str) -> Optional[Mod]:
        idx = self.index
        norm = normalize_name(name)
        # Exact title, then ignoring case/punctuation, then ignoring "(DX10)"-style suffixes.
        return idx.by_name.get(name) or idx.by_norm.get(norm) or idx.by_norm_no_paren.get(norm)

    def with_default_generics(self) -> "Catalog":
        for key, (title, u64, u32) in DEFAULT_GENERICS.items():
            g = self.generics.get(key)
            if g is None:
                self.generics[key] = GenericMod(id=key, title=title, url64=u64, url32=u32)
            else:
                g.url64 = g.url64 or u64
                g.url32 = g.url32 or u32
        return self


# ---------------------------------------------------------------------------
# Wiki parsing
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.*?)\s*#*\s*$")
_BADGE_RE = re.compile(r"\[!\[([^\]]*)\]\([^)]*\)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)")
_ADDON_URL_RE = re.compile(r"\((https?://[^)\s]+?\.addon(?:64|32))\)")
_ADDON_ID_RE = re.compile(r"renodx-(.+?)\.addon(?:64|32)$", re.IGNORECASE)
_STATUS_NOTE_RE = re.compile(r"\]\(#\s*\"([^\"]*)\"\)")


def _clean(text: str) -> str:
    text = text.replace("\\|", "|")
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _BADGE_RE.sub("", text)
    text = _LINK_RE.sub(lambda m: m.group(1), text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("**", "").replace("__", "")
    text = html.unescape(text).replace("’", "'").replace("‘", "'")
    text = re.sub(r"[ \t]+", " ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _split_row(line: str) -> List[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    placeholder = "\x00"
    return [c.replace(placeholder, "\\|").strip() for c in line.replace("\\|", placeholder).split("|")]


def _is_separator(cells: List[str]) -> bool:
    return all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c) and any(cells)


def _status(cell: str) -> Tuple[str, str]:
    status = "wip" if ":construction:" in cell or "\U0001f6a7" in cell else "done"
    note_match = _STATUS_NOTE_RE.search(cell)
    note = note_match.group(1).strip() if note_match else ""
    rest = re.sub(r"\[?:(white_check_mark|construction):\]?(\(#[^)]*\))?", "", cell)
    rest = _clean(rest.replace("✅", "").replace("\U0001f6a7", ""))
    if rest and not note:
        note = rest
    return status, note


def _named_row(cells: List[str], header: List[str]) -> Optional[Mod]:
    def col(*names: str) -> Optional[int]:
        for i, h in enumerate(header):
            if any(n in h for n in names):
                return i
        return None

    name_cell = cells[0]
    page = None
    link = _LINK_RE.search(name_cell)
    if link and link.group(2).startswith("http"):
        page = link.group(2)
    name = _clean(name_cell)
    if not name:
        return None
    mod = Mod(name=name, page=page)
    mi = col("maintainer", "author")
    if mi is not None and mi < len(cells):
        mod.maintainer = _clean(cells[mi])
    li = col("link", "download")
    link_cells = [cells[li]] if li is not None and li < len(cells) else cells
    for cell in link_cells:
        for alt, href in _BADGE_RE.findall(cell):
            _assign_link(mod, alt, href)
        for text, href, _ in _LINK_RE.findall(_BADGE_RE.sub("", cell)):
            _assign_link(mod, text, href)
    si = col("status")
    if si is not None and si < len(cells):
        mod.status, mod.notes = _status(cells[si])
    for i, cell in enumerate(cells):
        if i in (0, mi, li, si) or not cell.strip():
            continue
        extra = _clean(cell)
        if extra:
            mod.notes = (mod.notes + "\n" + extra).strip() if mod.notes else extra
    return mod


def _assign_link(mod: Mod, label: str, href: str) -> None:
    lower = href.lower()
    if lower.endswith(".addon32"):
        mod.url32 = mod.url32 or href
    elif lower.endswith(".addon64") or lower.endswith(".addon"):
        mod.url64 = mod.url64 or href
    elif "nexusmods.com" in lower:
        mod.nexus = mod.nexus or href
    elif "discord.gg" in lower or "discord.com" in lower:
        mod.discord = mod.discord or href
    elif lower.startswith("http") and not mod.page:
        mod.page = href


def parse_wiki(markdown: str) -> Catalog:
    catalog = Catalog(source="wiki")
    area = "intro"
    generic: Optional[GenericMod] = None
    pending_generic_links = False
    in_code = False
    header: Optional[List[str]] = None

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
            level, title = len(heading.group(1)), heading.group(2)
            lowered = _clean(title).lower()
            if level == 1:
                if lowered.startswith("list"):
                    area = "named"
                elif "related" in lowered or "deprecated" in lowered:
                    area = "skip"
                elif area != "intro":
                    area = "skip"
                generic = None
                continue
            if level == 2 and "multi-game" in lowered:
                area = "generic"
                generic = None
                continue
            if area == "generic" and level >= 3:
                generic = _start_generic(catalog, title)
                pending_generic_links = generic is None or not (generic.url64 or generic.url32)
            continue

        if area == "generic" and pending_generic_links and line.strip() and not line.lstrip().startswith("|"):
            urls = _ADDON_URL_RE.findall(line)
            if urls:
                generic = _start_generic(catalog, None, urls, generic)
            pending_generic_links = False
            continue

        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = _split_row(line)
        if header is None:
            header = [_clean(c).lower() for c in cells]
            continue
        if _is_separator(cells):
            continue
        if area == "named" and any("link" in h for h in header):
            mod = _named_row(cells, header)
            if mod:
                catalog.mods.append(mod)
        elif area == "generic" and generic is not None:
            name = _clean(cells[0]) if cells else ""
            if not name:
                continue
            status, note = _status(cells[1]) if len(cells) > 1 else ("done", "")
            notes = _clean(cells[2]) if len(cells) > 2 else ""
            generic.games.append({"name": name, "status": status, "notes": notes or note})
    return catalog.with_default_generics()


def _start_generic(
    catalog: Catalog, title: Optional[str], urls: Optional[List[str]] = None, current: Optional[GenericMod] = None
) -> Optional[GenericMod]:
    if urls is None:
        urls = _ADDON_URL_RE.findall(title or "")
    clean_title = _clean(title) if title else (current.title if current else "")
    if not urls:
        # Title without links: links follow on the next line.
        return GenericMod(id="", title=clean_title)
    m = _ADDON_ID_RE.search(urls[0].rsplit("/", 1)[-1])
    key = m.group(1).lower() if m else normalize_name(clean_title)
    g = catalog.generics.get(key) or GenericMod(id=key, title=clean_title)
    if current and current.games and not g.games:
        g.games = current.games
    for url in urls:
        if url.lower().endswith(".addon32"):
            g.url32 = g.url32 or url
        else:
            g.url64 = g.url64 or url
    if key == "unrealengine" and "legacy" not in g.title.lower():
        g.title = "Unreal Engine (legacy)"
    catalog.generics[key] = g
    return g


def parse_rhi_db(text: str) -> Catalog:
    catalog = Catalog(source="rhi-db")
    for entry in json.loads(text):
        name = (entry.get("name") or "").strip()
        if not name:
            continue
        catalog.mods.append(
            Mod(
                name=name,
                maintainer=(entry.get("author") or "").strip(),
                status="wip" if (entry.get("status") or "").lower() == "wip" else "done",
                notes=(entry.get("notes") or "").strip(),
                url64=entry.get("snapshotUrl") if str(entry.get("snapshotUrl") or "").endswith(".addon64") else None,
                url32=entry.get("snapshotUrl32"),
                nexus=entry.get("nexusUrl"),
                discord=entry.get("discordUrl"),
                page=entry.get("discussionUrl"),
            )
        )
    return catalog.with_default_generics()


# ---------------------------------------------------------------------------
# RHI manifest overrides
# ---------------------------------------------------------------------------


_UPGRADE_SIZES = {"output size": "1", "output ratio": "2", "any size": "3"}
_DIRECT_KEYS = {"proxy_revert_state", "forceborderless", "preventfullscreen", "settingsmode", "set_path", "fxupgraderender"}


def parse_ue_upgrades(text: Optional[str]) -> Dict[str, str]:
    """RHI's "Upgrades" notation into [renodx] keys.

    "`B8G8R8A8_TYPELESS` `Output Size`" -> {"Upgrade_B8G8R8A8_TYPELESS": "1"};
    "`Proxy_Revert_State` `1`" -> {"Proxy_Revert_State": "1"}.
    """
    tokens = [t.strip() for t in re.findall(r"`([^`]*)`", text or "") if t.strip()]
    result: Dict[str, str] = {}
    i = 0
    while i + 1 < len(tokens):
        key, raw = tokens[i], tokens[i + 1].lower()
        value = _UPGRADE_SIZES.get(raw) or (raw if raw.isdigit() else None)
        if value is None:
            i += 1
            continue
        key = key.replace(" ", "_")
        if not key.lower().startswith("upgrade_") and key.lower() not in _DIRECT_KEYS:
            key = "Upgrade_" + key
        result[key] = value
        i += 2
    return result


class Overrides:
    """Per-game fix-ups from RHI's public manifest.json (keyed by game name)."""

    FIELDS = (
        "wikiNameOverrides", "wikiUnlinks", "blacklist", "blacklistPrefixes", "installPathOverrides",
        "graphicsApiOverrides", "dllNameOverrides", "snapshotOverrides", "thirtyTwoBitGames",
        "sixtyFourBitGames", "renodxIniOverrides", "gameNotes", "installWarnings", "forceExternalOnly",
        "legacyReShadeVersions", "noUeExtendedGames", "reshadeGameInfo",
        # Luma (see luma.py)
        "lumaNameOverrides", "lumaRequiresDgVoodoo", "lumaGameNotes",
    )

    def __init__(self, data: Optional[Dict[str, Any]] = None, unreal: Optional[List[Dict[str, Any]]] = None) -> None:
        self.raw = data or {}
        self.unreal = unreal or []
        self._unreal: Dict[str, Dict[str, Any]] = {}
        for entry in self.unreal:
            if isinstance(entry, dict) and isinstance(entry.get("Name"), str):
                self._unreal.setdefault(normalize_name(entry["Name"]), entry)
        self._index: Dict[str, Dict[str, Any]] = {}
        for name in self.FIELDS:
            value = self.raw.get(name)
            if isinstance(value, list):
                value = {v: True for v in value if isinstance(v, str)}
            if not isinstance(value, dict):
                value = {}
            index = {}
            for k, v in value.items():
                index[k] = v
                index.setdefault("\x00" + normalize_name(k), v)
            self._index[name] = index

    def get(self, field_name: str, game: str) -> Any:
        index = self._index.get(field_name, {})
        if game in index:
            return index[game]
        return index.get("\x00" + normalize_name(game))

    def blacklisted(self, game: str) -> bool:
        if self.get("blacklist", game):
            return True
        prefixes = self.raw.get("blacklistPrefixes") or []
        return any(isinstance(p, str) and game.lower().startswith(p.lower()) for p in prefixes)

    def bits(self, game: str) -> Optional[int]:
        if self.get("thirtyTwoBitGames", game):
            return 32
        if self.get("sixtyFourBitGames", game):
            return 64
        return None

    def ue_extended_setup(self, game: str) -> Optional[Dict[str, Any]]:
        """How RHI sets up "Unreal Engine Extended" for this game, or None if it is not listed.

        {"path": "game" | "sdr", "settings": {[renodx] key: value}, "comment": str, "method": str}
        "game" = the game's own HDR output (Set_Path=0, in-game HDR on);
        "sdr"  = RenoDX turns the SDR output into HDR (Set_Path=1, in-game HDR off).
        RHI's "ini" method turns HDR on through Engine.ini, which HDRDeck does not edit,
        so those games use the SDR path here.
        """
        entry = self._unreal.get(normalize_name(game))
        if not entry:
            return None
        method = str(entry.get("Method") or "").lower()
        path = "game" if method == "native" else "sdr"
        settings = {"Set_Path": "0" if path == "game" else "1"}
        settings.update(parse_ue_upgrades(entry.get("Upgrades")))
        settings["Set_Path"] = "0" if path == "game" else "1"
        return {"path": path, "settings": settings, "comment": str(entry.get("Comments") or ""), "method": method or "default"}

    def note(self, field_name: str, game: str) -> str:
        value = self.get(field_name, game)
        if isinstance(value, dict):
            return str(value.get("notes") or "")
        return str(value or "")


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


@dataclass
class Match:
    kind: str = "none"  # "named" | "generic" | "none"
    mod_name: Optional[str] = None
    generic_id: Optional[str] = None
    title: str = "No RenoDX mod"
    maintainer: str = ""
    status: str = ""
    notes: str = ""
    url64: Optional[str] = None
    url32: Optional[str] = None
    nexus: Optional[str] = None
    discord: Optional[str] = None
    page: Optional[str] = None
    reason: str = ""
    manual: bool = False

    @property
    def downloadable(self) -> bool:
        return bool(self.url64 or self.url32)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["downloadable"] = self.downloadable
        return data


def _aliases(name: str) -> List[str]:
    out = [name]
    no_paren = re.sub(r"\s*\([^)]*\)", "", name).strip()
    if no_paren and no_paren != name:
        out.append(no_paren)
    for base in (name, no_paren):
        for part in re.split(r"\s+&\s+|\s+and\s+(?=[A-Z0-9])", base):
            part = re.sub(r"\s*\([^)]*\)", "", part).strip(" -:")
            if part and part not in out and len(name_tokens(part)) >= 2:
                out.append(part)
        dash = re.split(r"\s+-\s+", base, maxsplit=1)
        if len(dash) == 2 and dash[0] not in out and len(name_tokens(dash[0])) >= 2:
            out.append(dash[0])
    return out


def _core(tokens: List[str]) -> List[str]:
    """Drops trailing edition words: "Code Vein GOTY Edition" -> ["code", "vein"]."""
    core = list(tokens)
    while core and core[-1] in EDITION_WORDS:
        core.pop()
    return core


def _rank(mod: Mod) -> Tuple[int, int]:
    return (1 if mod.downloadable else 0, 1 if mod.status == "done" else 0)


class _Index:
    """Pre-computed name tables so matching a whole library stays fast."""

    def __init__(self, catalog: "Catalog") -> None:
        self.by_name: Dict[str, Mod] = {}
        self.by_norm: Dict[str, Mod] = {}
        self.by_norm_no_paren: Dict[str, Mod] = {}
        self.exact: Dict[str, List[Mod]] = {}
        self.variant: Dict[str, List[Mod]] = {}
        self.core: Dict[Tuple[str, ...], List[Tuple[int, Mod]]] = {}
        self.generic: Dict[str, Dict[str, Dict[str, str]]] = {}
        for mod in catalog.mods:
            self.by_name.setdefault(mod.name, mod)
            self.by_norm.setdefault(normalize_name(mod.name), mod)
            self.by_norm_no_paren.setdefault(normalize_name(re.sub(r"\([^)]*\)", "", mod.name)), mod)
            for i, alias in enumerate(_aliases(mod.name)):
                table = self.exact if i == 0 else self.variant
                table.setdefault(normalize_name(alias), []).append(mod)
                tokens = name_tokens(alias)
                self.core.setdefault(tuple(_core(tokens)), []).append((len(tokens), mod))
        for key, generic in catalog.generics.items():
            table = self.generic.setdefault(key, {})
            for entry in generic.games:
                for alias in _aliases(entry["name"]):
                    table.setdefault(normalize_name(alias), entry)


def find_named(game_names: Iterable[str], catalog: "Catalog") -> Tuple[Optional[Mod], str]:
    names = [n for n in game_names if n]
    if not names:
        return None, ""
    idx = catalog.index
    norms = [normalize_name(n) for n in names]
    for level, table in (("exact name", idx.exact), ("name variant", idx.variant)):
        for norm in norms:
            hits = table.get(norm)
            if hits:
                return max(hits, key=_rank), level

    gcore = tuple(_core(name_tokens(names[0])))
    if len("".join(gcore)) < 4:
        return None, ""
    best: Optional[Tuple[int, Mod]] = None
    for score, mod in idx.core.get(gcore, ()):
        if best is None or score > best[0] or (score == best[0] and _rank(mod) > _rank(best[1])):
            best = (score, mod)
    if best:
        return best[1], "edition variant"
    return None, ""


def _generic_entry(game_names: Iterable[str], generic: GenericMod, catalog: "Catalog") -> Optional[Dict[str, str]]:
    table = catalog.index.generic.get(generic.id) or {}
    for name in game_names:
        if name:
            entry = table.get(normalize_name(name))
            if entry:
                return entry
    return None


def _from_mod(mod: Mod, reason: str) -> Match:
    return Match(
        kind="named", mod_name=mod.name, title=mod.name, maintainer=mod.maintainer, status=mod.status,
        notes=mod.notes, url64=mod.url64, url32=mod.url32, nexus=mod.nexus, discord=mod.discord,
        page=mod.page, reason=reason,
    )


def _from_generic(generic: GenericMod, entry: Optional[Dict[str, str]], reason: str) -> Match:
    return Match(
        kind="generic", generic_id=generic.id, title=f"Generic: {generic.title}",
        status=(entry or {}).get("status", ""), notes=(entry or {}).get("notes", ""),
        url64=generic.url64, url32=generic.url32, page=WIKI_PAGE, reason=reason,
    )


def match_game(
    game_name: str,
    installdir: str,
    engine: str,
    catalog: Catalog,
    overrides: Overrides,
    choice: Optional[str] = None,
) -> Match:
    """Finds the RenoDX mod for a game. `choice` is the user's manual pick."""
    names = [game_name, installdir]
    result: Optional[Match] = None

    if choice and choice != "auto":
        if choice == "none":
            return Match(reason="disabled by you", manual=True)
        if choice == "keep":  # the user's own RenoDX mod stays in place, HDRDeck installs none
            return Match(reason="keeping your own", manual=True)
        if choice.startswith("generic:"):
            generic = catalog.generics.get(choice[8:])
            if generic:
                result = _from_generic(generic, _generic_entry(names, generic, catalog), "chosen by you")
        elif choice.startswith("named:"):
            mod = catalog.find_mod(choice[6:])
            if mod:
                result = _from_mod(mod, "chosen by you")
        if result:
            result.manual = True

    if result is None:
        mapped = overrides.get("wikiNameOverrides", game_name)
        if isinstance(mapped, str) and mapped:
            mod = catalog.find_mod(mapped)
            if mod:
                result = _from_mod(mod, "RHI name mapping")
        if result is None and not overrides.get("wikiUnlinks", game_name):
            mod, level = find_named(names, catalog)
            if mod:
                result = _from_mod(mod, level)

    unreal_id = "unrealengine" if overrides.get("noUeExtendedGames", game_name) else "ue-extended"
    if result is None:
        for generic in catalog.generics.values():
            entry = _generic_entry(names, generic, catalog)
            if not entry or not (generic.url64 or generic.url32):
                continue
            if generic.id == "unrealengine" and unreal_id == "ue-extended" and "ue-extended" in catalog.generics:
                # The wiki now files the old generic Unreal mod under "Legacy";
                # UE-Extended supersedes it (RHI does the same).
                extended = catalog.generics["ue-extended"]
                legacy_note = f"Wiki notes for the legacy Unreal mod: {entry['notes']}" if entry.get("notes") else ""
                result = _from_generic(extended, {"status": entry.get("status", ""), "notes": legacy_note}, "listed on the wiki")
            else:
                result = _from_generic(generic, entry, "listed on the wiki")
            break

    if result is None:
        generic_id = None
        if engine == "unreal":
            generic_id = unreal_id
        elif engine == "unity":
            generic_id = "unityengine"
        generic = catalog.generics.get(generic_id or "")
        if generic:
            result = _from_generic(generic, _generic_entry(names, generic, catalog), "engine detected")

    result = result or Match(reason="no mod found")

    snap = overrides.get("snapshotOverrides", game_name)
    if isinstance(snap, str) and snap.startswith("http") and not result.manual and result.kind != "none":
        if snap.lower().endswith(".addon32"):
            result.url32 = snap
        else:
            result.url64 = snap
        for generic in catalog.generics.values():
            if snap in (generic.url64, generic.url32) and result.generic_id != generic.id:
                result.kind, result.generic_id, result.title = "generic", generic.id, f"Generic: {generic.title}"
                result.mod_name = None
    external = overrides.get("forceExternalOnly", game_name)
    if isinstance(external, dict) and external.get("url") and result.kind == "named" and not result.manual:
        # RHI marks these as "download from the mod page only" (e.g. Nexus).
        result.url64 = result.url32 = None
        result.page = external.get("url")
    extra_note = overrides.note("gameNotes", game_name)
    if extra_note and extra_note not in result.notes:
        result.notes = (result.notes + "\n\n" + extra_note).strip()
    return result


# ---------------------------------------------------------------------------
# Fetching + caching
# ---------------------------------------------------------------------------


class CatalogStore:
    """Fetches and caches the mod catalogs (RenoDX, Luma) and (optionally) RHI's manifest."""

    def __init__(self, cache_dir: str, http: Http, logger=None, use_manifest: bool = True) -> None:
        self.cache_dir = cache_dir
        self.http = http
        self.log = logger
        self.use_manifest = use_manifest
        os.makedirs(cache_dir, exist_ok=True)
        self.catalog = Catalog.from_dict(load_json(self._path("catalog.json"), {})).with_default_generics()
        # Luma's mod list (luma.py); a cache from before HDRDeck knew Luma has none, so it is stale.
        self.luma = Catalog.from_dict(load_json(self._path("luma.json"), {}))
        manifest = load_json(self._path("rhi-manifest.json"), {})
        manifest = manifest if isinstance(manifest, dict) else {}
        self._manifest_overrides = Overrides(manifest.get("data"), manifest.get("unreal"))
        self._no_overrides = Overrides(None)
        self.manifest_fetched_at = float(manifest.get("fetched_at") or 0)
        self.last_error = ""
        self.last_attempt = 0.0

    def _path(self, name: str) -> str:
        return os.path.join(self.cache_dir, name)

    @property
    def overrides(self) -> Overrides:
        return self._manifest_overrides if self.use_manifest else self._no_overrides

    def _catalog_stale(self, now: float) -> bool:
        return not self.catalog.mods or now - self.catalog.fetched_at > REFRESH_INTERVAL

    def _manifest_stale(self, now: float) -> bool:
        if not self.use_manifest:
            return False
        if not self._manifest_overrides.unreal:
            return True  # cache from a version without the Unreal database
        return now - self.manifest_fetched_at > REFRESH_INTERVAL

    def _luma_stale(self, now: float) -> bool:
        return not self.luma.mods or now - self.luma.fetched_at > REFRESH_INTERVAL

    def stale(self) -> bool:
        now = time.time()
        return self._catalog_stale(now) or self._manifest_stale(now) or self._luma_stale(now)

    def should_refresh(self) -> bool:
        """Stale and not tried very recently (avoids hammering when offline)."""
        return self.stale() and time.time() - self.last_attempt > RETRY_INTERVAL

    async def _fetch_catalog(self, errors: List[str]) -> Optional[Catalog]:
        try:
            _, text = await self.http.get_text(WIKI_URL, timeout=FETCH_TIMEOUT)
            parsed = parse_wiki(text)
            if len(parsed.mods) >= 20:
                return parsed
            errors.append(f"wiki parse returned only {len(parsed.mods)} mods")
        except Exception as err:
            errors.append(f"wiki: {err}")
        try:
            _, text = await self.http.get_text(RHI_DB_URL, timeout=FETCH_TIMEOUT)
            return parse_rhi_db(text)
        except Exception as err:
            errors.append(f"RHI database: {err}")
        return None

    async def _fetch_luma(self, errors: List[str]) -> Optional[Catalog]:
        from . import luma  # luma.py builds on this module

        try:
            _, text = await self.http.get_text(luma.WIKI_URL, timeout=FETCH_TIMEOUT)
            parsed = luma.parse_wiki(text)
            if len(parsed.mods) >= 10:
                return parsed
            errors.append(f"Luma wiki parse returned only {len(parsed.mods)} mods")
        except Exception as err:
            errors.append(f"Luma wiki: {err}")
        return None

    async def _fetch_manifest(self, errors: List[str]) -> Optional[Dict[str, Any]]:
        """RHI's manifest plus its Unreal Engine Extended database: {"data": ..., "unreal": [...]}."""
        data: Optional[Dict[str, Any]] = None
        try:
            _, text = await self.http.get_text(RHI_MANIFEST_URL, timeout=FETCH_TIMEOUT)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                data = parsed
            else:
                errors.append("RHI manifest: unexpected format")
        except Exception as err:
            errors.append(f"RHI manifest: {err}")
        if data is None:
            return None
        unreal = list(self._manifest_overrides.unreal)  # keep the cached copy if this download fails
        try:
            _, text = await self.http.get_text(RHI_UNREAL_URL, timeout=FETCH_TIMEOUT)
            parsed = json.loads(text)
            if isinstance(parsed, list):
                unreal = parsed
        except Exception as err:
            errors.append(f"RHI Unreal database: {err}")
        return {"data": data, "unreal": unreal}

    async def refresh(self, force: bool = False) -> bool:
        """Re-downloads what is stale (everything with `force`). Returns True if anything changed.

        Each list is kept on its own: a failed download leaves its cached copy in place.
        """
        now = time.time()
        if not force and not self.stale():
            return False
        self.last_attempt = now
        errors: List[str] = []

        async def skip() -> None:
            return None

        catalog, manifest, luma_catalog = await asyncio.gather(
            self._fetch_catalog(errors) if force or self._catalog_stale(now) else skip(),
            self._fetch_manifest(errors) if self.use_manifest and (force or self._manifest_stale(now)) else skip(),
            self._fetch_luma(errors) if force or self._luma_stale(now) else skip(),
        )
        changed = False
        if luma_catalog is not None:
            luma_catalog.fetched_at = time.time()
            self.luma = luma_catalog
            save_json(self._path("luma.json"), luma_catalog.to_dict())
            changed = True
        if catalog is not None:
            catalog.fetched_at = time.time()
            self.catalog = catalog
            save_json(self._path("catalog.json"), catalog.to_dict())
            changed = True
        if manifest is not None:
            self._manifest_overrides = Overrides(manifest["data"], manifest["unreal"])
            self.manifest_fetched_at = time.time()
            save_json(self._path("rhi-manifest.json"), {"fetched_at": self.manifest_fetched_at, **manifest})
            changed = True
        self.last_error = "; ".join(errors)
        if self.log and errors:
            self.log.warning("Catalog refresh problems: %s", self.last_error)
        return changed

    def summary(self) -> Dict[str, Any]:
        return {
            "mods": len(self.catalog.mods),
            "source": self.catalog.source,
            "fetched_at": self.catalog.fetched_at,
            "manifest_fetched_at": self.manifest_fetched_at,
            "luma_mods": len(self.luma.mods),
            "luma_fetched_at": self.luma.fetched_at,
            "error": self.last_error,
        }

    def mod_choices(self) -> List[Dict[str, str]]:
        choices = [{"id": f"generic:{g.id}", "label": f"Generic: {g.title}"} for g in self.catalog.generics.values() if g.url64 or g.url32]
        for mod in sorted(self.catalog.mods, key=lambda m: m.name.lower()):
            suffix = "" if mod.downloadable else " (manual download)"
            choices.append({"id": f"named:{mod.name}", "label": mod.name + suffix})
        from . import luma

        return choices + luma.choices(self.luma)
