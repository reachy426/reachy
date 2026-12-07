"""scripts/drum_ui.py — 只抓音 + 开调试台，不连机器人硬件。

开着 Spotify 听歌即可观察 12 频段响应、四类判定与漏检/错判标记。
音源默认 Process Tap（`music/tap.py` 的 `audio_tap`，16kHz 无损、不经过声卡）；
tap 不可用/无权限时自动降级麦克风。用 `MUSIC_AUDIO_SOURCE=blackhole|mic` 可覆盖。
首次运行需给终端「系统设置 > 隐私与安全性 > 屏幕与系统音频录制」权限。
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("DRUM_DEBUG_UI", "1")
os.environ.setdefault("MUSIC_AUDIO_SOURCE", "tap")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 直接 python scripts/... 也能导入 motion


def _capture():
    from config import config
    from motion.dsp_factory import make_dsp
    from music.tap import start_source

    dsp = make_dsp()
    capture, mode = start_source(dsp, config.music_audio_source, config.music_audio_device)
    if capture is None:
        print("[DEBUG] Process Tap 不可用，已降级麦克风；"
              "要无损请检查 audio_tap 权限或设 MUSIC_AUDIO_SOURCE=blackhole", flush=True)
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
