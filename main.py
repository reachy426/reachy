"""Reachy Mini application lifecycle.

两种模式：`voice`（完整对话：Silero VAD → STT → LLM → Qwen3-TTS + RobotVoiceFX）
与 `walle`（桌面宠物：VAD/视觉事件 → 程序化拟声 + 50Hz 姿态，不加载 STT/LLM/TTS）。
"""
import argparse
import asyncio
import os
import signal

from app.interaction_owner import InteractionBusy, interaction_owner
from app.session import RobotSession
from brain.chat_api import make_chat
from brain.runtime import SPEAK_HANGOVER, SPEAK_START_FRAMES, ReachyFSM
from brain.stt import STT
from brain.tts import TTSConfigurationError, make_tts, preflight_tts
from brain.vad import VAD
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
    """启动会话并阻塞到结束；注入参数供测试与基线脚本复用。"""
    session = RobotSession(mini, factories={
        "duplex": DuplexAudio, "chat": make_chat, "stt": STT,
        "tts": make_tts, "vad": VAD, "vision": FaceTracker,
    })
    try:
        await session.start(mode=mode, fx=fx, fx_params=fx_params or "fx_params.json",
                            stop_event=stop_event, duplex=duplex, vad_listen=vad_listen,
                            vad_speak=vad_speak, stt=stt, tts=tts, llm=llm)
        await session.wait()
    finally:
        await session.stop()


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.mode == "voice":
        try:
            preflight_tts()
        except TTSConfigurationError as exc:
            print(f"[main] 未启动互动：{exc}", flush=True)
            raise SystemExit(2) from None
    try:
        with interaction_owner():
            _interact(args)
    except InteractionBusy as exc:
        print(f"[main] {exc}", flush=True)
        raise SystemExit(2) from None


def _interact(args: argparse.Namespace) -> None:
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
