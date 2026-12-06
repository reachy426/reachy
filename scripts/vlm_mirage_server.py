"""scripts/vlm_mirage_server.py — 把 Cactus-Mirage 包成 OpenAI 兼容 VLM 端点。

Mirage 不做自由对话：它输出结构化 JSON（scene / objects / text / relations），
所以这里把 JSON 合成一句短描述，再按 /v1/chat/completions 的格式返回，让
brain/vision_tool.py 的 see_camera 零改动就能用。

必须用装有 cactus-compute 的解释器运行（例如 ~/cactus-venv/bin/python）：

    ~/cactus-venv/bin/python scripts/vlm_mirage_server.py --port 8082

仅标准库 + cactus；权重首次运行自动下载（mirage.cact 约 21 MB）。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MODEL_ID = os.getenv("MIRAGE_MODEL_ID", "Cactus-Compute/mirage")
SECTIONS = ["scene", "objects", "text"]
MIN_SCORE = 0.45
MAX_ITEMS = 5

WORDS = {
    "black": "黑色", "white": "白色", "red": "红色", "blue": "蓝色", "green": "绿色",
    "yellow": "黄色", "orange": "橙色", "purple": "紫色", "pink": "粉色",
    "brown": "棕色", "gray": "灰色", "grey": "灰色", "silver": "银色", "gold": "金色",
    "rectangle": "矩形", "rectangular": "矩形", "square": "方形", "circle": "圆形",
    "round": "圆形", "oval": "椭圆", "triangle": "三角形", "cylinder": "圆柱",
    "cup": "杯子", "mug": "杯子", "bottle": "瓶子", "glass": "玻璃杯", "can": "罐子",
    "phone": "手机", "laptop": "笔记本电脑", "keyboard": "键盘", "mouse": "鼠标",
    "book": "书", "notebook": "笔记本", "paper": "纸", "person": "人", "hand": "手",
    "chair": "椅子", "table": "桌子", "desk": "桌子", "screen": "屏幕",
    "monitor": "显示器", "box": "盒子", "bag": "包", "text": "文字",
    "line": "线条", "plant": "植物", "lamp": "台灯", "window": "窗户", "wall": "墙",
}
POSITIONS = {
    "top left": "左上", "top right": "右上", "bottom left": "左下",
    "bottom right": "右下", "center": "中间", "top": "上方", "bottom": "下方",
    "left": "左侧", "right": "右侧",
}

_lock = threading.Lock()
_model: Any = None


def _guess() -> Any:
    """懒加载：首次调用会下载/装载引擎与权重（约 3 s，进程内只做一次）。"""
    global _model
    if _model is None:
        import cactus  # ty: ignore[import-not-found] — 仅 cactus 的解释器有

        _model = cactus.Mirage()
    return _model


def _cn(name: str) -> str:
    text = str(name or "").strip().lower()
    parts = [WORDS.get(word, word) for word in text.split()]
    return "".join(parts) if parts else "物体"


def describe_to_text(payload: dict) -> str:
    """把 Mirage 的结构化结果压成 ≤2 句中文；没有可靠内容就说看不清。"""
    items: list[str] = []
    for obj in (payload.get("objects") or [])[:MAX_ITEMS]:
        if float(obj.get("score") or 0.0) < MIN_SCORE:
            continue
        label = _cn(obj.get("name"))
        where = POSITIONS.get(str(obj.get("position") or "").strip().lower(), "")
        items.append(f"{where}{label}" if where else label)
    texts = [str(row.get("string") or "").strip()
             for row in payload.get("text") or [] if str(row.get("string") or "").strip()]
    if not items and not texts:
        return "看不清"
    out = "画面里可见：" + "、".join(items) + "。" if items else ""
    if texts:
        out += "画面文字：" + "、".join(texts[:3]) + "。"
    return out.strip() or "看不清"


def _image_bytes(message: dict) -> bytes | None:
    parts = message.get("content")
    if isinstance(parts, str):
        return None
    for part in parts or []:
        url = str((part.get("image_url") or {}).get("url") or "")
        if url.startswith("data:") and "," in url:
            try:
                return base64.b64decode(url.split(",", 1)[1])
            except (ValueError, TypeError):
                return None
    return None


def _question(messages: list) -> str:
    for message in reversed(messages or []):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        for part in content or []:
            if part.get("type") == "text" and str(part.get("text") or "").strip():
                return str(part["text"]).strip()
    return ""


def _reply(text: str, model: str) -> dict:
    return {"id": f"chatcmpl-mirage-{int(time.time() * 1000)}", "object": "chat.completion",
            "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


class Handler(BaseHTTPRequestHandler):
    server_version = "MirageVLM/1.0"

    def log_message(self, format: str, *args) -> None:  # 保持基类签名，静默
        return

    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [
                {"id": MODEL_ID, "object": "model", "owned_by": "cactus", "loaded": True}]})
        elif self.path.rstrip("/") in ("/health", ""):
            self._send(200, {"status": "ok", "model": MODEL_ID})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": "not found"}})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            messages = body.get("messages") or []
            image = None
            for message in reversed(messages):
                image = _image_bytes(message)
                if image:
                    break
            if not image:
                self._send(400, {"error": {"message": "缺少 image_url（data: URL）"}})
                return
            with _lock:  # Cactus 引擎内部已是串行的，这里再包一层避免并发换载
                payload = _guess().describe(image, sections=SECTIONS)
            self._send(200, _reply(describe_to_text(payload), str(body.get("model") or MODEL_ID)))
        except Exception as exc:  # noqa: BLE001 — 任何失败都回 500，由调用方降级
            self._send(500, {"error": {"message": f"{type(exc).__name__}: {exc}"}})


def main() -> None:
    parser = argparse.ArgumentParser(description="Mirage → OpenAI 兼容 VLM 端点")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8082)
    parser.add_argument("--warm", action="store_true", help="启动时先装载模型")
    args = parser.parse_args()
    if args.warm:
        started = time.perf_counter()
        _guess()
        print(f"[MIRAGE] 模型已装载 {time.perf_counter() - started:.1f}s", flush=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[MIRAGE] listening http://{args.host}:{args.port}/v1 (model={MODEL_ID})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
