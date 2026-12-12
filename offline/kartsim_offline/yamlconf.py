"""A small YAML reader for the one file shape this project ships (configs/ppo.yaml).

Supporting a third-party YAML library would mean another wheel in the offline
package for a 40-line file, so only the subset that file uses is implemented:

    key: value            # comment
    key:                  # nested mapping, two spaces per level
      other: 1
    key:                  # block list
      - one
      - 两个

Scalars: true/false, null, integers, floats, and strings (quoted or bare).
Anything outside this subset is a hard error rather than a silent guess.
"""
from __future__ import annotations

import re
from pathlib import Path

_BOOL = {"true": True, "yes": True, "on": True, "false": False, "no": False, "off": False}
_NULL = {"null", "~", ""}


class YamlError(ValueError):
    pass


def _scalar(text: str, where: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    lowered = text.lower()
    if lowered in _BOOL:
        return _BOOL[lowered]
    if lowered in _NULL:
        return None
    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", text):
        return float(text)
    return text


def _strip_comment(line: str) -> str:
    """Remove a trailing comment that is not inside quotes."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1] in " \t"):
            return line[:index]
    return line


def loads(text: str) -> dict:
    lines = []
    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"第 {number} 行用制表符缩进；请改用空格。")
        stripped = _strip_comment(raw).rstrip()
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip())
        if indent % 2:
            raise YamlError(f"第 {number} 行缩进不是 2 的倍数。")
        lines.append((indent, stripped.strip(), number))
    value, index = _block(lines, 0, 0)
    if index != len(lines):
        raise YamlError(f"第 {lines[index][2]} 行无法解析（缩进与上一行不一致）。")
    if not isinstance(value, dict):
        raise YamlError("顶层必须是映射（key: value）。")
    return value


def _block(lines, index, indent):
    """Parse one block at `indent`; returns (value, next index)."""
    if index >= len(lines):
        return {}, index
    if lines[index][1].startswith("- "):
        items = []
        while index < len(lines) and lines[index][0] == indent and lines[index][1].startswith("- "):
            items.append(_scalar(lines[index][1][2:], f"第 {lines[index][2]} 行"))
            index += 1
        return items, index
    mapping = {}
    while index < len(lines):
        level, text, number = lines[index]
        if level < indent:
            break
        if level > indent:
            raise YamlError(f"第 {number} 行缩进比键更深，但没有对应的键。")
        key, separator, rest = text.partition(":")
        if not separator or not key.strip():
            raise YamlError(f"第 {number} 行不是 key: value。")
        key = key.strip()
        if key in mapping:
            raise YamlError(f"第 {number} 行的键 {key} 重复。")
        index += 1
        if rest.strip():
            mapping[key] = _scalar(rest, f"第 {number} 行")
            continue
        # Nested block: an empty mapping, or a list at the same +2 indentation.
        if index < len(lines) and lines[index][0] > level:
            if lines[index][0] != level + 2:
                raise YamlError(f"第 {lines[index][2]} 行缩进应比 {key} 深 2 个空格。")
            mapping[key], index = _block(lines, index, level + 2)
        else:
            mapping[key] = {}
    return mapping, index


def load(path: Path) -> dict:
    return loads(Path(path).read_text("utf-8"))
