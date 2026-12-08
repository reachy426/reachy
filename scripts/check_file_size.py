"""scripts/check_file_size.py — 守住单文件 200 行 + 拒绝同步冲突副本。

    python scripts/check_file_size.py [--limit 200] [--paths app app-macos/Sources]

同步盘（iCloud/坚果云等）出错时会生成 `Foo 2.swift`、`Foo 3.swift` 这类副本。
它们和原件一起进 SwiftPM target 后，整个工程会因重复类型声明编译失败，
于是只能跑旧二进制——之前 Console 的渲染优化就是这么一直没生效的。
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

CONFLICT = re.compile(r" \d+\.[A-Za-z0-9]+$")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATHS = ("app", "app-macos/Sources", "app-macos/Tests")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_PATHS))
    args = parser.parse_args()

    conflicts: list[str] = []
    for entry in args.paths:
        base = ROOT / entry
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if path.is_file() and CONFLICT.search(path.name):
                conflicts.append(str(path.relative_to(ROOT)))
    if conflicts:
        for name in conflicts:
            print(f"{name}: 同步冲突副本，请删除（会和原件重名冲突）")
        return 1

    offenders: list[tuple[str, int]] = []
    for entry in args.paths:
        base = ROOT / entry
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if path.suffix not in (".py", ".swift") or not path.is_file():
                continue
            lines = len(path.read_text(encoding="utf-8").splitlines())
            if lines > args.limit:
                offenders.append((str(path.relative_to(ROOT)), lines))
    if offenders:
        for name, lines in offenders:
            print(f"{name}: {lines} 行（上限 {args.limit}）")
        return 1
    print(f"OK：{', '.join(args.paths)} 全部 ≤ {args.limit} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
