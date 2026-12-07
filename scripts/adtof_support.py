"""scripts/adtof_support.py — ADTOF 预训练 Frame_RNN 的加载 / 特征 / ONNX 导出与推理。

权重与实现来自 ADTOF-pytorch（xavriley/ADTOF-pytorch，Apache-2.0 包装的
CC BY-NC-SA 4.0 权重，**仅限非商业用途**）。本文件不内嵌权重，运行时通过
--adtof-src 指向本地 checkout（默认 ~/Desktop/adtof_pt/src）。

模型：conv(32,64) → 3×BiGRU(60) → FC(5)，449 741 参数（fp32 ≈ 1.8 MB）。
输入：(1, T, 84, 1) 的 44.1kHz / 10ms 帧对数滤波组特征；输出 (1, T, 5)。
类别顺序 LABELS_5 = [35 kick, 38 snare, 47 tom, 42 hihat, 49 crash]。
"""
from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

import numpy as np

SR = 44100
FPS = 100
DEFAULT_SRC = Path.home() / "Desktop" / "adtof_pt" / "src"
CLASSES_5 = ("kick", "snare", "tom", "hat", "crash")
# 每类峰值门限（ADTOF 官方默认）
THRESHOLDS = (0.22, 0.24, 0.32, 0.22, 0.30)


def _stub_pretty_midi() -> None:
    """只做推理：把 pretty_midi 换成惰性桩，避免为一个 MIDI 导出装依赖。"""
    if "pretty_midi" in sys.modules:
        return
    pm = types.ModuleType("pretty_midi")
    for name in ("PrettyMIDI", "Note", "Instrument"):
        setattr(pm, name, object)
    sys.modules["pretty_midi"] = pm


def load_package(src: Path | None = None):
    """返回 adtof_pytorch 包（导入前补齐 pretty_midi 桩）。"""
    _stub_pretty_midi()
    root = str(Path(src or DEFAULT_SRC).expanduser())
    if root not in sys.path:
        sys.path.insert(0, root)
    return importlib.import_module("adtof_pytorch")   # 依赖外部 checkout，延迟导入


def load_model(weights: Path | None = None, src: Path | None = None):
    """返回 (model, processor)，权重默认取包内 data/adtof_frame_rnn_pytorch_weights.pth。"""
    pkg = load_package(src)
    model_mod = sys.modules["adtof_pytorch.model"]
    audio_mod = sys.modules["adtof_pytorch.audio"]
    processor = audio_mod.create_adtof_processor()
    model = model_mod.create_frame_rnn_model(n_bins=processor.n_bins)
    path = Path(weights) if weights else Path(
        str(pkg.__file__).replace("__init__.py", "data/adtof_frame_rnn_pytorch_weights.pth"))
    if not path.exists():
        raise SystemExit(f"找不到 ADTOF 权重：{path}")
    model = model_mod.load_pytorch_weights(model, str(path), strict=False)
    model.eval()
    return model, processor


def features(mono44k: np.ndarray, processor) -> np.ndarray:
    """44.1kHz 单声道 → (T, 84, 1) 对数滤波组特征。"""
    stft = processor.compute_stft(mono44k.astype(np.float32, copy=False))
    filtered = processor.apply_filterbank(stft)
    return filtered.T[:, :, None].astype(np.float32, copy=False)


def activations(model, feats: np.ndarray, chunk: int = 400) -> np.ndarray:
    """离线整轨前向（按 chunk 分段，避免长曲占内存），返回 (T, 5)。"""
    import torch

    out = []
    with torch.no_grad():
        for start in range(0, feats.shape[0], chunk):
            block = torch.from_numpy(feats[start:start + chunk][None])
            out.append(model(block).numpy()[0])
    if not out:
        return np.zeros((0, len(CLASSES_5)), dtype=np.float32)
    return np.concatenate(out, axis=0)


def pick_peaks(acts: np.ndarray, src: Path | None = None) -> dict[str, list[float]]:
    """按官方门限/后处理取峰，返回 {class: [秒, ...]}。"""
    load_package(src)
    post = sys.modules["adtof_pytorch.post_processing"]
    picker = post.PeakPicker(thresholds=list(THRESHOLDS), fps=FPS)
    result = picker.pick(acts)[0]
    labels = post.LABELS_5
    return {name: list(result.get(int(lab), [])) for name, lab in zip(CLASSES_5, labels)}


def export_onnx(model, path: Path, frames: int = 206) -> Path:
    """导出固定窗口 ONNX（BiGRU 完整保留），返回文件路径。"""
    import torch

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.zeros(1, frames, 84, 1)
    torch.onnx.export(model, (dummy,), str(path), input_names=["feats"],
                      output_names=["acts"], opset_version=17, dynamo=False)
    return path


class OnnxRunner:
    """ONNX Runtime 推理器：一次前向一个滑窗（CPU）。"""

    def __init__(self, path: Path) -> None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1          # 实时链只需要单线程
        self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        self.name = self.session.get_inputs()[0].name

    def run(self, window: np.ndarray) -> np.ndarray:
        outputs = self.session.run(None, {self.name: window[None].astype(np.float32)})
        return np.asarray(outputs[0], dtype=np.float32)[0]
