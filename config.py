"""config.py — 集中配置：`.env` 覆盖 + 默认值，收口硬编码路径/设备/IP。

加载顺序：默认值 < `.env` 文件 < 进程环境变量（已存在的不被 .env 覆盖）。
所有取值经 `Settings` 单一入口，运行期只读 `config`。
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_ENV_FILE = Path(__file__).parent / ".env"


def _load_dotenv(path: Path) -> None:
    """极简 .env 解析：KEY=VALUE 逐行，`setdefault` 不覆盖已有环境变量。"""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        if not k.strip().endswith("_API_KEY"):
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(_ENV_FILE)


def _env(key: str, default: str) -> str:
    val = os.environ.get(key)
    return default if val is None or val == "" else val


def output_volume() -> float:
    return min(100, max(0, _int("REACHY_OUTPUT_VOLUME", 100))) / 100


def motion_mixer_hz() -> float:
    return min(60.0, max(20.0, _float("MIXER_HZ", 50.0)))


def _int(key: str, default: int) -> int:
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


def _float(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


def _bool(key: str, default: bool) -> bool:
    val = os.environ.get(key)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _list(key: str, default: tuple[str, ...]) -> list[str]:
    val = os.environ.get(key)
    if not val:
        return list(default)
    return [s.strip() for s in val.split(",") if s.strip()]


def _choice(key: str, default: str, allowed: set[str]) -> str:
    val = _env(key, default).strip().lower()
    return val if val in allowed else default


TTS_SPEAKERS = {name.lower(): name for name in (
    "Serena", "Vivian", "Ono_Anna", "Sohee", "Uncle_Fu", "Dylan", "Eric", "Ryan", "Aiden",
)}


def _tts_model_dir() -> str:
    label = "1.7B" if _env("TTS_MODEL_SIZE", "0.6b").strip().lower() == "1.7b" else "0.6B"
    return os.path.expanduser(f"~/reachy-mini-cli/models/Qwen3-TTS-12Hz-{label}-CustomVoice-8bit")


def tts_model_path() -> str:
    """Resolve the model the next worker will load, including in-process settings changes."""
    return os.path.expanduser(_env("TTS_MODEL_DIR", _tts_model_dir()))


@dataclass(frozen=True)
class Settings:
    # --- 模型与运行环境（原硬编码） ---
    tts_model_size: str = _choice("TTS_MODEL_SIZE", "0.6b", {"0.6b", "1.7b"})
    tts_model_dir: str = tts_model_path()
    tts_voice_mode: str = _choice("TTS_VOICE_MODE", "preset", {"preset", "clone"})
    tts_speaker: str = TTS_SPEAKERS.get(_env("TTS_SPEAKER", "").strip().lower(), "Serena")
    tts_ref_audio: str = _env("TTS_REF_AUDIO", "")
    tts_ref_text: str = _env("TTS_REF_TEXT", "")
    tts_mixed_language: str = {"chinese": "Chinese", "auto": "Auto"}.get(
        _env("TTS_MIXED_LANGUAGE", "Chinese").strip().lower(), "Chinese")
    affect_doze_after: float = max(1.0, _float("AFFECT_DOZE_AFTER", 900.0))
    affect_valence_tau: float = max(1.0, _float("AFFECT_VALENCE_TAU", 90.0))
    affect_arousal_tau: float = max(1.0, _float("AFFECT_AROUSAL_TAU", 120.0))
    mixer_hz: float = motion_mixer_hz()
    tts_zh_temperature: float = _float("TTS_ZH_TEMPERATURE", 0.55)
    tts_en_temperature: float = _float("TTS_EN_TEMPERATURE", 0.5)
    tts_top_p: float = _float("TTS_TOP_P", 0.85)
    tts_repetition_penalty: float = _float("TTS_REPETITION_PENALTY", 1.15)
    mlx_audio_venv_py: str = _env("MLX_AUDIO_VENV_PY", os.path.expanduser("~/mlx-audio-venv/bin/python"))

    # --- STT ---
    stt_engine: str = _env("STT_ENGINE", "sensevoice")
    stt_mlx_model: str = _env("STT_MLX_MODEL", "mlx-community/whisper-large-v3-turbo-q4")
    stt_sensevoice_dir: str = _env(
        "STT_SENSEVOICE_DIR",
        os.path.expanduser("~/Documents/ChatGPT/Reachy/models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"))
    stt_initial_prompt: str = _env("STT_INITIAL_PROMPT", "")

    vad_silence_frames: int = max(1, _int("VAD_SILENCE_FRAMES", 19))
    vad_min_rms: float = max(0.0, _float("VAD_MIN_RMS", 0.0))
    vad_max_speech_sec: float = max(1.0, _float("VAD_MAX_SPEECH_SEC", 15.0))
    vad_model: str = _env("VAD_MODEL", "~/reachy-mini-cli/models/silero_vad.onnx")
    output_volume: int = 100

    # --- LLM ---
    dialogue_log: str = _env("DIALOGUE_LOG", os.path.expanduser("~/.reachy-mini/dialogue.jsonl"))
    dialogue_md: str = _env("DIALOGUE_MD", "logs/dialogue.md")
    local_llm_base_url: str = _env("LOCAL_LLM_BASE_URL",
                                   _env("LLM_BASE_URL", "http://127.0.0.1:8080/v1"))
    local_llm_model: str = _env("LOCAL_LLM_MODEL", _env("LLM_MODEL", "mlx-community/Qwen3-4B-4bit"))
    music_groove_enabled: bool = _bool("MUSIC_GROOVE_ENABLED", True)
    # 鼓件感知引擎：adtof = ONNX 四类滑窗（默认，权重缺失自动回退 v2）；
    # v2 = spectral/onsets/classify；legacy = 8 母类×6 窄频段；
    # rt = 48k 因果 HPSS Kick/Snare 实时检测（仅 Process Tap 音源）
    drum_engine: str = _env("DRUM_ENGINE", "adtof").strip().lower()
    # 本地调试台：1 才启动 Web 频谱/标注服务；关闭时主链路零开销
    drum_debug_ui: bool = _bool("DRUM_DEBUG_UI", False)
    drum_debug_port: int = _int("DRUM_DEBUG_PORT", 8765)
    # 音乐态参与律动的部位（逗号列表，可 any 子集）：head / antennas / body；
    # all = 三者全开（旧行为），none = 全静。默认只动天线：头部留给说话与注视，
    # 小舵机行程短、无 Stewart 微调噪声 → 不再抽动也不再吵。
    music_move_parts: str = _env("MUSIC_MOVE_PARTS", "antennas").strip().lower()
    # BPM 慢摆默认关：只保留 kick/snare 击打 + 瞬时随机小动作，动作不再碎
    music_bpm_sway: bool = _bool("MUSIC_BPM_SWAY", False)
    # BPM 数据是否参与动作（0=只听鼓组瞬态；估算与日志照常输出）
    music_bpm_motion: bool = _bool("MUSIC_BPM_MOTION", True)
    music_idle_exit_sec: float = max(1.0, _float("MUSIC_IDLE_EXIT_SEC", 20.0))
    music_sound_floor: float = max(0.0, _float("MUSIC_SOUND_FLOOR", 0.006))
    music_meta_source: str = _choice("MUSIC_META_SOURCE", "auto",
                                     {"auto", "web", "applescript", "off"})
    music_audio_device: str = _env("MUSIC_AUDIO_DEVICE", "")
    music_audio_source: str = _choice("MUSIC_AUDIO_SOURCE", "auto",
                                      {"auto", "tap", "blackhole", "mic"})
    music_audio_delay_ms: float = max(0.0, _float("MUSIC_AUDIO_DELAY_MS", 0.0))
    metadata_poll_sec: float = max(0.5, _float("METADATA_POLL_SEC", 3.0))
    metadata_paused_poll_sec: float = max(1.0, _float("METADATA_PAUSED_POLL_SEC", 8.0))
    music_snare_accent_enabled: bool = _bool("MUSIC_SNARE_ACCENT_ENABLED", True)
    spotify_client_id: str = _env("SPOTIFY_CLIENT_ID", "")
    proactive_greet_enabled: bool = _bool("PROACTIVE_GREET_ENABLED", True)
    proactive_away_sec: float = max(1.0, _float("PROACTIVE_AWAY_SEC", 600.0))
    proactive_cooldown_sec: float = max(1.0, _float("PROACTIVE_COOLDOWN_SEC", 1800.0))
    proactive_speak: bool = _bool("PROACTIVE_SPEAK", False)
    llm_base_url: str = _env("LLM_BASE_URL", "http://127.0.0.1:8080/v1")
    llm_model: str = _env("LLM_MODEL", "mlx-community/Qwen3-4B-4bit")
    llm_mode: str = _env("LLM_MODE", "auto").strip().lower()
    cloud_model: str = _env("DEEPSEEK_MODEL", "deepseek-chat")
    web_search_enabled: bool = _bool("WEB_SEARCH_ENABLED", True)
    web_search_timeout: float = max(0.5, _float("WEB_SEARCH_TIMEOUT", 5.0))
    vlm_enabled: bool = _bool("VLM_ENABLED", True)
    vlm_base_url: str = _env("VLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    vlm_api_key: str = _env("VLM_API_KEY", "")
    vlm_model: str = _env("VLM_MODEL", "")  # 空=从 /v1/models 自动取已加载模型
    vlm_timeout: float = max(1.0, _float("VLM_TIMEOUT", 8.0))
    cloud_temperature: float = _float("CLOUD_TEMPERATURE", 0.65)
    local_temperature: float = _float("LOCAL_TEMPERATURE", 0.5)
    cloud_first_token_timeout: float = max(0.05, _float("CLOUD_FIRST_TOKEN_TIMEOUT", 3.0))
    cloud_stall_timeout: float = max(0.05, _float("CLOUD_STALL_TIMEOUT", 4.5))
    cloud_retry_after: float = max(0.0, _float("CLOUD_RETRY_AFTER", 300.0))
    cloud_transient_backoff: float = max(0.05, _float("CLOUD_TRANSIENT_BACKOFF", 1.5))
    cloud_transient_max: float = max(0.05, _float("CLOUD_TRANSIENT_MAX", 8.0))
    cloud_recover_after: float = max(0.0, _float("CLOUD_RECOVER_AFTER", 900.0))

    # --- Reachy 连接 ---
    reachy_host: str = _env("REACHY_HOST", "127.0.0.1")
    reachy_port: int = _int("REACHY_PORT", 8000)
    reachy_media_backend: str = _env("REACHY_MEDIA_BACKEND", "no_media")

    # --- 音频设备 ---
    audio_device_keyword: str = _env("AUDIO_DEVICE_KEYWORD", "Reachy Mini Audio")
    audio_device_index: int | None = _int("AUDIO_DEVICE_INDEX", -1) if os.environ.get("AUDIO_DEVICE_INDEX") else None

    # --- 相机 ---
    camera_keywords: list[str] = field(default_factory=lambda: _list("CAMERA_KEYWORDS", ("Reachy Mini Camera",)))
    camera_index: int | None = _int("CAMERA_INDEX", -1) if os.environ.get("CAMERA_INDEX") else None

    # --- 视觉注视 ---
    vision_enabled: bool = _bool("VISION_ENABLED", True)
    vision_fps: int = _int("VISION_FPS", 5)
    vision_gestures_enabled: bool = _bool("VISION_GESTURES_ENABLED", True)
    vision_lost_seconds: float = _float("VISION_LOST_SECONDS", 2.5)
    vision_max_pitch: float = math.radians(_float("VISION_MAX_PITCH_DEG", 8.0))
    vision_max_yaw: float = math.radians(_float("VISION_MAX_YAW_DEG", 12.0))
    vision_dead_zone: float = _float("VISION_DEAD_ZONE", 0.08)
    vision_ema: float = _float("VISION_EMA", 0.12)
    vision_rate: float = math.radians(_float("VISION_RATE_DEG_S", 8.0))  # 限速，放慢避免头猛摆带动底座
    vision_invert_yaw: bool = _bool("VISION_INVERT_YAW", False)
    vision_invert_pitch: bool = _bool("VISION_INVERT_PITCH", False)

    # 状态增益：对话中低增益跟随，避免晃头
    idle_gain: float = _float("GAZE_IDLE_GAIN", 1.0)
    dialogue_gain: float = _float("GAZE_DIALOGUE_GAIN", 0.35)


config = Settings()

MOVE_PARTS = ("head", "antennas", "body")
_ALL_PARTS = frozenset(MOVE_PARTS)


@lru_cache(maxsize=8)
def _parse_parts(spec: str) -> frozenset[str]:
    text = (spec or "").strip().lower()
    if text in ("", "all", "yes", "1", "on", "true"):
        return _ALL_PARTS
    if text in ("none", "off", "0", "no", "false", "silent"):
        return frozenset()
    picked = {item.strip() for item in text.replace(";", ",").split(",") if item.strip()}
    valid = frozenset(picked & _ALL_PARTS)
    return valid or frozenset({"antennas"})      # 全写错时退回默认，不静默禁动作


def move_parts(spec: str | None = None) -> frozenset[str]:
    """当前音乐态参与律动的部位集合（未知名忽略，默认只动天线）。"""
    return _parse_parts(config.music_move_parts if spec is None else spec)
