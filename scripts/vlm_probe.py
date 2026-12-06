"""scripts/vlm_probe.py — 查 VLM 仓库产物、给启动命令、量当前端点延迟。

    python scripts/vlm_probe.py                 # 探测 Cactus-Compute/mirage 的产物类型
    python scripts/vlm_probe.py --check         # 用当前 VLM_* 配置打一枪，量延迟
    python scripts/vlm_probe.py --check --url http://127.0.0.1:8082 --model Cactus-Compute/mirage

只读：不下载权重、不改配置。--check 会临时合成一张 JPEG（PIL 可用时），
发一次 /v1/chat/completions，打印状态、首包、总耗时与返回文本。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CACTUS_PY = "~/cactus-venv/bin/python"
HF_API = "https://huggingface.co/api/models/{repo}?blobs=true"
DEGRADED = ("看不清", "看不到画面")


def format_size(size: float | None) -> str:
    if not size:
        return "?"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f}{unit}" if unit == "B" else f"{value:.1f}{unit}"
        value /= 1024
    return f"{value:.1f}GB"


def classify(files: list[str], library: str = "") -> tuple[str, str]:
    """按产物判定部署方式，返回 (kind, 唯一启动命令)。"""
    lower = [name.lower() for name in files]
    has = lambda suffix: any(n.endswith(suffix) for n in lower)
    gguf = next((name for name in files if name.lower().endswith(".gguf")), "")
    if "cactus" in (library or "").lower() or has(".cact"):
        return "cactus", (f"{CACTUS_PY} scripts/vlm_mirage_server.py --port 8082 --warm")
    if gguf:
        return "gguf", f"llama-server -m {gguf} -c 4096 --port 8082"
    if "config.json" in lower and (has(".safetensors") or has(".npz")):
        return "mlx", "mlx_vlm.server --model Cactus-Compute/mirage --port 8082"
    return "unknown", "未识别产物：查看仓库 README 的推理接口后再定"


def summarize(payload: dict) -> str:
    """把 HF API 响应压成几行给人看：产物、大小、许可、启动命令。"""
    files = [str(row.get("rfilename") or "") for row in payload.get("siblings") or []]
    blobs = {str(row.get("rfilename") or ""): (row.get("lfs") or {}).get("size") or row.get("size")
             for row in payload.get("siblings") or []}
    library = str(payload.get("library_name") or "")
    license_ = str((payload.get("cardData") or {}).get("license") or "?")
    kind, command = classify(files, library)
    weights = {name: size for name, size in blobs.items()
               if name.endswith((".cact", ".gguf", ".safetensors"))}
    detail = " ".join(f"{name}={format_size(size)}" for name, size in weights.items()) or "无权重文件"
    return "\n".join([
        f"仓库: {payload.get('id') or '?'}  library={library or '?'}  license={license_}",
        f"权重: {detail}",
        f"判定: {kind}",
        f"启动: {command}",
    ])


def probe(repo: str) -> dict:
    request = urllib.request.Request(HF_API.format(repo=repo),
                                     headers={"User-Agent": "ReachyMini/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode() or "{}")


def sample_jpeg() -> bytes:
    """合成一张带蓝色方块与文字的测试图；没有 PIL 时退化成纯色 8x8。"""
    try:
        import io

        from PIL import Image, ImageDraw
    except ImportError:
        return base64.b64decode(
            b"/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
            b"HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAIAAgBAREA/8QAHwAAAQUBAQEB"
            b"AAAAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1Fh"
            b"ByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZ"
            b"WmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG"
            b"x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/APn+v//Z")
    image = Image.new("RGB", (640, 400), (248, 246, 240))
    draw = ImageDraw.Draw(image)
    draw.rectangle([80, 200, 260, 340], fill=(40, 90, 170))
    draw.text((90, 40), "HELLO 12", fill=(20, 20, 20))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def check(url: str, model: str, timeout: float, jpeg: bytes) -> dict:
    """打一枪 /v1/chat/completions，返回状态/耗时/文本，失败也返回结构化结果。"""
    base = url.rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
    body = {"model": model, "max_tokens": 120, "temperature": 0.2,
            "messages": [{"role": "system", "content": "只描述客观可见内容。"},
                         {"role": "user", "content": [
                             {"type": "text", "text": "画面里有什么？"},
                             {"type": "image_url", "image_url": {
                                 "url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}]}]}
    request = urllib.request.Request(endpoint, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": "Bearer local"})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            first = time.perf_counter() - started
            payload = json.loads(raw or b"{}")
            text = str(payload["choices"][0]["message"]["content"])
            return {"ok": True, "status": response.status, "first_ms": first * 1000,
                    "total_ms": (time.perf_counter() - started) * 1000,
                    "text": " ".join(text.split())[:160], "degraded": text.strip() in DEGRADED}
    except urllib.error.HTTPError as exc:
        detail = " ".join((exc.read() or b"").decode(errors="ignore").split())[:160]
        return {"ok": False, "status": exc.code, "first_ms": 0.0,
                "total_ms": (time.perf_counter() - started) * 1000,
                "text": detail, "degraded": True}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "status": 0, "first_ms": 0.0,
                "total_ms": (time.perf_counter() - started) * 1000,
                "text": f"{type(exc).__name__}: {exc}", "degraded": True}


def check_line(result: dict) -> str:
    state = "OK" if result["ok"] and not result["degraded"] else "DEGRADED"
    return (f"[{state}] HTTP {result['status']} first={result['first_ms']:.0f}ms "
            f"total={result['total_ms']:.0f}ms text={result['text']!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VLM 产物探测与端点自检")
    parser.add_argument("--repo", default="Cactus-Compute/mirage")
    parser.add_argument("--check", action="store_true", help="对当前 VLM 端点打一枪")
    parser.add_argument("--url", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--timeout", type=float, default=0.0)
    parser.add_argument("--jpeg", default="", help="用指定 JPEG 代替合成测试图")
    args = parser.parse_args(argv)

    if args.check:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from config import config

        url = args.url or config.vlm_base_url
        model = args.model or config.vlm_model or "Cactus-Compute/mirage"
        timeout = args.timeout or config.vlm_timeout
        jpeg = Path(args.jpeg).read_bytes() if args.jpeg else sample_jpeg()
        result = check(url, model, timeout, jpeg)
        print(f"endpoint={url} model={model} timeout={timeout:.1f}s jpeg={len(jpeg)}B")
        print(check_line(result))
        return 0 if result["ok"] and not result["degraded"] else 1

    print(summarize(probe(args.repo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
