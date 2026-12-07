"""scripts/drum_ui.py — 只抓音 + 开调试台，不连机器人硬件。

开着 Spotify 听歌即可观察 12 频段响应、四类判定与漏检/错判标记。
`DRUM_DEBUG_UI` 默认置 1；`MUSIC_AUDIO_SOURCE=tap|blackhole` 指定无损音源，
缺省走麦克风（手机外放也能听，量化到 16kHz）。
"""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault("DRUM_DEBUG_UI", "1")


def _capture():
    from config import config
    from motion.audio_dsp import AudioDsp
    from music.tap import start_source

    dsp = AudioDsp()
    capture, mode = start_source(dsp, config.music_audio_source, config.music_audio_device)
    if capture is None:
        print("[DEBUG] 音源=麦克风；要无损请设 MUSIC_AUDIO_SOURCE=blackhole 并给设备名", flush=True)
    return dsp, capture, mode


async def _meta_loop() -> None:
    from motion import drum_debug_bus as debug
    from music.applescript import AppleScriptSource, position

    source = AppleScriptSource()
    debug.bus.set_calibrator(position)
    while True:
        playback = await asyncio.to_thread(source.poll)
        debug.bus.publish_meta(playback)
        await asyncio.sleep(3.0)


async def main() -> None:
    from motion.drum_debug_server import serve

    _dsp, capture, mode = _capture()
    print(f"[DEBUG] 音源={mode}；Ctrl-C 退出", flush=True)
    task = serve()
    try:
        await asyncio.gather(task, _meta_loop())
    finally:
        if stop := getattr(capture, "stop", None):
            stop()
        task.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
