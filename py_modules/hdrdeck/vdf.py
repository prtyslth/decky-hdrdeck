"""Minimal parser for Valve's KeyValues formats: text (.vdf / .acf) and binary (shortcuts.vdf)."""

from __future__ import annotations

import struct
from typing import Any, Dict, Iterator, Optional, Tuple

_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def _tokens(text: str) -> Iterator[Tuple[str, str]]:
    """Yields ("str", value), ("open", "{") or ("close", "}")."""
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "/" and text.startswith("//", i):
            nl = text.find("\n", i)
            i = n if nl < 0 else nl + 1
        elif c == "{":
            yield "open", c
            i += 1
        elif c == "}":
            yield "close", c
            i += 1
        elif c == '"':
            i += 1
            buf = []
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append(_ESCAPES.get(nxt, "\\" + nxt))
                    i += 2
                    continue
                buf.append(text[i])
                i += 1
            i += 1  # closing quote
            yield "str", "".join(buf)
        elif c == "[":
            # Conditionals like [$WIN32] are ignored.
            end = text.find("]", i)
            i = n if end < 0 else end + 1
        else:
            start = i
            while i < n and text[i] not in ' \t\r\n{}"':
                i += 1
            yield "str", text[start:i]


def loads(text: str) -> Dict[str, Any]:
    """Parses KeyValues text into nested dicts. Later duplicate keys win."""
    root: Dict[str, Any] = {}
    stack = [root]
    pending_key: Optional[str] = None
    for kind, value in _tokens(text):
        current = stack[-1]
        if kind == "str":
            if pending_key is None:
                pending_key = value
            else:
                current[pending_key] = value
                pending_key = None
        elif kind == "open":
            child: Dict[str, Any] = {}
            current[pending_key if pending_key is not None else ""] = child
            stack.append(child)
            pending_key = None
        else:  # close
            if len(stack) > 1:
                stack.pop()
            pending_key = None
    return root


def load(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return loads(fh.read())


def loads_binary(data: bytes) -> Dict[str, Any]:
    """Parses binary KeyValues; ValueError if they are cut off or unknown."""
    pos = 0

    def text() -> str:
        nonlocal pos
        end = data.find(b"\0", pos)
        if end < 0:
            raise ValueError("unterminated string")
        value = data[pos:end].decode("utf-8", "replace")
        pos = end + 1
        return value

    def number(fmt: str) -> Any:
        nonlocal pos
        size = struct.calcsize(fmt)
        if pos + size > len(data):
            raise ValueError("unexpected end")
        value = struct.unpack_from(fmt, data, pos)[0]
        pos += size
        return value

    root: Dict[str, Any] = {}
    stack = [root]
    while pos < len(data):
        kind = data[pos]
        pos += 1
        if kind == 8:  # end of a map; the last one closes the file
            if len(stack) == 1:
                return root
            stack.pop()
            continue
        key = text()
        if kind == 0:
            child: Dict[str, Any] = {}
            stack[-1][key] = child
            stack.append(child)
        elif kind == 1:
            stack[-1][key] = text()
        elif kind == 2:
            stack[-1][key] = number("<i")
        elif kind == 3:
            stack[-1][key] = number("<f")
        elif kind == 7:
            stack[-1][key] = number("<Q")
        else:
            raise ValueError(f"unknown value type {kind}")
    if len(stack) > 1:
        raise ValueError("unexpected end")
    return root


def load_binary(path: str) -> Dict[str, Any]:
    with open(path, "rb") as fh:
        return loads_binary(fh.read())


def get(d: Any, *keys: str, default: Any = None) -> Any:
    """Case-insensitive nested lookup: get(d, "AppState", "name")."""
    cur = d
    for key in keys:
        if not isinstance(cur, dict):
            return default
        if key in cur:
            cur = cur[key]
            continue
        lowered = key.lower()
        for k, v in cur.items():
            if k.lower() == lowered:
                cur = v
                break
        else:
            return default
    return cur
