"""app/settings_store.py — `.env` 原子读写：保留注释与未知行，权限 0600。

写入语义：值未变 → 不动；键不存在 → 追加到文件末尾的 GUI 区块；值变化 →
原地替换那一行；`None` → 该行前加 `# ` 注释（保留原值便于回滚）。
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"

_QUOTED = re.compile(r'''\s*(?:"((?:[^"\\]|\\.)*)"|'([^']*)')(\s*(?:#.*)?)$''')
_COMMENT = re.compile(r"\s+#")
_ESCAPE = re.compile(r'\\(["\\])')


def _assignment(raw: str) -> tuple[str, str, str] | None:
    key, sep, value = raw.rstrip("\r\n").partition("=")
    key = key.strip()
    if not sep or not key or key.startswith("#"):
        return None
    if match := _QUOTED.fullmatch(value):
        double, single, suffix = match.groups()
        return key, _ESCAPE.sub(r"\1", double) if double is not None else single, suffix
    if comment := _COMMENT.search(value):
        return key, value[:comment.start()].strip(), value[comment.start():]
    return key, value.strip(), ""


def _encode(value: str) -> str:
    if any(char in value for char in "\r\n\0"):
        raise ValueError(".env values must be single-line text")
    if any(char.isspace() or char in """#'"\\$`""" for char in value):
        # Single quotes keep literal backslashes in hand-written assignments.
        # Use double quotes for writes and escape only their delimiters.
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _lines(path: Path) -> list[str]:
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            return list(stream)
    except FileNotFoundError:
        return []


def _values(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        if parsed := _assignment(line):
            key, value, _ = parsed
            values.setdefault(key, value)
    return values


def read_env(path: Path | None = None) -> dict[str, str]:
    return _values(_lines(path or ENV_PATH))


def current(key: str, default: str = "", path: Path | None = None) -> str:
    """环境变量优先，其次 `.env`，最后默认值（与 config.py 的优先级一致）。"""
    if value := os.environ.get(key, ""):
        return value
    return read_env(path).get(key, default)


def diff(values: dict[str, str | None], path: Path | None = None) -> list[dict[str, str | None]]:
    """返回 `{key, before, after}`，只含真正变化的键。"""
    return _changes(values, _values(_lines(path or ENV_PATH)))


def _changes(values: dict[str, str | None], before: dict[str, str]) -> list[dict[str, str | None]]:
    return [{"key": key, "before": before.get(key), "after": value}
            for key, value in values.items() if before.get(key) != value]


def render(values: dict[str, str | None], path: Path | None = None) -> str:
    """生成新的 `.env` 文本（不写盘）：就地替换、必要时追加。"""
    lines = _lines(path or ENV_PATH)
    return _render(lines, _changes(values, _values(lines)))


def _render(lines: list[str], changes: list[dict[str, str | None]]) -> str:
    pending = {row["key"]: row["after"] for row in changes}
    used = set()
    out = []
    for line in lines:
        parsed = _assignment(line)
        if not parsed or parsed[0] not in pending:
            out.append(line)
            continue
        key, _, suffix = parsed
        text = line.rstrip("\r\n")
        ending = line[len(text):]
        new = pending[key]
        if new is None:
            out.append("# " + line)
        elif key not in used:
            if suffix.startswith("#"):
                suffix = " " + suffix
            out.append(f"{text.partition('=')[0]}={_encode(new)}{suffix}{ending}")
        elif suffix.lstrip().startswith("#"):
            out.append(suffix.lstrip() + ending)
        used.add(key)
    extra = [f"{key}={_encode(value)}" for key, value in pending.items()
             if key not in used and value is not None]
    if extra:
        ending = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        if out:
            if not out[-1].endswith(("\r", "\n")):
                out[-1] += ending
            if out[-1].strip():
                out.append(ending)
        out.extend(line + ending for line in ["# --- GUI 控制台写入 ---", *extra])
    return "".join(out)


def patch(values: dict[str, str | None], path: Path | None = None) -> list[dict[str, str | None]]:
    """原子写回 `.env`（临时文件 + rename，0600）。返回实际变更行。"""
    target = path or ENV_PATH
    lines = _lines(target)
    changes = _changes(values, _values(lines))
    if not changes:
        return []
    text = _render(lines, changes)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=str(target.parent), prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(temp, 0o600)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return changes
