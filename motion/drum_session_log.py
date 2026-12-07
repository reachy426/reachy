"""motion/drum_session_log.py — 按曲目切分的判定 CSV（自动检出 + 人工标记同表）。

每首歌一个文件：事件按「发布时的曲目 key」归档，因此切歌后迟到的上一首事件仍写进
上一首的文件；新曲目首次判定时新建文件。行随事件实时追加，进程被杀也不丢已完成部分。
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from motion import drum_debug_bus as debug

HEADER = ("track", "artist", "preset", "position_ms", "clock", "kind", "source",
          "velocity", "raw_score", "threshold", "note",
          "reason",            # reject 行的拒绝原因；auto/FN/FP 留空
          "d_kick", "d_wire",  # 门控前的原始激活：判断是带外还是被门控吃掉
          "r_low", "g_kick", "g_click", "body_share", "flat_hi", "level_gate",
          "g_snare")
UNKNOWN = "unknown"


def _slug(text: str, limit: int = 40) -> str:
    clean = re.sub(r"[^\w\u4e00-\u9fff+-]+", "-", text).strip("-")
    return (clean or UNKNOWN)[:limit]


class DecisionLog:
    """一首歌一份 CSV；`ingest` 用时间游标保证每条判定只落一次盘。"""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or (Path(__file__).resolve().parents[1]
                                 / "logs" / "drum-decisions")
        self.path: Path | None = None
        self.rows = 0
        self.cursor = 0.0                     # 已落盘事件的最后时间戳
        self._files: dict[str, Path] = {}
        self._count: dict[str, int] = {}
        self._title: dict[str, tuple[str, str]] = {}
        self._buffered: dict[str, list[tuple]] = {}   # 缓冲后按 position_ms 重写

    # --- 文件管理 -------------------------------------------------------
    def _ensure(self, key: str, name: str, artist: str) -> Path:
        known = self._files.get(key)
        if known is not None:
            return known
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{stamp}-{_slug(f'{name}-{artist}')}.csv"
        path.write_text(",".join(HEADER) + "\n", encoding="utf-8")
        path.chmod(0o600)
        self._files[key] = path
        self._count[key] = 0
        self._title[key] = (name, artist)
        return path

    def roll(self, meta) -> None:
        """跟随当前曲目切换导出目标（不主动建空文件）。"""
        self.path = self._files.get(meta.key)
        self.rows = self._count.get(meta.key, 0)

    @staticmethod
    def _cell(value) -> str:
        text = str(value if value is not None else "")
        return f'"{text.replace(chr(34), chr(34) * 2)}"' if any(
            c in text for c in ',"\n') else text

    def _write(self, key: str, row: tuple) -> None:
        """缓冲一行；真正落盘在 flush() 里按 position_ms 排序重写，
        保证「人工标记先写、检测行后到」也不会出现时间轴倒挂。"""
        self._ensure(key, self._title.get(key, ("", ""))[0],
                     self._title.get(key, ("", ""))[1])
        self._buffered.setdefault(key, []).append(row)

    def flush(self, key: str) -> None:
        rows = self._buffered.get(key)
        if not rows:
            return
        path = self._files[key]
        rows.sort(key=lambda r: float(r[3] or 0.0))       # position_ms
        body = "".join(",".join(self._cell(v) for v in row) + "\n" for row in rows)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(",".join(HEADER) + "\n" + body, encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)
        self._count[key] = len(rows)
        self.roll(debug.bus.meta)

    # --- 写入 -----------------------------------------------------------
    def ingest(self, events: list[dict], meta=None) -> int:
        """消费总线事件（自动检出），按事件自带曲目 key 归档，返回新写入行数。"""
        meta = meta or debug.bus.meta
        written = 0
        for event in events:
            stamp = float(event.get("t", 0.0))
            if stamp <= self.cursor:
                continue
            self.cursor = max(self.cursor, stamp)
            key = event.get("key") or meta.key
            name = event.get("track") or meta.name
            artist = event.get("artist") or meta.artist
            self._title[key] = (name, artist)
            position = event.get("pos")
            if position is None:                      # 旧引擎事件没有位置，按时间戳推
                position = debug.bus.position_ms(stamp)
            clock = event.get("clock") or debug.bus.clock(stamp)
            source = event.get("source") or "auto"
            velocity = event.get("velocity", 0.0) if source == "auto" else ""
            diag = list(event.get("diag") or ())
            self._write(key, (name, artist, meta.preset or meta.mother, position,
                              clock, event.get("drum", ""), source, velocity,
                              event.get("raw", ""), event.get("thr", ""), "",
                              event.get("reason", ""), *diag[:8]))
            written += 1
        if written:
            self.flush(key)
        return written

    def annotate(self, record: dict) -> None:
        """人工 FN/FP 标记也写进同一张表，便于和自动判定对照。"""
        meta = record.get("meta", {})
        key = record.get("key") or f"{meta.get('name', '')}|{meta.get('artist', '')}"
        name, artist = meta.get("name", ""), meta.get("artist", "")
        self._title[key] = (name, artist)
        self._write(key, (name, artist, meta.get("mother") or meta.get("preset", ""),
                          record.get("position_ms", 0), record.get("clock", ""),
                          record.get("drum", ""), record.get("kind", ""), "", "", "",
                          record.get("note", "")))
        self.flush(key)

    def summary(self) -> dict:
        title = self._title.get(debug.bus.meta.key, ("", ""))
        return {"path": str(self.path) if self.path else "",
                "name": self.path.name if self.path else "",
                "rows": self.rows, "track": title[0], "artist": title[1],
                "songs": len(self._files)}

    def csv(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path else ",".join(HEADER) + "\n"
