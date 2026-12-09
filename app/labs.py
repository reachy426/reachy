"""Run existing CLI labs as cancellable subprocesses with streamed output."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from app.events import EventBus, redact
from app.finish_task import finish

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _bench_voice(params: dict[str, Any]) -> list[str]:
    audio = str(params.get("audio", "")).strip()
    mode = params.get("mode", "local")
    argv = [PY, "-u", "scripts/bench_voice.py", "--mode", str(mode), "--audio", audio]
    if mode == "local":
        argv += ["--llm-mode", str(params.get("llmMode", "local")),
                 "--runs", str(int(params.get("runs", 3)))]
    return argv


def _needs_network(lab_id: str, params: dict[str, Any]) -> bool:
    return lab_id == "vlm_probe" or (
        lab_id == "bench_voice" and (params.get("mode") == "live" or params.get("llmMode") == "cloud"))


LABS: dict[str, dict[str, Any]] = {
    "vision": {
        "title": "视觉自检（5s）",
        "desc": "相机/人脸检测常驻内存增量与 CPU，跑完即退。",
        "argv": lambda p: [PY, "-u", "scripts/selfcheck.py",
                          "--vision-seconds", str(float(p.get("seconds", 5)))],
        "long": False,
    },
    "vad": {
        "title": "VAD 自检",
        "desc": "Silero ONNX 帧级检测；可指定 16kHz 单声道 WAV。",
        "argv": lambda p: [PY, "-u", "scripts/selfcheck.py", "--vad"]
                          + (["--vad-wav", str(p["wav"])] if p.get("wav") else []),
        "long": False,
    },
    "soak": {
        "title": "满栈浸泡",
        "desc": "加载 STT/TTS/LLM 做真实解码，采样 RSS/Swap/CPU。需要 1 台空闲机器。",
        "argv": lambda p: [PY, "-u", "scripts/selfcheck.py",
                          "--full-stack-seconds", str(float(p.get("seconds", 60)))],
        "long": True,
    },
    "bench_voice": {
        "title": "语音双脑对照",
        "desc": "对照本地或云端语音；离线只允许本地语音和本地 LLM。",
        "argv": _bench_voice,
        "long": True,
        "requires": lambda p: [] if p.get("audio") else ["需要选择一个 16kHz WAV 录音"],
    },
    "bench_stt": {
        "title": "STT 语料基线",
        "desc": "JSONL 清单，逐条计算 CER/WER 与时延。",
        "argv": lambda p: [PY, "-u", "scripts/bench_stt.py", str(p.get("manifest", ""))]
                          + (["--engine", str(p["engine"])] if p.get("engine") else []),
        "long": True,
        "requires": lambda p: [] if p.get("manifest") else ["需要先准备语料清单 JSONL"],
    },
    "drum_eval": {
        "title": "鼓件评估",
        "desc": "四引擎对照：adtof / v2 / legacy / rt（需分轨目录）。",
        "argv": lambda p: [PY, "-u", "scripts/eval_drums.py",
                          "--engine", str(p.get("engine", "v2")),
                          "--genre", str(p.get("genre", "pop"))]
                          + (["--stems", str(p["stems"])] if p.get("stems") else []),
        "long": True,
    },
    "tts_ab": {
        "title": "TTS A/B",
        "desc": "同一句走两套声线参数，出声对比。",
        "argv": lambda p: [PY, "-u", "scripts/tts_ab.py"],
        "long": False,
    },
    "vlm_probe": {
        "title": "VLM 探测",
        "desc": "对当前 VLM 端点打一枪，确认识别可用。",
        "argv": lambda p: [PY, "-u", "scripts/vlm_probe.py", "--check"],
        "long": False,
    },
}


class LabRunner:
    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._starting: dict[str, asyncio.Future[None]] = {}
        self._network: set[str] = set()
        self._closed = False

    def catalog(self, offline: bool) -> list[dict[str, Any]]:
        return [{"id": key, "title": spec["title"], "desc": spec["desc"], "long": spec["long"],
                 "running": key in self._starting or key in self._tasks,
                 "needsNetwork": (network := _needs_network(key, {})),
                 **({"blocked": "离线模式禁止外部请求" if network else ""} if offline else {})}
                for key, spec in LABS.items()]

    def blocked(self, lab_id: str, params: dict[str, Any], offline: bool) -> str:
        spec = LABS.get(lab_id)
        if spec is None:
            return "未知实验"
        if offline and _needs_network(lab_id, params):
            return "离线模式禁止外部请求"
        check = spec.get("requires")
        return (check(params) or [""])[0] if check else ""

    async def run(self, lab_id: str, params: dict[str, Any], offline: bool) -> dict[str, Any]:
        if (reason := self.blocked(lab_id, params, offline)):
            raise ValueError(reason)
        if self._closed:
            raise ValueError("后端正在退出")
        if lab_id in self._starting or lab_id in self._tasks:
            raise ValueError("该实验已在运行")
        argv = LABS[lab_id]["argv"](params)
        started = self._starting[lab_id] = asyncio.get_running_loop().create_future()
        if _needs_network(lab_id, params):
            self._network.add(lab_id)
        try:
            return await finish(self._spawn(lab_id, argv))
        finally:
            self._starting.pop(lab_id)
            if lab_id not in self._procs:
                self._network.discard(lab_id)
            started.set_result(None)

    async def _spawn(self, lab_id: str, argv: list[str]) -> dict[str, Any]:
        if self._closed:
            raise ValueError("后端正在退出")
        if lab_id in self._network and os.environ.get("REACHY_OFFLINE") == "1":
            raise ValueError("离线模式禁止外部请求")
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=str(ROOT), stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        self._procs[lab_id] = proc
        self.bus.emit("lab", event="start", id=lab_id, argv=argv)
        self._tasks[lab_id] = asyncio.create_task(self._pump(lab_id, proc))
        return {"id": lab_id, "pid": proc.pid, "argv": argv}

    async def _pump(self, lab_id: str, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while True:
            try:
                line = await proc.stdout.readline()
            except ValueError:  # StreamReader drops the oversized line.
                continue
            if not line:
                break
            self.bus.emit("lab", event="line", id=lab_id, line=redact(line.decode(errors="ignore").rstrip()))
        code = await proc.wait()
        self._procs.pop(lab_id, None)
        self._tasks.pop(lab_id, None)
        self._network.discard(lab_id)
        self.bus.emit("lab", event="exit", id=lab_id, code=code,
                      ok=code == 0, artifact="bench_out/")

    async def cancel(self, lab_id: str) -> bool:
        if started := self._starting.get(lab_id):
            await asyncio.shield(started)
        proc = self._procs.get(lab_id)
        if proc is None or proc.returncode is not None:
            return False
        try:
            proc.terminate()
        except ProcessLookupError:
            return False
        self.bus.emit("lab", event="cancelled", id=lab_id)
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
        return True

    async def stop_network(self) -> None:
        await asyncio.gather(*(self.cancel(lab_id) for lab_id in tuple(self._network)))

    async def stop_all(self) -> None:
        self._closed = True
        await asyncio.gather(*(self.cancel(lab_id) for lab_id in self._starting.keys() | self._procs.keys()))
        tasks = tuple(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
