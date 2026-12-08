"""Whisper 在静音/噪声上背出的字幕署名。不能当作用户说的话，也不能念出来。"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# 整句命中即丢。这些是训练集里的片尾字幕，不是日常对话。
_MARKERS = (
    "索兰娅",
    "amara.org",
    "字幕由",
    "字幕by",
    "字幕制作",
    "字幕这么棒",
    "字幕這麼棒",
    "这个主意真棒",
    "這個主意真棒",
    "感谢观看",
    "谢谢观看",
    "感謝觀看",
    "謝謝觀看",
    "请不吝",
    "請不吝",
    "优优独播剧场",
    "明镜与点点",
    "明鏡與點點",
    "点点栏目",
    "點點欄目",
    "yoyo television",
    "thanks for watching",
    "thank you for watching",
    "ready to chat",
    "i'm ready to",
    "i am ready to",
    "how can i help",
    "how can i assist",
    "feel free to",
    "let me know if",
)
_CLAUSE = re.compile(r"[^。！？!?，,；;]+[。！？!?，,；;]?")
_ALNUM = re.compile(r"[\W_]+", re.UNICODE)
_LEAD_DASH = re.compile(r"^(?:\s*-\s+)+")
_CONTENT = re.compile(r"[0-9A-Za-z\u4e00-\u9fff]")

_ISOLATED = frozenset({"thankyouverymuch", "謝謝大家", "谢谢大家", "ofanythingcomprehensive"})


def _fold(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def norm_text(text: str) -> str:
    """去空白/标点并折叠大小写，用于回声比对。"""
    return _ALNUM.sub("", text).casefold()


def is_echo(text: str, spoken_norm: str, *, approximate: bool = False) -> bool:
    """只在播报保护期容许 STT 漏字/错字，不把零散相同词判为回声。"""
    cur = norm_text(text)
    if len(cur) < 4 or not spoken_norm:
        return False
    if cur in spoken_norm or spoken_norm in cur:
        return True
    if not approximate or len(cur) < 6:
        return False
    matches = SequenceMatcher(None, spoken_norm, cur, autojunk=False).get_matching_blocks()[:-1]
    if not matches:
        return False
    span = matches[-1].a + matches[-1].size - matches[0].a
    return sum(match.size for match in matches) >= 0.82 * max(len(cur), span)


_FOLDED = tuple(_fold(m) for m in _MARKERS)


def is_hallucination(text: str) -> bool:
    folded = _fold(text)
    return any(marker in folded for marker in _FOLDED)


def strip_hallucinations(text: str) -> str:
    """删掉含署名的分句；句首字幕横杠和纯标点整段丢弃。"""
    text = _LEAD_DASH.sub("", text).strip()
    if not _CONTENT.search(text) or norm_text(text) in _ISOLATED:
        return ""
    parts = [p.strip() for p in _CLAUSE.findall(text) if p.strip()]
    if not parts or not any(is_hallucination(p) for p in parts):
        return text.strip()
    return "".join(p for p in parts if not is_hallucination(p)).strip()
