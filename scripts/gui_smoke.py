"""scripts/gui_smoke.py — 无硬件端到端冒烟：拉起 bridge，走完整命令链。

    python scripts/gui_smoke.py [--python <解释器>]

用 `--fake-mini` 替身，不碰真机与音频设备；校验阶段序列、命令返回与事件流。
退出码 0 表示全部通过，结果 JSON 打到 stdout 末尾。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def wait_stage(client: httpx.Client, want: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = client.get("/api/state").json()
        if last.get("stage") == want:
            return last
        time.sleep(0.2)
    raise AssertionError(f"等待阶段 {want} 超时，当前 {last.get('stage')}：{last.get('error')}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--timeout", type=float, default=40.0)
    args = parser.parse_args()

    handshake = Path(tempfile.mkdtemp(prefix="reachy-bridge-")) / "handshake.json"
    proc = subprocess.Popen(
        [args.python, "-u", "-m", "app.bridge", "--handshake", str(handshake), "--fake-mini"],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    checks: list[str] = []
    try:
        deadline = time.monotonic() + args.timeout
        while not handshake.exists() and time.monotonic() < deadline:
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise AssertionError(f"bridge 退出码 {proc.returncode}\n{out[-2000:]}")
            time.sleep(0.2)
        info = json.loads(handshake.read_text(encoding="utf-8"))
        base = f"http://127.0.0.1:{info['port']}"
        client = httpx.Client(base_url=base, timeout=20.0,
                              headers={"Authorization": f"Bearer {info['token']}"})
        ready_by = time.monotonic() + 15.0
        while True:
            try:
                client.get("/api/health")
                break
            except httpx.HTTPError:
                if time.monotonic() > ready_by:
                    out = proc.stdout.read() if proc.stdout else ""
                    raise AssertionError(f"bridge 未监听 {base}\n{out[-2000:]}") from None
                time.sleep(0.2)

        assert client.get("/api/health").json()["version"], "health 缺版本"
        checks.append("health")
        assert httpx.get(base + "/api/health", timeout=5.0).status_code == 401, "缺少鉴权也应 401"
        checks.append("auth")

        state = wait_stage(client, "connected", args.timeout)
        assert state["session"] is not None, "connected 后没有 session"
        checks.append("connect")

        library = client.get("/api/catalog/library").json()
        assert library["emotions"] and library["dances"], "动作库为空"
        checks.append("library")

        catalog = client.get("/api/catalog/settings").json()
        assert catalog["items"] and "hot" in catalog["restarts"], "设置清单不完整"
        checks.append("settings")

        assert client.post("/api/session/start", json={"mode": "voice"}).json()["starting"]
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            snap = client.get("/api/state").json()["session"]
            if snap.get("ttsReady") or snap.get("error"):
                break
            time.sleep(0.2)
        assert client.get("/api/state").json()["session"]["active"], "会话未启动"
        checks.append("start")

        name = library["emotions"][0]["name"]
        assert client.post("/api/actions/play",
                           json={"kind": "emotion", "name": name}).json()["ok"], "表情未受理"
        checks.append("play")

        assert client.post("/api/actions/say", json={"text": "冒烟测试"}).json()["ok"], "试听失败"
        checks.append("say")

        assert client.post("/api/actions/fx", json={"preset": "tiny_spk"}).json()["ok"], "FX 切换失败"
        checks.append("fx")

        assert client.post("/api/actions/music", json={"enabled": True}).json()["enabled"], "音乐未开"
        client.post("/api/actions/music", json={"enabled": False})
        checks.append("music")

        assert client.post("/api/panic").json()["ok"], "急停失败"
        checks.append("panic")

        labs = client.get("/api/labs").json()["labs"]
        assert any(row["id"] == "vad" for row in labs), "实验清单缺失"
        checks.append("labs")

        offline = client.post("/api/offline", json={"enabled": True}).json()
        assert offline["offline"] is True, "离线开关无效"
        client.post("/api/offline", json={"enabled": False})
        checks.append("offline")

        events = client.get("/api/logs", params={"since": 0}).json()["events"]
        stages = [e["data"]["stage"] for e in events if e["type"] == "stage"]
        assert stages[:2] == ["daemon_probe", "daemon_ready"] or "connected" in stages, stages
        seqs = [e["seq"] for e in events]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs), "seq 非单调"
        checks.append("events")

        client.post("/api/shutdown")
        checks.append("shutdown")
        print(json.dumps({"ok": True, "checks": checks, "stages": stages}, ensure_ascii=False))
        return 0
    except AssertionError as exc:
        print(json.dumps({"ok": False, "checks": checks, "error": str(exc)}, ensure_ascii=False))
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
