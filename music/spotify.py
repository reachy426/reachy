"""music/spotify.py — 纯 stdlib Spotify Web API：PKCE OAuth + token 0600 原子写。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_PATH = Path(os.path.expanduser(os.getenv("SPOTIFY_TOKEN_PATH", "~/.reachy-mini/spotify.json")))
REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = ("user-read-playback-state user-read-currently-playing "
          "user-modify-playback-state")
TIMEOUT = 3.0
AUTH = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"


class SpotifyError(RuntimeError):
    pass


class RetryAfter(SpotifyError):
    def __init__(self, seconds: float) -> None:
        super().__init__(f"retry after {seconds:.0f}s")
        self.seconds = seconds


def _pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


def authorize_url(client_id: str, challenge: str, state: str) -> str:
    query = urllib.parse.urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT,
        "scope": SCOPES, "code_challenge_method": "S256",
        "code_challenge": challenge, "state": state,
    })
    return f"{AUTH}/authorize?{query}"


def _post_form(url: str, form: dict) -> dict:
    body = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode() or "{}")


def exchange(client_id: str, code: str, verifier: str) -> dict:
    return _post_form(f"{AUTH}/api/token", {
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
        "client_id": client_id, "code_verifier": verifier,
    })


def refresh(client_id: str, token: str) -> dict:
    return _post_form(f"{AUTH}/api/token", {
        "grant_type": "refresh_token", "refresh_token": token, "client_id": client_id,
    })


def save_token(payload: dict) -> None:
    payload = dict(payload, obtained=time.time())
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = TOKEN_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(payload))
    os.chmod(temp, 0o600)
    temp.replace(TOKEN_PATH)


def load_token() -> dict:
    try:
        return json.loads(TOKEN_PATH.read_text())
    except (OSError, ValueError):
        return {}


class SpotifyWebApi:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self._token = load_token()
        self.genres_403: set[str] = set()
        self._genre_cache: dict[str, tuple[float, list[str]]] = {}

    def _expired(self) -> bool:
        obtained = float(self._token.get("obtained") or 0.0)
        return time.time() > obtained + float(self._token.get("expires_in") or 0) - 60

    def _ensure_token(self) -> str:
        if self._token.get("access_token") and not self._expired():
            return str(self._token["access_token"])
        refresh_token = self._token.get("refresh_token")
        if not refresh_token:
            raise SpotifyError("缺少 refresh_token，请先 --spotify-login")
        saved = refresh(self.client_id, str(refresh_token))
        saved.setdefault("refresh_token", refresh_token)
        save_token(saved)
        self._token = load_token()
        return str(self._token.get("access_token") or "")

    def _call(self, method: str, path: str, *, params: dict | None = None,
              body: dict | None = None, allow_401: bool = True,
              allow_404: bool = False) -> tuple[int, dict]:
        url = f"{API}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self._ensure_token()}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                raw = response.read().decode()
                return response.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and allow_401:
                self._token = {}
                return self._call(method, path, params=params, body=body,
                                  allow_401=False, allow_404=allow_404)
            if exc.code == 404 and allow_404:
                return 404, {}
            if exc.code == 429:
                raise RetryAfter(float(exc.headers.get("Retry-After") or 5)) from exc
            if exc.code == 403:
                raise PermissionError(path) from exc
            raise SpotifyError(f"HTTP {exc.code}") from exc

    def _get(self, path: str, params: dict | None = None, *, allow_401: bool = True) -> dict:
        return self._call("GET", path, params=params, allow_401=allow_401)[1]

    def currently_playing(self) -> dict | None:
        payload = self._get("/me/player")
        item = payload.get("item") or {}
        if not item:
            return None
        artists = item.get("artists") or [{}]
        kind = str(item.get("type") or "track").lower()
        if kind not in ("track", "episode"):
            kind = "track"
        # Spotify 的广告在 /me/player 里通常 item 为空、is_playing 仍为 True
        device = payload.get("device") or {}
        return {"is_playing": bool(payload.get("is_playing")),
                "track_id": item.get("id") or "",
                "name": item.get("name") or item.get("show", {}).get("name", "") or "",
                "artist": artists[0].get("name") or item.get("show", {}).get("publisher", "") or "",
                "album": (item.get("album") or {}).get("name") or (item.get("show") or {}).get("name", "") or "",
                "artist_id": artists[0].get("id") or "",
                "kind": "ad" if payload.get("currently_playing_type") == "ad" else kind,
                "volume": payload.get("device", {}).get("volume_percent"),
                "progress_ms": int(payload.get("progress_ms") or 0),
                "duration_ms": int(item.get("duration_ms") or 0),
                "device_type": device.get("type") or ""}

    def artist_genres(self, artist_id: str) -> list[str]:
        if not artist_id or artist_id in self.genres_403:
            return []
        cached = self._genre_cache.get(artist_id)
        if cached and time.time() - cached[0] < 3600:
            return list(cached[1])
        try:
            payload = self._get(f"/artists/{artist_id}")
        except PermissionError:
            self.genres_403.add(artist_id)  # 403 永久跳过，改走 DSP 兜底
            return []
        genres = [str(g) for g in payload.get("genres") or []]
        self._genre_cache[artist_id] = (time.time(), genres)
        return list(genres)


if __name__ == "__main__":
    from music.spotify_login import login

    raise SystemExit(login())
