"""app/catalog.py — 设置清单组装、校验与库目录（表情/舞蹈/声线/曲风）。

设置值一律以「环境变量视图」呈现（就是 `.env` 里的写法），避免把 config 里的
弧度/毫秒换算暴露给界面；校验后再写回 `.env`，由 config 在下次加载时换算。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.catalog_settings import BY_ENV, SECRET_ENVS, SETTINGS
from app.settings_store import current, diff, read_env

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
    text = (raw or "").strip()
    try:
        if kind == "bool":
            return text.lower() in ("1", "true", "yes", "on")
        if kind == "int":
            return int(float(text))
        if kind == "float":
            return float(text)
    except ValueError as exc:
        raise CatalogError(f"{row['env']} 不是合法数字：{raw!r}") from exc
    if kind == "choice" and text not in row.get("choices", ()):
        raise CatalogError(f"{row['env']} 只接受 {row['choices']}")
    return text


def validate(values: dict[str, str | None]) -> dict[str, Any]:
    """类型/范围/选项校验；密钥只做非空校验，其余按键的顺序无关。"""
    cleaned: dict[str, Any] = {}
    for env, raw in values.items():
        row = BY_ENV.get(env)
        if row is None:
            raise CatalogError(f"未知设置项：{env}")
        if raw is None:
            cleaned[env] = None
            continue
        value = _coerce(row, raw)
        if isinstance(value, (int, float)) and row["type"] in ("int", "float"):
            if "min" in row and value < row["min"]:
                raise CatalogError(f"{env} 不得小于 {row['min']}")
            if "max" in row and value > row["max"]:
                raise CatalogError(f"{env} 不得大于 {row['max']}")
        cleaned[env] = value
    return cleaned


def _row_value(row: dict) -> Any:
    env = row["env"]
    if env in SECRET_ENVS:
        return SECRET_MASK if current(env) else ""
    default = ""
    if row["field"]:
        default = getattr(_settings(), row["field"], "")
    raw = current(env, str(default) if not isinstance(default, (list, tuple)) else ",".join(default))
    try:
        return _coerce(row, raw) if row["type"] in ("bool", "int", "float") else raw
    except CatalogError:
        return raw


def _settings():
    from config import config

    return config


def settings_catalog() -> dict[str, Any]:
    env = read_env()
    rows = []
    for row in SETTINGS:
        item = {key: row[key] for key in
                ("env", "group", "label", "type", "restart", "choices", "min", "max", "step") if key in row}
        item["value"] = _row_value(row)
        item["secret"] = row["env"] in SECRET_ENVS
        item["file_value"] = env.get(row["env"])
        rows.append(item)
    groups = sorted({row["group"] for row in rows})
    return {"groups": groups, "items": rows,
            "restarts": sorted({row["restart"] for row in rows})}


def apply_values(values: dict[str, str | None]) -> dict[str, Any]:
    """校验 + 计算 diff（真正落盘由调用方按 `persist` 决定）。"""
    import os

    cleaned = validate(values)
    as_text = {k: (None if v is None else ("1" if v is True else "0" if v is False else str(v)))
               for k, v in cleaned.items()}
    for env, value in as_text.items():
        if env in SECRET_ENVS:
            continue  # 密钥只走进程环境 / 钥匙串，绝不落 .env
        if value is None:
            os.environ.pop(env, None)
        else:
            os.environ[env] = value
    restarts = sorted({BY_ENV[env]["restart"] for env in as_text
                       if BY_ENV[env]["restart"] in ("tts", "stt", "llm", "vlm", "session")})
    public = {k: v for k, v in as_text.items() if k not in SECRET_ENVS}
    return {"applied": sorted(as_text), "diff": diff(public), "needsRestart": restarts,
            "secretsAccepted": sorted(set(as_text) & SECRET_ENVS)}


# ---- 库目录 ----

def _rows(name: str) -> list[dict]:
    return json.loads((MOTION / f"{name}.json").read_text(encoding="utf-8"))


def _cached(kind: str, name: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    try:
        hit = try_to_load_from_cache(_REPOS[kind], f"{name}.json", repo_type="dataset")
    except Exception:  # noqa: BLE001 — 缓存查询失败只影响徽标
        return False
    return isinstance(hit, str)


def library_catalog() -> dict[str, Any]:
    from music.presets import PRESETS
    from voice_fx import FX_PRESETS
    from walle_pet import ACTIONS

    emotions = [{**row, "cached": _cached("emotions", row["name"])} for row in _rows("emotions")]
    dances = [{**row, "cached": _cached("dances", row["name"])} for row in _rows("dances")]
    return {
        "emotions": emotions,
        "dances": dances,
        "fx": {name: params for name, params in FX_PRESETS.items()},
        "walle": sorted(ACTIONS),
        "music": {name: preset.__dict__ for name, preset in PRESETS.items()},
        "drumEngines": ["adtof", "v2", "legacy", "rt"],
        "tags": {"move": "[move:name]", "dance": "[dance:name]"},
    }


def coverage_gaps() -> list[str]:
    """`Settings` 字段里没有任何声明项覆盖的（启动断言与测试共用）。"""
    from dataclasses import fields

    from config import Settings

    covered = {row["field"] for row in SETTINGS if row["field"]}
    return sorted(f.name for f in fields(Settings) if f.name not in covered)
