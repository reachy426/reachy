"""scripts/selfcheck.py — 部署自检：设备探测、视觉内存增量、整机总 RSS、FPS/CPU。

用法（运行时 venv）：
  python scripts/selfcheck.py [--vision-seconds 5 | --vad [--vad-wav FILE]]
  python scripts/selfcheck.py --full-stack-seconds 600   # M4 满栈浸泡（RSS/Swap/FPS/断网演练）
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _rss_kb(pid: int | None = None) -> int:
    pid = pid or os.getpid()
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, check=False)
    txt = out.stdout.strip()
    return int(txt.split()[-1]) if txt else 0


def _cpu_pct(pid: int) -> float:
    out = subprocess.run(["ps", "-o", "%cpu=", "-p", str(pid)], capture_output=True, text=True, check=False)
    try:
        return float(out.stdout.strip().split()[-1])
    except (ValueError, IndexError):
        return 0.0


def _total_rss_kb() -> int:
    out = subprocess.run(["ps", "-axo", "rss="], capture_output=True, text=True, check=False)
    return sum(int(x) for x in out.stdout.split() if x.lstrip("-").isdigit())


def _devices() -> None:
    print("[1] 设备探测")
    try:
        import sounddevice as sd
        duplex = [(i, d["name"]) for i, d in enumerate(sd.query_devices())
                  if d["max_input_channels"] > 0 and d["max_output_channels"] > 0]
        body = "；".join(f"[{i}]{n}" for i, n in duplex) or "无"
        print(f"  音频(全双工) {len(duplex)} 台：{body}")
    except Exception as exc:  # noqa: BLE001
        print(f"  音频枚举失败：{exc}")
    try:
        import AVFoundation as AV
        # PyObjC loads these framework members dynamically.
        devs = AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo)  # ty: ignore[missing-attribute]
        print(f"  相机 {len(devs)} 台：{[(d.localizedName()) for d in devs] or '无'}")
    except Exception as exc:  # noqa: BLE001
        print(f"  相机枚举失败：{exc}")


def _vision(seconds: float) -> None:
    from config import config
    from robot.vision import FaceTracker
    print(f"[2] 视觉自检（{seconds}s，目标 {config.vision_fps} FPS，CPU 强制）")
    before = _rss_kb()
    tracker = FaceTracker(config.camera_keywords, config.camera_index,
                          fps=config.vision_fps, lost_seconds=config.vision_lost_seconds)
    if not tracker.available:
        print("  视觉不可用（无相机/未授权/依赖缺失）→ 降级 no-op，内存增量 0")
        return
    time.sleep(0.5)
    samples: list[float] = []
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        samples.append(_cpu_pct(os.getpid()))
        time.sleep(0.25)
    elapsed = time.monotonic() - t0
    after = _rss_kb()
    face = tracker.latest()
    tracker.release()
    fps = tracker.frames / elapsed if elapsed > 0 else 0.0
    cpu = max(samples) if samples else 0.0
    print(f"  检测 FPS={fps:.1f}  CPU峰值={cpu:.1f}%  {'有人脸' if face is not None else '无人脸/超时'}")
    print(f"  视觉内存增量={after - before} KB  视觉进程 RSS={after} KB")


def _vad(wav: Path | None) -> None:
    import numpy as np

    from brain.vad import VAD
    from robot.audio import FRAME_SAMPLES
    from scripts.voice_replay import load_wav

    vad = VAD()
    silence = np.zeros(FRAME_SAMPLES, dtype=np.float32)
    started = time.perf_counter()
    if any(vad.is_speech(silence) for _ in range(100)):
        raise RuntimeError("VAD misclassified digital silence")
    latency = (time.perf_counter() - started) * 10  # 100 frames → mean milliseconds
    print(f"[VAD] 100 帧静音通过；平均 {latency:.3f}ms/帧")
    if wav is not None:
        audio = np.frombuffer(load_wav(wav), dtype="<i2").astype(np.float32) / 32768
        audio = np.pad(audio, (0, -audio.size % FRAME_SAMPLES))
        vad.reset()
        decisions = [vad.is_speech(frame) for frame in audio.reshape(-1, FRAME_SAMPLES)]
        if not any(decisions):
            raise RuntimeError("VAD did not detect speech in the supplied WAV")
        print(f"[VAD] WAV 检出 {sum(decisions)}/{len(decisions)} 帧语音")
    vad.reset()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vision-seconds", type=float, default=5.0)
    ap.add_argument("--vad", action="store_true", help="只跑离线 Silero ONNX 自检")
    ap.add_argument("--vad-wav", type=Path, help="16 kHz mono PCM16 WAV，需含语音")
    ap.add_argument("--full-stack-seconds", type=float, default=0.0,
                    help="满栈浸泡时长（M4 基线 600s）；报告写入 bench_out/soak_<N>s.json")
    ap.add_argument("--soak-out", type=Path, default=Path("bench_out"), help="浸泡报告目录")
    args = ap.parse_args()
    if args.full_stack_seconds > 0:
        from scripts.soak import run as run_soak

        raise SystemExit(run_soak(args.full_stack_seconds, args.soak_out))
    if args.vad:
        _vad(args.vad_wav)
        return
    if args.vad_wav:
        ap.error("--vad-wav requires --vad")
    _devices()
    _vision(args.vision_seconds)
    total = _total_rss_kb()
    print(f"[3] 整机总 RSS={total // 1024} MB（{total} KB）")


if __name__ == "__main__":
    main()
