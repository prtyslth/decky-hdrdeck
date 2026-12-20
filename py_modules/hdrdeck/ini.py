"""Line-preserving editor for ReShade.ini (keeps user settings and comments)."""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")


class IniFile:
    def __init__(self, text: str = "") -> None:
        self.newline = "\r\n" if "\r\n" in text else "\n"
        if text.startswith("﻿"):
            text = text[1:]
        self.lines: List[str] = text.splitlines()

    def _section_range(self, section: str) -> Optional[Tuple[int, int]]:
        start = None
        for i, line in enumerate(self.lines):
            m = _SECTION_RE.match(line)
            if not m:
                continue
            if start is not None:
                return start, i
            if m.group(1).strip().lower() == section.lower():
                start = i
        return (start, len(self.lines)) if start is not None else None

    def _key_index(self, section: str, key: str) -> Optional[int]:
        rng = self._section_range(section)
        if rng is None:
            return None
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=", re.IGNORECASE)
        for i in range(rng[0] + 1, rng[1]):
            if pattern.match(self.lines[i]):
                return i
        return None

    def get(self, section: str, key: str) -> Optional[str]:
        idx = self._key_index(section, key)
        if idx is None:
            return None
        return self.lines[idx].split("=", 1)[1].strip()

    def set(self, section: str, key: str, value: str, overwrite: bool = True) -> bool:
        """Sets a value. Returns True if the file content changed."""
        idx = self._key_index(section, key)
        line = f"{key}={value}"
        if idx is not None:
            if not overwrite or self.lines[idx] == line:
                return False
            self.lines[idx] = line
            return True
        rng = self._section_range(section)
        if rng is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.extend([f"[{section}]", line])
            return True
        insert_at = rng[1]
        while insert_at > rng[0] + 1 and not self.lines[insert_at - 1].strip():
            insert_at -= 1
        self.lines.insert(insert_at, line)
        return True

    def remove(self, section: str, key: str) -> bool:
        """Deletes a key. Returns True if the file content changed."""
        idx = self._key_index(section, key)
        if idx is None:
            return False
        del self.lines[idx]
        return True

    def text(self) -> str:
        return self.newline.join(self.lines) + self.newline


def update_file(path: str, values: Dict[str, Dict[str, str]], overwrite: bool = False) -> bool:
    """Applies `values` ({section: {key: value}}) to an ini file; creates it if missing."""
    text = ""
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            text = fh.read()
    ini = IniFile(text)
    changed = False
    for section, keys in values.items():
        for key, value in keys.items():
            changed = ini.set(section, key, str(value), overwrite=overwrite) or changed
    if changed or not os.path.isfile(path):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(ini.text())
    return changed
