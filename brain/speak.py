"""brain/speak.py — LLM 句流 → TTS 句内流 → 全双工播放（turn_id 防回流）。"""

from __future__ import annotations

import asyncio
from contextlib import aclosing
from typing import Callable

from robot.audio import rms


async def stream_speak(turn: int, text: str, llm, tts, duplex, stop_event: asyncio.Event,
                       is_current: Callable[[], bool], on_start: Callable[[], None],
                       set_rms: Callable[[float], None],
                       on_segment: Callable[[str], None] | None = None) -> None:
    """流式生成 + 逐句 TTS + 逐块写播放队列；断流不拖垮主循环。"""
    q: asyncio.Queue[str | None] = asyncio.Queue()

    async def _stream() -> None:
        try:
            async for seg in llm.stream_sentences(text):
                if stop_event.is_set() or not is_current():
                    return
                q.put_nowait(seg)
        finally:
            q.put_nowait(None)

    async def _speaker() -> None:
        first = True
        while True:
            seg = await q.get()
            if seg is None:
                return
            if on_segment is not None:
                on_segment(seg)
            async with aclosing(tts.stream(seg)) as chunks:
                async for chunk in chunks:
                    if stop_event.is_set() or not is_current():
                        return
                    if chunk.size == 0:
                        continue
                    if first:
                        first = False
                        on_start()
                    set_rms(rms(chunk))
                    await duplex.write(chunk)

    try:
        await asyncio.gather(_stream(), _speaker())
    except Exception as exc:  # LLM/TTS 断流不拖垮主循环
        print(f"[LLM] 流中断({type(exc).__name__})：{exc}", flush=True)
    finally:
        set_rms(0.0)
