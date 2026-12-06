"""scripts/drum_midi.py — 纯标准库解析 SMF（.mid）并映射成鼓件真值。

只处理格式 0/1 的 MTrk：变长 delta、running status、meta 0x51 速度、GM 鼓映射。
输出 {(鼓件, 秒): velocity} 与 velocity 0–1，和 --stems 的 .txt 口径一致。
"""
from __future__ import annotations

import struct
from pathlib import Path

# GM 打击乐映射（spec §2）
GM_MAP: dict[int, str] = {}
GM_MAP.update({35: "kick", 36: "kick"})
GM_MAP.update({37: "snare", 38: "snare", 39: "snare", 40: "snare"})
GM_MAP.update({41: "tom", 43: "tom", 45: "tom", 47: "tom", 48: "tom", 50: "tom"})
GM_MAP.update({42: "hat", 44: "hat", 46: "hat"})
DEFAULT_TEMPO = 500000  # 微秒/四分音符 = 120 BPM


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    while True:
        byte = data[pos]
        pos += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, pos


def parse(path: str | Path) -> list[tuple[float, str, int]]:
    """返回 [(秒, 鼓件, midi velocity)]，按时间排序。"""
    data = Path(path).read_bytes()
    if data[:4] != b"MThd":
        raise ValueError("不是 SMF 文件")
    _fmt, tracks, _division = struct.unpack(">HHH", data[8:14])
    pos = 14
    events: list[tuple[float, str, int]] = []
    for _ in range(tracks):
        if data[pos:pos + 4] != b"MTrk":
            break
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        chunk, pos = data[pos + 8:pos + 8 + size], pos + 8 + size
        events += _track(chunk)
    return sorted(events)


def _track(chunk: bytes) -> list[tuple[float, str, int]]:
    pos, tick, tempo = 0, 0, DEFAULT_TEMPO
    running = 0
    out: list[tuple[float, str, int]] = []

    def seconds(ticks: int) -> float:
        # division 高位置 1 表示 SMPTE，这里只支持 PPQ
        return ticks * (tempo / 1_000_000.0) / max(1, division_ppq)

    division_ppq = 480
    while pos < len(chunk):
        delta, pos = _varint(chunk, pos)
        tick += delta
        status = chunk[pos]
        if status < 0x80:                      # running status
            status = running
        else:
            pos += 1
            if status < 0xF0:
                running = status
        if status == 0xFF:                     # meta
            kind = chunk[pos]
            length, pos = _varint(chunk, pos + 1)
            body = chunk[pos:pos + length]
            pos += length
            if kind == 0x51 and length == 3:
                tempo = int.from_bytes(body, "big")
            continue
        if status in (0xF0, 0xF7):             # sysex
            length, pos = _varint(chunk, pos)
            pos += length
            continue
        kind = status & 0xF0
        if kind in (0xC0, 0xD0):               # 单字节数据
            pos += 1
            continue
        note, velocity = chunk[pos], chunk[pos + 1]
        pos += 2
        if kind == 0x90 and velocity > 0 and note in GM_MAP:
            out.append((seconds(tick), GM_MAP[note], velocity))
    return out


def to_truth(events: list[tuple[float, str, int]]) -> dict[tuple[str, float], float]:
    """→ {(鼓件, 秒): velocity 0–1}，同帧同鼓件取最强一次。"""
    truth: dict[tuple[str, float], float] = {}
    for moment, drum, velocity in events:
        key = (drum, round(moment, 3))
        truth[key] = max(truth.get(key, 0.0), min(1.0, velocity / 127.0))
    return truth
