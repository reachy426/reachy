"""Generate matching Serena WAVs; select mixed language via TTS_MIXED_LANGUAGE."""
import asyncio
import tempfile
import wave
from pathlib import Path

import numpy as np

from brain.qwen3_tts import SAMPLE_RATE, Qwen3TTS
from config import config


async def main() -> None:
    directory = Path(tempfile.gettempdir()) / "reachy-tts-ab"
    directory.mkdir(exist_ok=True)
    tts = await asyncio.to_thread(Qwen3TTS)
    texts = ("今天下午我们去附近的公园散步，顺路买一点新鲜水果。", "好。", "我用 Python 写代码。")
    try:
        for name, text in zip(("long-zh", "short-zh", "mixed"), texts, strict=True):
            chunks = [chunk async for chunk in tts.stream(text)]
            if not chunks:
                raise RuntimeError(f"No audio for {name}")
            pcm = (np.clip(np.concatenate(chunks), -1, 1) * 32767).astype("<i2")
            path = directory / f"{config.tts_mixed_language}-{name}.wav"
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                out.writeframes(pcm.tobytes())
            print(path)
    finally:
        await tts.close()


if __name__ == "__main__":
    asyncio.run(main())
