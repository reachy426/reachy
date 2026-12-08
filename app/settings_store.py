"""app/settings_store.py — `.env` 原子读写：保留注释与未知行，权限 0600。

写入语义：值未变 → 不动；键不存在 → 追加到文件末尾的 GUI 区块；值变化 →
原地替换那一行；`None` → 该行前加 `# ` 注释（保留原值便于回滚）。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"


def _split(raw: str) -> tuple[str, str] | None:
    text = raw.strip()
    if not text or text.startswith("#") or "=" not in text:
        return None
    key, _, value = text.partition("=")
    return key.strip(), value.strip().strip('"').strip("'")


def read_env(path: Path | None = None) -> dict[str, str]:
    target = path or ENV_PATH
    values: dict[str, str] = {}
    if not target.exists():
        return values
    for line in target.read_text(encoding="utf-8").splitlines():
        parsed = _split(line)
        if parsed:
            values[parsed[0]] = parsed[1]
    return values


def current(key: str, default: str = "", path: Path | None = None) -> str:
    """环境变量优先，其次 `.env`，最后默认值（与 config.py 的优先级一致）。"""
    if value := os.environ.get(key, ""):
        return value
    return read_env(path).get(key, default)


def diff(values: dict[str, str | None], path: Path | None = None) -> list[dict[str, str | None]]:
    """返回 `{key, before, after}`，只含真正变化的键。"""
    before = read_env(path)
    rows = []
    for key, value in values.items():
        old = before.get(key)
        new = None if value is None else str(value)
        if (old or None) != new:
            rows.append({"key": key, "before": old, "after": new})
    return rows


def render(values: dict[str, str | None], path: Path | None = None) -> str:
    """生成新的 `.env` 文本（不写盘）：就地替换、必要时追加。"""
    target = path or ENV_PATH
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    pending = {k: (None if v is None else str(v)) for k, v in values.items()}
    used: set[str] = set()
    out: list[str] = []
    for line in lines:
        parsed = _split(line)
        if not parsed or parsed[0] not in pending:
            out.append(line)
            continue
        key = parsed[0]
        if key in used:  # 重复键只保留第一次出现
            continue
        used.add(key)
        new = pending[key]
        out.append(f"# {key}={parsed[1]}" if new is None else f"{key}={new}")
    extra = [f"{key}={value}" for key, value in pending.items()
             if key not in used and value is not None]
    if extra:
        if out and out[-1].strip():
            out.append("")
        out.append("# --- GUI 控制台写入 ---")
        out.extend(extra)
    return "\n".join(out) + "\n"


def patch(values: dict[str, str | None], path: Path | None = None) -> list[dict[str, str | None]]:
    """原子写回 `.env`（临时文件 + rename，0600）。返回实际变更行。"""
    target = path or ENV_PATH
    changes = diff(values, target)
    if not changes:
        return []
    text = render(values, target)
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
