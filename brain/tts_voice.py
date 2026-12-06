"""brain/tts_voice.py — TTS 音色模式与推理参数：preset(Serena) / clone(参考音频)，不依赖 mlx。"""
import re

from config import config

REF_RATE = 24000  # speaker encoder 只接受 24kHz 参考音频
SPEAKER = "Serena"  # 中英同一人声；Ryan 是男声，不能拿来补口音
STREAM_INTERVAL = 0.32  # 每块约 0.32s 音频（12.5Hz 下 ~4 token）
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def language(text: str) -> str:
    han = bool(_HAN.search(text))
    latin = any(ch.isascii() and ch.isalpha() for ch in text)
    if han and latin:
        return config.tts_mixed_language
    return "English" if latin else "Chinese"


def temperature(lang: str) -> float:
    return config.tts_en_temperature if lang == "English" else config.tts_zh_temperature


def budget(text: str) -> int:
    han = len(_HAN.findall(text))
    lat = sum(ch.isascii() and ch.isalpha() for ch in text)
    return min(512, 8 + han * 4 + lat)  # 12.5Hz 下说完即停，不给长句截断


def synthesis_options(text: str) -> dict:  # CustomVoice：预置 speaker
    lang = language(text)
    return {"text": text, "speaker": SPEAKER, "language": lang, "temperature": temperature(lang),
            "top_p": config.tts_top_p, "repetition_penalty": config.tts_repetition_penalty,
            "max_tokens": budget(text), "stream": True, "streaming_interval": STREAM_INTERVAL}


def clone_options(text: str, ref, ref_text: str) -> dict:  # Base：ref_audio+ref_text 走 ICL 克隆
    lang = language(text)
    return {"text": text, "ref_audio": ref, "ref_text": ref_text, "lang_code": lang,
            "temperature": temperature(lang), "top_p": config.tts_top_p,
            "repetition_penalty": config.tts_repetition_penalty, "max_tokens": budget(text),
            "stream": True, "streaming_interval": STREAM_INTERVAL}


def clone_ref(model) -> tuple[object, str]:
    """启动时编码一次参考音频；之后每轮复用 embedding，零额外推理延迟。"""
    if not (config.tts_ref_audio and config.tts_ref_text):
        raise RuntimeError("TTS_VOICE_MODE=clone 需要 TTS_REF_AUDIO 与 TTS_REF_TEXT")
    if getattr(model, "speaker_encoder", None) is None:
        raise RuntimeError("clone 需要 *-Base 权重（CustomVoice 无 speaker encoder），"
                           "请用 TTS_MODEL_DIR 指向 ...-Base-8bit")
    from mlx_audio.utils import load_audio  # ty: ignore[import-not-found] — 仅 worker 环境

    ref = load_audio(config.tts_ref_audio, sample_rate=REF_RATE)
    embed = model.extract_speaker_embedding(ref, sr=REF_RATE)

    def cached(audio, sr: int = REF_RATE):  # 库内每轮都调用，直接返回预热结果
        return embed

    model.extract_speaker_embedding = cached
    return ref, config.tts_ref_text


def release_cache(idle: bool) -> None:
    """播报结束且无排队请求 → 归还 Metal 缓存，防长期运行碎片缓涨。"""
    if not idle:
        return
    try:
        import mlx.core as mx
        mx.clear_cache()
    except Exception:  # noqa: BLE001 — 非 worker 环境没有 mlx
        return
