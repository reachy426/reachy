"""scripts/check_file_size.py — 守住单文件 200 行约定（只看新增的两个包）。

    python scripts/check_file_size.py [--limit 200] [--paths app app-macos/Sources]
"""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATHS = ("app", "app-macos/Sources", "app-macos/Tests")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_PATHS))
    args = parser.parse_args()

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
