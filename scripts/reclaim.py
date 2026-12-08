"""scripts/reclaim.py — 查看/清理 Reachy 残留进程，并报告 swap 占用。

    python scripts/reclaim.py            # 只报告：孤儿进程 + swap
    python scripts/reclaim.py --kill     # 清掉 ppid=1 的孤儿 bridge/tts/audio_tap
    python scripts/reclaim.py --purge    # 追加执行 sudo purge（清文件缓存，不归还 swap）

macOS 没有“手动归还 swap”的接口，swap 文件只在内存压力下降后由内核慢慢缩；
想彻底归零只能重启。本脚本的作用是不让残留进程继续把内存压进 swap。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reclaim import find_orphans, kill_orphans, ps_rows, swap_used_mb


def _footprint(pid: int) -> str:
    try:
        out = subprocess.run(["footprint", str(pid)], check=False,
                             capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return "?"
    for line in out.splitlines():
        if "phys_footprint:" in line:
            return " ".join(line.split()[1:3])
    return "?"


def report() -> int:
    rows = ps_rows()
    orphans = find_orphans(rows)
    print(f"swap used = {swap_used_mb() or 0:.0f} MB")
    if not orphans:
        print("没有 ppid=1 的孤儿进程")
        return 0
    print(f"孤儿进程 {len(orphans)} 个（父进程已退出，仍在占内存）：")
    for pid, command in orphans:
        print(f"  {pid:>7}  {_footprint(pid):>10}  {command[:80]}")
    return len(orphans)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reachy 残留进程与 swap 体检")
    parser.add_argument("--kill", action="store_true", help="清理 ppid=1 的孤儿进程")
    parser.add_argument("--purge", action="store_true", help="额外执行 sudo purge")
    args = parser.parse_args(argv)

    before = swap_used_mb() or 0.0
    if args.kill:
        killed = kill_orphans()
        print(f"已清理 {len(killed)} 个孤儿进程")
    report()
    if args.purge:
        print("提示：purge 只清 inactive 文件缓存，不会把 swap 归还；彻底归零需重启。")
        subprocess.run(["sudo", "purge"], check=False)
    after = swap_used_mb() or 0.0
    if args.kill and before and after:
        print(f"swap used {before:.0f}MB → {after:.0f}MB（内核会继续后台回收）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
