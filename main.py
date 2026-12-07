"""Reachy Mini application lifecycle.

两种模式：`voice`（完整对话：Silero VAD → STT → LLM → Qwen3-TTS + RobotVoiceFX）
与 `walle`（桌面宠物：VAD/视觉事件 → 程序化拟声 + 50Hz 姿态，不加载 STT/LLM/TTS）。
"""
import argparse
import asyncio
import os
import signal

from brain import vision_tool
from brain.chat_api import make_chat
from brain.runtime import SPEAK_HANGOVER, SPEAK_START_FRAMES, ReachyFSM
from brain.stt import STT
from brain.tts import make_tts
from brain.vad import VAD
from config import config
from robot.audio import DuplexAudio
from robot.connection import ReachyConnection
from robot.vision import FaceTracker

__all__ = ["SPEAK_HANGOVER", "SPEAK_START_FRAMES", "ReachyFSM"]


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """CLI 优先，环境变量兜底（REACHY_MODE / REACHY_FX / REACHY_FX_PARAMS）。"""
    parser = argparse.ArgumentParser(description="Reachy Mini")
    parser.add_argument("--mode", choices=("voice", "walle"),
                        default=os.environ.get("REACHY_MODE", "voice").strip().lower())
    parser.add_argument("--fx", default=os.environ.get("REACHY_FX", "eve_cute"))
    parser.add_argument("--fx-params",
                        default=os.environ.get("REACHY_FX_PARAMS", "fx_params.json"))
    return parser.parse_args(argv)


async def _run(mini, stop_event: asyncio.Event, *, duplex=None, vad_listen=None,
               vad_speak=None, stt=None, tts=None, llm=None, mode: str = "voice",
               fx: str = "eve_cute", fx_params: str | None = "fx_params.json") -> None:
    duplex = duplex if duplex is not None else DuplexAudio(gain=2.0)
    duplex.start()
    fsm = ReachyFSM(mini)
    fx_engine = None
    if mode == "voice" and fx != "none":   # 说话 PCM 走机器人调制器；包络仍取原始块
        from voice_fx import RobotVoiceFX

        fx_engine = duplex.fx = RobotVoiceFX(fx, params_path=fx_params)
        print(f"[FX] 声线预设 {fx_engine.preset}（{fx_params} 可热更新）", flush=True)
    from walle_pet import WallePetEngine

    pet = WallePetEngine()
    vision = FaceTracker(config.camera_keywords, config.camera_index, fps=config.vision_fps,
                         lost_seconds=config.vision_lost_seconds) if config.vision_enabled else None
    vision_tool.attach(vision)
    if vision is None or not vision.available:
        print("[GESTURE] 相机不可用，手势链路未生效（仅语音/律动）", flush=True)
    from music.tap import start_source

    fsm.capture, audio_mode = start_source(fsm.dsp, config.music_audio_source,
                                           config.music_audio_device)
    if audio_mode != "mic":
        from motion.audio_dsp import BLACKHOLE_BAND

        fsm.dsp.configure(BLACKHOLE_BAND)  # 无损音源：60–150Hz 低频桶
    tasks: list[asyncio.Task] = []
    fsm._duplex = duplex
    try:
        if mode == "walle":
            from brain.walle_mode import attach as attach_pet
            from brain.walle_mode import run_walle

            attach_pet(fsm, pet)                     # 拟声引擎接管姿态 + 音频出口
            tasks = [
                asyncio.create_task(fsm.motion_loop(stop_event, vision)),
                asyncio.create_task(run_walle(fsm, duplex, stop_event, vision, pet)),
            ]
        else:
            fsm.pet_audio = pet                      # 只出声（思考期 curious），不改姿态
            vad_listen = vad_listen or VAD(energy_threshold=0.013)   # 倾听门限
            vad_speak = vad_speak or VAD(energy_threshold=0.048)    # 播放期门限（防自激）
            fsm.vads = (vad_listen, vad_speak)
            stt = stt or (await asyncio.to_thread(STT))              # STT 初始化放线程
            tts = tts or (await asyncio.to_thread(make_tts))         # Qwen3 Serena 加载放线程
            llm = llm or make_chat()
            await llm.warmup()                             # 启动预热
            tasks = [
                asyncio.create_task(fsm.motion_loop(stop_event, vision)),
                asyncio.create_task(fsm.listen_loop(duplex, vad_listen, vad_speak, stt, stop_event)),
                asyncio.create_task(fsm.respond_loop(duplex, llm, tts, stop_event)),
            ]
        if config.drum_debug_ui:  # 本地频谱/标注台，DRUM_DEBUG_UI=1 才起
            from motion.drum_debug_server import serve

            tasks.append(serve())
        tasks.append(asyncio.create_task(stop_event.wait()))
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done: t.result()  # 任一协程异常即冒泡
    finally:
        fsm.interrupt_turn(duplex)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if vision is not None:
            vision.release()
        stop_capture = getattr(fsm.capture, "stop", None)
        if stop_capture is not None:
            stop_capture()
        duplex.stop()
        try:
            if close_tts := getattr(tts, "close", None):
                await close_tts()
        finally:
            if fx_engine is not None:
                fx_engine.close()
            if close_llm := getattr(llm, "close", None):
                await close_llm()
def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    print(f"[MODE] {args.mode}（fx={args.fx}）", flush=True)
    conn = ReachyConnection()
    loop, stop_event = asyncio.new_event_loop(), asyncio.Event()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    try:
        mini = conn.connect()  # 连接 + enable_motors + 上电软启动
        loop.run_until_complete(_run(mini, stop_event, mode=args.mode, fx=args.fx,
                                     fx_params=args.fx_params))
    except Exception as exc:  # noqa: BLE001 — 顶层入口报告失败，finally 归位
        print(f"[main] 优雅退出：{type(exc).__name__}: {exc}", flush=True)
    finally:
        conn.safe_shutdown()   # cancel_move + 平滑归位
        loop.close()
if __name__ == "__main__":
    main()
