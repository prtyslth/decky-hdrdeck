"""Small shared helpers: JSON persistence, hashing, case-insensitive paths."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from typing import Any, Dict, Iterable, List, Optional

try:  # unicodedata is a C extension; the Decky build normally ships it.
    import unicodedata as _ud
except Exception:  # pragma: no cover - defensive
    _ud = None


def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save_json(path: str, data: Any) -> None:
    """Atomic write so a crash never leaves a half-written state file."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_case_insensitive(directory: str, name: str) -> Optional[str]:
    """Returns the real path of `name` inside `directory`, ignoring case.

    Windows games (and Wine) treat file names case-insensitively, so a game
    shipping DXGI.dll must be treated as "dxgi.dll is taken".
    """
    exact = os.path.join(directory, name)
    if os.path.lexists(exact):
        return exact
    lowered = name.lower()
    try:
        for entry in os.listdir(directory):
            if entry.lower() == lowered:
                return os.path.join(directory, entry)
    except OSError:
        return None
    return None


def list_case_insensitive(directory: str, names: Iterable[str]) -> Dict[str, str]:
    """Maps each lower-cased wanted name that exists to its real file name."""
    wanted = {n.lower() for n in names}
    found: Dict[str, str] = {}
    try:
        for entry in os.listdir(directory):
            if entry.lower() in wanted:
                found[entry.lower()] = entry
    except OSError:
        pass
    return found


_TRADEMARKS = re.compile("[™®©]")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_ROMAN = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
    "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15, "xvi": 16, "xvii": 17, "xviii": 18,
}


def fold(text: str) -> str:
    """Lower-cases, strips trademark symbols and diacritics."""
    text = _TRADEMARKS.sub("", text or "").translate(_QUOTES)
    if _ud is not None:
        text = "".join(c for c in _ud.normalize("NFKD", text) if not _ud.combining(c))
    return text.lower()


def name_tokens(text: str) -> List[str]:
    """Word tokens used for game-name matching ("&" becomes "and")."""
    text = fold(text).replace("&", " and ").replace("'", "")
    return [t for t in re.split(r"[^a-z0-9]+", text) if t]


def normalize_name(text: str) -> str:
    """Letters and digits only, e.g. "ELDEN RING™" -> "eldenring"."""
    return "".join(name_tokens(text))


def is_sequel_token(token: str) -> bool:
    return token.isdigit() or token in _ROMAN


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"
