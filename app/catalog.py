"""设置清单组装、校验与库目录。设置值按环境变量视图显示和保存。"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Mapping
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.catalog_settings import BY_ENV, SECRET_ENVS, SETTINGS
from app.live_settings import LIVE_DEFAULTS, selected_live_provider, valid_workspace
from app.settings_store import diff, read_env
from brain.tts import valid_voice_id

ROOT = Path(__file__).resolve().parents[1]
MOTION = ROOT / "motion"
_REPOS = {
    "emotions": "pollen-robotics/reachy-mini-emotions-library",
    "dances": "pollen-robotics/reachy-mini-dances-library",
}
SECRET_MASK = "******"


class CatalogError(ValueError):
    """设置值不合法（范围/选项/类型）。"""


def _coerce(row: dict, raw: str) -> Any:
    kind = row["type"]
    if kind == "text":
        return raw
    text = raw.strip()
    try:
        if kind == "bool":
            return text.lower() in ("1", "true", "yes", "on")
        if kind in ("int", "float"):
            value = float(text)
            if not math.isfinite(value) or (kind == "int" and not value.is_integer()):
                raise ValueError
            return int(value) if kind == "int" else value
    except ValueError as exc:
        raise CatalogError(f"{row['env']} 不是合法数字：{raw!r}") from exc
    if kind == "choice" and text not in row.get("choices", ()):
        raise CatalogError(f"{row['env']} 只接受 {row['choices']}")
    return text


def validate(values: Mapping[str, object]) -> dict[str, Any]:
    """类型/范围/选项校验；密钥只做非空校验，其余按键的顺序无关。"""
    cleaned: dict[str, Any] = {}
    for env, raw in values.items():
        row = BY_ENV.get(env)
        if row is None:
            raise CatalogError(f"未知设置项：{env}")
        if raw is None:
            cleaned[env] = None
            continue
        if not isinstance(raw, str) or any(char in raw for char in "\n\r\0"):
            raise CatalogError(f"{env} 必须为单行文本")
        value = _coerce(row, raw)
        if env == "QWEN_LIVE_WORKSPACE_ID" and (text := raw.strip()) and not valid_workspace(text):
            raise CatalogError("QWEN_LIVE_WORKSPACE_ID 只接受工作空间 ID，不接受完整地址")
        if env in ("FISH_AUDIO_VOICE_ID", "SEED_TTS_VOICE_ID") and (text := raw.strip()) and not valid_voice_id(text):
            raise CatalogError(f"{env} 只接受音色 ID，不接受网址")
        if isinstance(value, (int, float)) and row["type"] in ("int", "float"):
            if "min" in row and value < row["min"]:
                raise CatalogError(f"{env} 不得小于 {row['min']}")
            if "max" in row and value > row["max"]:
                raise CatalogError(f"{env} 不得大于 {row['max']}")
        cleaned[env] = value
    return cleaned


def _row_value(row: dict, file_values: dict[str, str], settings: Any) -> Any:
    env = row["env"]
    if env in SECRET_ENVS:
        return SECRET_MASK if os.environ.get(env) or file_values.get(env) else ""
    if env == "QWEN_LIVE_PROVIDER":
        return selected_live_provider(dict(os.environ) | file_values)
    default = (getattr(settings, row["field"], "") if row["field"]
               else row.get("default", LIVE_DEFAULTS.get(env, "")))
    fallback = ",".join(default) if isinstance(default, (list, tuple)) else str(default)
    raw = (file_values[env] if row["restart"] == "process" and env in file_values
           else os.environ.get(env, file_values.get(env, fallback)))
    try:
        return _coerce(row, raw) if row["type"] in ("bool", "int", "float") else raw
    except CatalogError:
        return raw


def settings_catalog() -> dict[str, Any]:
    from config import config

    env = read_env()
    rows = []
    fields = ("env", "group", "label", "type", "restart", "choices", "min", "max", "step")
    for row in SETTINGS:
        item = {key: row[key] for key in fields if key in row}
        item["value"] = _row_value(row, env, config)
        item["secret"] = row["env"] in SECRET_ENVS
        item["file_value"] = None if item["secret"] else env.get(row["env"])
        rows.append(item)
    return {"groups": sorted({row["group"] for row in rows}), "items": rows,
            "restarts": sorted({row["restart"] for row in rows})}


def apply_values(
    values: Mapping[str, object], *, store=None,
    prepare_restart: Callable[[tuple[str, ...]], Callable[[], None] | None] | None = None,
) -> dict[str, Any]:
    """Validate and reserve any restart before writing; failed writes leave runtime untouched."""
    cleaned = validate(values)
    public = {k: (None if v is None else ("1" if v is True else "0" if v is False else str(v)))
              for k, v in cleaned.items() if k not in SECRET_ENVS}
    levels = {k: ("process" if v is None else BY_ENV[k]["restart"]) for k, v in public.items()}
    restarts = sorted(set(levels.values()) - {"hot"})
    if "process" in restarts and store is None:
        raise CatalogError("需要重启后端的设置必须写入 .env")
    reload = tuple(level for level in restarts if level != "process")
    enqueue = prepare_restart(reload) if prepare_restart is not None and reload else None
    changes = diff(public) if store is None else store(public)
    live = {k: v for k, v in public.items() if v is not None and levels[k] != "process"}
    os.environ.update(live)
    if enqueue is not None:
        enqueue()
    result = {"applied": sorted(live), "diff": changes, "needsRestart": restarts,
              "restartQueued": enqueue is not None, "secretsAccepted": sorted(set(cleaned) & SECRET_ENVS)}
    if store is not None:
        result["written"] = changes
    return result


@lru_cache(maxsize=2)
def _rows(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def _cached_files(path: Path) -> set[str]:
    try:
        with os.scandir(path) as entries:
            return {entry.name for entry in entries if entry.name.endswith(".json") and (
                entry.is_file(follow_symlinks=False) or os.path.isfile(entry.path))}
    except OSError:
        return set()


def _cached_names(kind: str) -> set[str]:
    # Match the Hub's local-only main-ref and negative-cache semantics.
    try:
        from huggingface_hub.constants import HF_HUB_CACHE

        repo = Path(HF_HUB_CACHE) / ("datasets--" + _REPOS[kind].replace("/", "--"))
        ref = repo / "refs" / "main"
        revision = ref.read_text(encoding="utf-8") if ref.is_file() else "main"
    except (ImportError, OSError, UnicodeError):
        return set()
    if revision in ("", "..") or "\0" in revision or Path(revision).name != revision:
        return set()
    cached = _cached_files(repo / "snapshots" / revision)
    if cached:
        cached.difference_update(_cached_files(repo / ".no_exist" / revision))
    return cached


def _actions(kind: str) -> list[dict]:
    cached = _cached_names(kind)
    rows = deepcopy(_rows(MOTION / f"{kind}.json"))
    for row in rows:
        row["cached"] = f"{row['name']}.json" in cached
    return rows


def library_catalog() -> dict[str, Any]:
    from music.presets import PRESETS
    from voice_fx import FX_PRESETS
    from walle_pet import ACTIONS

    return {
        "emotions": _actions("emotions"),
        "dances": _actions("dances"),
        "fx": {name: params.copy() for name, params in FX_PRESETS.items()},
        "walle": sorted(ACTIONS),
        "music": {name: vars(preset).copy() for name, preset in PRESETS.items()},
        "drumEngines": ["adtof", "v2", "legacy", "rt"],
        "tags": {"move": "[move:name]", "dance": "[dance:name]"},
    }


def coverage_gaps() -> list[str]:
    """`Settings` 字段里没有任何声明项覆盖的（启动断言与测试共用）。"""
    from dataclasses import fields

    from config import Settings

    covered = {row["field"] for row in SETTINGS if row["field"]}
    return sorted(f.name for f in fields(Settings) if f.name not in covered)
