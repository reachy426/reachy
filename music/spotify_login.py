"""music/spotify_login.py — PKCE 一次性登录 CLI（python -m music.spotify）。"""

from __future__ import annotations

import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

from music.spotify import _pair, authorize_url, exchange, save_token


def login() -> int:
    client_id = input("SPOTIFY_CLIENT_ID: ").strip()
    verifier, challenge = _pair()
    state = "reachy"
    print("在浏览器打开：\n" + authorize_url(client_id, challenge, state))
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get("state", [""])[0] != state or "code" not in query:
                self.send_response(400)
                self.end_headers()
                return
            result.update(exchange(client_id, query["code"][0], verifier))
            save_token(result)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok, back to terminal")

        def log_message(self, format: str, *args) -> None:
            return

    server = HTTPServer(("127.0.0.1", 8888), Handler)
    server.handle_request()
    print("token 已写入 0600 文件：" + json.dumps({"ok": bool(result)}))
    return 0 if result else 1
