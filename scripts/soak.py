"""scripts/soak.py — 满栈浸泡：RSS/Swap/FPS/CPU 峰值 + 断网切本地再回云演练。"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import time
from pathlib import Path

import numpy as np

SAMPLE_SECONDS = 5.0
_SWAP = re.compile(r"used = ([\d.]+)M")


def swap_used_mb() -> float | None:
    out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, check=False)
    found = _SWAP.search(out.stdout)
    return float(found.group(1)) if found else None


def rss_mb(pid: int | None = None) -> float:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid or os.getpid())],
                         capture_output=True, text=True, check=False)
    txt = out.stdout.strip().split()
    return round(int(txt[-1]) / 1024, 1) if txt and txt[-1].isdigit() else 0.0


def child_rss_mb(parent: int | None = None) -> float:
    """TTS worker 等直系子进程合计 RSS。"""
    out = subprocess.run(["pgrep", "-P", str(parent or os.getpid())],
                         capture_output=True, text=True, check=False)
    return round(sum(rss_mb(int(pid)) for pid in out.stdout.split() if pid.isdigit()), 1)


def cpu_pct(pid: int | None = None) -> float:
    out = subprocess.run(["ps", "-o", "%cpu=", "-p", str(pid or os.getpid())],
                         capture_output=True, text=True, check=False)
    try:
        return float(out.stdout.strip().split()[-1])
    except (ValueError, IndexError):
        return 0.0


class Sampler:
    def __init__(self) -> None:
        self.main: list[float] = []
        self.child: list[float] = []
        self.cpu: list[float] = []

    def sample(self) -> None:
        self.main.append(rss_mb())
        self.child.append(child_rss_mb())
        self.cpu.append(cpu_pct())

    def report(self, seconds: float, swap_before: float | None, swap_after: float | None,
               fps: float | None, drill: dict) -> dict:
        delta = (None if swap_before is None or swap_after is None
                 else round(swap_after - swap_before, 1))
        return {"seconds": round(seconds, 1), "samples": len(self.main),
                "rss_peak_main_mb": max(self.main, default=0.0),
                "rss_peak_tts_mb": max(self.child, default=0.0),
                "rss_last_main_mb": self.main[-1] if self.main else 0.0,
                "swap_before_mb": swap_before, "swap_after_mb": swap_after, "swap_delta_mb": delta,
                "cpu_peak_pct": max(self.cpu, default=0.0), "vision_fps": fps, "drill": drill}


async def _engine(chat) -> str:
    try:
        segs = [seg async for seg in chat.speech_segments("你好，你是谁？", lambda: None)]
        return f"{chat.engine}:{'ok' if any(seg.strip() for seg in segs) else 'empty'}"
    except Exception as exc:  # noqa: BLE001 — 断网演练就是要记录失败类型
        return f"{chat.engine}:{type(exc).__name__}"


async def _drill(chat) -> dict:
    """云端在线 → 模拟断网 → 恢复，各取一次 engine 判定。"""
    import httpx

    cloud = getattr(chat, "_cloud", None)
    if cloud is None:
        return {"skipped": "no cloud client"}
    online = await _engine(chat)
    original = cloud.stream

    async def offline(*_args, **_kwargs):
        raise httpx.ConnectError("soak drill: simulated offline")
        yield  # pragma: no cover — 保持 async generator 语义

    cloud.stream = offline
    try:
        dropped = await _engine(chat)
    finally:
        cloud.stream = original
    return {"cloud": online, "offline": dropped, "recovered": await _engine(chat)}


async def _session(seconds: float, drill: bool) -> dict:
    from brain.chat_api import make_chat
    from brain.stt import STT
    from brain.tts import make_tts
    from config import config

    stt = await asyncio.to_thread(STT)
    chat = make_chat()
    tts = await asyncio.to_thread(make_tts)
    await chat.warmup()
    warm_started = time.monotonic()
    await stt.transcribe(np.zeros(16000, dtype=np.float32))  # 首次 decode 才加载权重，先钉住常驻
    async for _chunk in tts.stream("你好。"):
        pass
    warmup_s = round(time.monotonic() - warm_started, 1)
    tracker = None
    if config.vision_enabled:
        from robot.vision import FaceTracker

        tracker = FaceTracker(config.camera_keywords, config.camera_index, fps=config.vision_fps,
                              lost_seconds=config.vision_lost_seconds)
        if not tracker.available:
            tracker = None
    sampler, swap_before = Sampler(), swap_used_mb()
    started, last_drill = time.monotonic(), 0
    drill_report: dict = {"ran": False}
    try:
        while (now := time.monotonic()) - started < seconds:
            sampler.sample()
            if drill and last_drill < 1 and now - started >= seconds / 3:
                last_drill += 1
                drill_report = {"ran": True, **await _drill(chat)}
            elif tracker is not None:
                tracker.latest()  # 保持视觉线程被真实消费，FPS 才有意义
            await asyncio.sleep(SAMPLE_SECONDS)
        elapsed = time.monotonic() - started
        fps = round(tracker.frames / elapsed, 2) if tracker is not None and elapsed > 0 else None
    finally:
        if tracker is not None:
            tracker.release()
        await tts.close()
        await chat.close()
    report = sampler.report(time.monotonic() - started, swap_before, swap_used_mb(), fps, drill_report)
    report.update({"warmup_s": warmup_s, "stt_engine": config.stt_engine, "llm_mode": config.llm_mode,
                   "model": config.llm_model, "tts_model": config.tts_model_dir.rsplit("/", 1)[-1]})
    del stt  # 仅用于确认满栈常驻内存已计入 RSS
    return report


def run(seconds: float, out_dir: Path) -> int:
    report = asyncio.run(_session(seconds, drill=True))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"soak_{int(seconds)}s.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[浸泡] {report['seconds']}s  主进程峰值={report['rss_peak_main_mb']}MB  "
          f"TTS峰值={report['rss_peak_tts_mb']}MB  SwapΔ={report['swap_delta_mb']}MB  "
          f"CPU峰值={report['cpu_peak_pct']}%  FPS={report['vision_fps']}")
    print(f"[演练] {report['drill']}")
    print(f"[报告] {path}")
    return 0
