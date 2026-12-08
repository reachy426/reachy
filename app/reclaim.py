"""app/reclaim.py — 清理上次异常退出遗留的 Reachy 进程，并汇报内存状态。

macOS 没有“立刻归还 swap”的接口：swap 文件只会随内存压力在后台慢慢缩，
真正归零要重启。所以这里做的是**别让残留进程继续占着**——孤儿 bridge 单个
footprint 可达 15–29 GB，清掉之后系统才有机会回收压缩内存与 swap。

只认 `ppid == 1`（父进程已死、被 launchd 收养）且命令里带本仓库特征的进程，
不会碰正在运行的 Console 或手起的服务。
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 只清这些“跟着某个前台进程走”的短命角色；mlx 服务端由用户自己决定去留
PATTERNS = ("app.bridge", "Reachy/main.py", "brain/tts_worker.py",
            ".reachy-mini/bin/audio_tap")


def parse_ps(text: str) -> list[tuple[int, int, str]]:
    """解析 `ps -Ao pid=,ppid=,command=` → [(pid, ppid, command)]。"""
    rows: list[tuple[int, int, str]] = []
    for line in text.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        rows.append((int(parts[0]), int(parts[1]), parts[2]))
    return rows


def find_orphans(rows: list[tuple[int, int, str]], patterns=PATTERNS,
                 keep: int | None = None) -> list[tuple[int, str]]:
    """父进程已死的本仓库进程；keep 为当前进程，永远不动。"""
    found: list[tuple[int, str]] = []
    for pid, ppid, command in rows:
        if ppid != 1 or pid == keep:
            continue
        if any(pattern in command for pattern in patterns):
            found.append((pid, command))
    return found


def ps_rows() -> list[tuple[int, int, str]]:
    try:
        out = subprocess.run(["ps", "-Ao", "pid=,ppid=,command="], check=False,
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_ps(out)


def kill_orphans(rows=None) -> list[tuple[int, str]]:
    """TERM 优先，1 s 后仍在的补 KILL；返回处理过的列表。"""
    targets = find_orphans(ps_rows() if rows is None else rows, keep=os.getpid())
    for pid, _command in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            continue
    survivors = []
    for pid, command in targets:
        try:
            os.kill(pid, 0)
            survivors.append((pid, command))
        except OSError:
            pass
    for pid, _command in survivors:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return targets


def swap_used_mb() -> float | None:
    """`sysctl vm.swapusage` → 已用 MB；解析失败返回 None。"""
    try:
        out = subprocess.run(["sysctl", "-n", "vm.swapusage"], check=False,
                             capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    try:                                  # total = 51200.00M  used = 10471.38M  free = ...
        token = out.split("used", 1)[1].split("free", 1)[0].replace("=", " ").split()[0]
        return float(token.rstrip("M"))
    except (IndexError, ValueError):
        return None


def sweep(log=print) -> list[tuple[int, str]]:
    """bridge 启动时调用：清掉上一次留下的孤儿，并打印 swap 前后对比。"""
    before = swap_used_mb()
    killed = kill_orphans()
    after = swap_used_mb()
    if killed:
        log(f"[RECLAIM] 清理残留进程 {len(killed)} 个："
            + "、".join(f"{pid}" for pid, _ in killed))
    if before is not None and after is not None and before != after:
        log(f"[RECLAIM] swap used {before:.0f}MB → {after:.0f}MB")
    return killed
