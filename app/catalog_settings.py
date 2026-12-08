"""app/catalog_settings.py — 设置项声明表（唯一事实来源）。

每个条目描述一个环境变量：标签、分组、控件类型、范围/选项、重启语义。
`field` 指向 `config.Settings` 的同名字段，用启动断言保证「无遗漏」。
重启语义：
- hot       立即生效
- tts/stt/llm/vlm  重建单个子系统
- session   停会话重连
- process   只持久化，下次打开生效
"""

from __future__ import annotations

SECRETS = (
    "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY",
    "VLM_API_KEY", "SPOTIFY_CLIENT_ID", "DASHSCOPE_API_KEY",
)


def _spec(env: str, field: str | None, group: str, label: str, kind: str = "text",
          restart: str = "hot", **extra) -> dict:
    row = {"env": env, "field": field, "group": group, "label": label,
           "type": kind, "restart": restart}
    row.update(extra)
    return row


SETTINGS: tuple[dict, ...] = (
    # --- 连接 / 设备 ---
    _spec("REACHY_HOST", "reachy_host", "conn", "Daemon 主机", restart="session"),
    _spec("REACHY_PORT", "reachy_port", "conn", "Daemon 端口", "int", "session", min=1, max=65535),
    _spec("REACHY_MEDIA_BACKEND", "reachy_media_backend", "conn", "媒体后端", "choice",
          "session", choices=["no_media", "default"]),
    _spec("AUDIO_DEVICE_KEYWORD", "audio_device_keyword", "conn", "音频设备关键字", restart="session"),
    _spec("AUDIO_DEVICE_INDEX", "audio_device_index", "conn", "音频设备索引", "int",
          "session", min=-1, max=64),
    _spec("CAMERA_KEYWORDS", "camera_keywords", "conn", "相机关键字（逗号分隔）", "list", "session"),
    _spec("CAMERA_INDEX", "camera_index", "conn", "相机索引", "int", "session", min=-1, max=64),
    # --- 声线 FX ---
    _spec("REACHY_FX", None, "voice", "声线预设", "choice", "hot",
          choices=["clean", "eve_cute", "walle_metal", "pocket_bot", "tiny_spk", "none"]),
    _spec("REACHY_FX_PARAMS", None, "voice", "声线参数文件", "path", "process"),
    _spec("REACHY_OUTPUT_VOLUME", "output_volume", "voice", "Reachy 扬声器音量", "int", "hot", min=0, max=100, step=1),
    # --- TTS ---
    _spec("TTS_MODEL_SIZE", "tts_model_size", "voice", "TTS 模型规模", "choice", "tts",
          choices=["0.6b", "1.7b"]),
    _spec("TTS_MODEL_DIR", "tts_model_dir", "voice", "TTS 权重目录", "path", "tts"),
    _spec("TTS_VOICE_MODE", "tts_voice_mode", "voice", "TTS 音色模式", "choice", "tts",
          choices=["preset", "clone"]),
    _spec("TTS_REF_AUDIO", "tts_ref_audio", "voice", "克隆参考音频（24kHz）", "path", "tts"),
    _spec("TTS_REF_TEXT", "tts_ref_text", "voice", "克隆参考文本", restart="tts"),
    _spec("TTS_MIXED_LANGUAGE", "tts_mixed_language", "voice", "混说段语言", "choice", "tts",
          choices=["Chinese", "Auto"]),
    _spec("TTS_ZH_TEMPERATURE", "tts_zh_temperature", "voice", "中文温度", "float", "hot",
          min=0.0, max=1.5, step=0.05),
    _spec("TTS_EN_TEMPERATURE", "tts_en_temperature", "voice", "英文温度", "float", "hot",
          min=0.0, max=1.5, step=0.05),
    _spec("TTS_TOP_P", "tts_top_p", "voice", "top_p", "float", "hot", min=0.1, max=1.0, step=0.01),
    _spec("TTS_REPETITION_PENALTY", "tts_repetition_penalty", "voice", "重复惩罚", "float", "hot",
          min=1.0, max=2.0, step=0.01),
    _spec("MLX_AUDIO_VENV_PY", "mlx_audio_venv_py", "voice", "TTS worker 解释器", "path", "tts"),
    # --- STT ---
    _spec("STT_ENGINE", "stt_engine", "stt", "STT 引擎", "choice", "stt",
          choices=["sensevoice", "mlx_whisper", "whisper"]),
    _spec("STT_MLX_MODEL", "stt_mlx_model", "stt", "MLX Whisper 模型", restart="stt"),
    _spec("STT_SENSEVOICE_DIR", "stt_sensevoice_dir", "stt", "SenseVoice 目录", "path", "stt"),
    _spec("STT_INITIAL_PROMPT", "stt_initial_prompt", "stt", "Whisper 热词提示", restart="stt"),
    _spec("STT_RECHECK", None, "stt", "空转写用已缓存 Whisper 复核", "bool", "hot"),
    _spec("STT_KEEP_YUE", None, "stt", "保留判为粤语的转写", "bool", "hot"),
    # --- VAD ---
    _spec("VAD_SILENCE_FRAMES", "vad_silence_frames", "stt", "收尾静音帧", "int", "session",
          min=3, max=60),
    _spec("VAD_MIN_RMS", "vad_min_rms", "stt", "最小能量门限", "float", "session",
          min=0.0, max=0.2, step=0.001),
    _spec("VAD_MAX_SPEECH_SEC", "vad_max_speech_sec", "stt", "单段最长（秒）", "float", "session",
          min=2.0, max=30.0, step=0.5),
    _spec("VAD_MODEL", "vad_model", "stt", "Silero ONNX 路径", "path", "session"),
    # --- LLM ---
    _spec("LLM_MODE", "llm_mode", "brain", "对话路由", "choice", "llm",
          choices=["auto", "cloud", "local", "smart"]),
    _spec("OPENAI_CHAT_ENABLED", None, "brain", "启用 OpenAI 聊天线路", "bool", "llm"),
    _spec("OPENAI_CHAT_MODEL", None, "brain", "OpenAI 聊天模型", "choice", "llm", choices=["gpt-6.1-terra", "gpt-6-luna"]),
    _spec("OPENAI_API_KEY", None, "brain", "OpenAI API Key（钥匙串）", "secret", "llm"),
    _spec("REACHY_AGENT_ENABLED", None, "brain", "允许提交本地 Agent 任务", "bool", "hot"),
    _spec("LLM_BASE_URL", "llm_base_url", "brain", "本地 LLM 端点", restart="llm"),
    _spec("LLM_MODEL", "llm_model", "brain", "本地 LLM 模型", restart="llm"),
    _spec("DEEPSEEK_MODEL", "cloud_model", "brain", "云端模型 ID", restart="llm"),
    _spec("DEEPSEEK_API_KEY", None, "brain", "DeepSeek API Key（钥匙串）", "secret", "llm"),
    _spec("CLOUD_TEMPERATURE", "cloud_temperature", "brain", "云端温度", "float", "llm",
          min=0.0, max=1.5, step=0.05),
    _spec("LOCAL_TEMPERATURE", "local_temperature", "brain", "本地温度", "float", "llm",
          min=0.0, max=1.5, step=0.05),
    _spec("CLOUD_FIRST_TOKEN_TIMEOUT", "cloud_first_token_timeout", "brain", "首 token 超时",
          "float", "llm", min=0.5, max=30.0, step=0.5),
    _spec("CLOUD_STALL_TIMEOUT", "cloud_stall_timeout", "brain", "块间超时", "float", "llm",
          min=0.5, max=30.0, step=0.5),
    _spec("CLOUD_RETRY_AFTER", "cloud_retry_after", "brain", "失败粘滞（秒）", "float", "llm",
          min=0.0, max=3600.0, step=30.0),
    _spec("CLOUD_RECOVER_AFTER", "cloud_recover_after", "brain", "冷却恢复（秒）", "float", "llm",
          min=0.0, max=7200.0, step=30.0),
    _spec("CLOUD_TRANSIENT_BACKOFF", "cloud_transient_backoff", "brain", "瞬时失败退避（秒）",
          "float", "llm", min=0.1, max=30.0, step=0.1),
    _spec("CLOUD_TRANSIENT_MAX", "cloud_transient_max", "brain", "退避上限（秒）", "float",
          "llm", min=0.1, max=60.0, step=0.1),
    _spec("LOCAL_LLM_BASE_URL", "local_llm_base_url", "brain", "本地热备端点", restart="llm"),
    _spec("LOCAL_LLM_MODEL", "local_llm_model", "brain", "本地热备模型", restart="llm"),
    _spec("DASHSCOPE_API_KEY", None, "brain", "DashScope Key（Live 实验）", "secret", "process"),
    _spec("WEB_SEARCH_ENABLED", "web_search_enabled", "brain", "联网搜索", "bool", "hot"),
    _spec("WEB_SEARCH_TIMEOUT", "web_search_timeout", "brain", "搜索超时（秒）", "float", "hot",
          min=1.0, max=20.0, step=0.5),
    _spec("TAVILY_API_KEY", None, "brain", "Tavily Key（钥匙串）", "secret", "llm"),
    _spec("BRAVE_API_KEY", None, "brain", "Brave Key（钥匙串）", "secret", "llm"),
    _spec("MOTION_TAGS", "motion_tags", "brain", "动作标签", "choice", "hot",
          choices=["auto", "1", "0"]),
    _spec("DIALOGUE_LOG", "dialogue_log", "brain", "对话 JSONL 路径", "path", "process"),
    _spec("DIALOGUE_MD", "dialogue_md", "brain", "对话 Markdown 镜像", "path", "process"),
    # --- VLM ---
    _spec("VLM_ENABLED", "vlm_enabled", "vlm", "按需视觉", "bool", "vlm"),
    _spec("VLM_BASE_URL", "vlm_base_url", "vlm", "VLM 端点", restart="vlm"),
    _spec("VLM_MODEL", "vlm_model", "vlm", "VLM 模型（空=自动探测）", restart="vlm"),
    _spec("VLM_API_KEY", "vlm_api_key", "vlm", "VLM Key（钥匙串）", "secret", "vlm"),
    _spec("VLM_TIMEOUT", "vlm_timeout", "vlm", "VLM 超时（秒）", "float", "vlm",
          min=1.0, max=60.0, step=1.0),
    # --- 视觉 / 注视 ---
    _spec("VISION_ENABLED", "vision_enabled", "vision", "相机与人脸跟随", "bool", "session"),
    _spec("VISION_FPS", "vision_fps", "vision", "检测频率", "int", "session", min=1, max=15),
    _spec("VISION_GESTURES_ENABLED", "vision_gestures_enabled", "vision", "手势识别", "bool", "hot"),
    _spec("VISION_LOST_SECONDS", "vision_lost_seconds", "vision", "丢失判定（秒）", "float", "hot",
          min=0.5, max=10.0, step=0.1),
    _spec("VISION_MAX_PITCH_DEG", "vision_max_pitch", "vision", "俯仰限幅（度）", "float", "hot",
          min=0.0, max=20.0, step=1.0),
    _spec("VISION_MAX_YAW_DEG", "vision_max_yaw", "vision", "偏航限幅（度）", "float", "hot",
          min=0.0, max=30.0, step=1.0),
    _spec("VISION_RATE_DEG_S", "vision_rate", "vision", "角速度上限（度/秒）", "float", "hot",
          min=1.0, max=60.0, step=1.0),
    _spec("VISION_DEAD_ZONE", "vision_dead_zone", "vision", "死区", "float", "hot",
          min=0.0, max=0.5, step=0.01),
    _spec("VISION_EMA", "vision_ema", "vision", "平滑系数", "float", "hot",
          min=0.02, max=1.0, step=0.02),
    _spec("VISION_INVERT_YAW", "vision_invert_yaw", "vision", "偏航反向", "bool", "hot"),
    _spec("VISION_INVERT_PITCH", "vision_invert_pitch", "vision", "俯仰反向", "bool", "hot"),
    _spec("GAZE_IDLE_GAIN", "idle_gain", "vision", "空闲跟随增益", "float", "hot",
          min=0.0, max=2.0, step=0.05),
    _spec("GAZE_DIALOGUE_GAIN", "dialogue_gain", "vision", "对话跟随增益", "float", "hot",
          min=0.0, max=2.0, step=0.05),
    # --- 音乐 / 律动 ---
    _spec("MUSIC_GROOVE_ENABLED", "music_groove_enabled", "music", "律动总开关", "bool", "hot"),
    _spec("MUSIC_MOVE_PARTS", "music_move_parts", "music", "律动部位", "choice", "hot",
          choices=["antennas", "head", "body", "head,antennas", "head,antennas,body", "none"]),
    _spec("MUSIC_BPM_SWAY", "music_bpm_sway", "music", "BPM 慢摆", "bool", "hot"),
    _spec("MUSIC_BPM_MOTION", "music_bpm_motion", "music", "BPM 参与动作", "bool", "hot"),
    _spec("MUSIC_IDLE_EXIT_SEC", "music_idle_exit_sec", "music", "安静退出（秒）", "float", "hot",
          min=3.0, max=300.0, step=1.0),
    _spec("MUSIC_SOUND_FLOOR", "music_sound_floor", "music", "有声门限", "float", "hot",
          min=0.0, max=0.1, step=0.001),
    _spec("MUSIC_SNARE_ACCENT_ENABLED", "music_snare_accent_enabled", "music", "军鼓重音", "bool", "hot"),
    _spec("MUSIC_META_SOURCE", "music_meta_source", "music", "元数据来源", "choice", "hot",
          choices=["auto", "web", "applescript", "off"]),
    _spec("MUSIC_AUDIO_SOURCE", "music_audio_source", "music", "抓音源", "choice", "session",
          choices=["auto", "tap", "blackhole", "mic"]),
    _spec("MUSIC_AUDIO_DEVICE", "music_audio_device", "music", "抓音设备", restart="session"),
    _spec("MUSIC_AUDIO_DELAY_MS", "music_audio_delay_ms", "music", "延迟补偿（毫秒）", "float", "hot",
          min=0.0, max=5000.0, step=50.0),
    _spec("METADATA_POLL_SEC", "metadata_poll_sec", "music", "播放轮询（秒）", "float", "hot",
          min=0.5, max=15.0, step=0.5),
    _spec("METADATA_PAUSED_POLL_SEC", "metadata_paused_poll_sec", "music", "暂停轮询（秒）", "float",
          "hot", min=1.0, max=60.0, step=0.5),
    _spec("SPOTIFY_CLIENT_ID", "spotify_client_id", "music", "Spotify Client ID", "secret", "process"),
    _spec("SPOTIFY_TOKEN_PATH", None, "music", "Spotify token 路径", "path", "process"),
    _spec("DRUM_ENGINE", "drum_engine", "drums", "鼓件引擎", "choice", "hot",
          choices=["adtof", "v2", "legacy", "rt"]),
    _spec("DRUM_DEBUG_UI", "drum_debug_ui", "drums", "调试台", "bool", "process"),
    _spec("DRUM_DEBUG_PORT", "drum_debug_port", "drums", "调试台端口", "int", "process",
          min=1024, max=65535),
    # --- 存在感 / 情绪 ---
    _spec("PROACTIVE_GREET_ENABLED", "proactive_greet_enabled", "presence", "主动欢迎", "bool", "hot"),
    _spec("PROACTIVE_AWAY_SEC", "proactive_away_sec", "presence", "离开判定（秒）", "float", "hot",
          min=30.0, max=3600.0, step=30.0),
    _spec("PROACTIVE_COOLDOWN_SEC", "proactive_cooldown_sec", "presence", "欢迎冷却（秒）", "float",
          "hot", min=60.0, max=7200.0, step=60.0),
    _spec("PROACTIVE_SPEAK", "proactive_speak", "presence", "欢迎时说一句", "bool", "hot"),
    _spec("AFFECT_DOZE_AFTER", "affect_doze_after", "presence", "打盹阈值（秒）", "float", "hot",
          min=60.0, max=3600.0, step=30.0),
    _spec("AFFECT_VALENCE_TAU", "affect_valence_tau", "presence", "情绪衰减（秒）", "float", "hot",
          min=10.0, max=600.0, step=10.0),
    _spec("AFFECT_AROUSAL_TAU", "affect_arousal_tau", "presence", "唤醒衰减（秒）", "float", "hot",
          min=10.0, max=600.0, step=10.0),
    _spec("MIXER_HZ", "mixer_hz", "presence", "混合器频率", "float", "session",
          min=20.0, max=60.0, step=5.0),
)

BY_ENV = {row["env"]: row for row in SETTINGS}
SECRET_ENVS = frozenset(SECRETS)
