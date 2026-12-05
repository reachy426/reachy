"""Incremental Chinese/English segmentation shared by both chat paths."""
from __future__ import annotations

import re

from brain.hallucination import strip_hallucinations

_NORM = re.compile(r"[\s。！？!?，,、.；;：:\"'“”]+")
_ABBREVIATION = re.compile(r"\b(?:dr|mr|mrs|ms|prof|st|sr|jr|vs|etc|[a-z])$", re.IGNORECASE)
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_WORD = re.compile(r"[a-z]+(?:['’-][a-z]+)*", re.IGNORECASE)
_BRACKETS = re.compile(r"\[[^\]]*(?:\]|$)")


def norm(text: str) -> str:
    return _NORM.sub("", text).casefold()


def plain_text(text: str) -> str:
    return _BRACKETS.sub("", text).strip()


def is_echo(text: str, prior_norm: str) -> bool:
    cur = norm(plain_text(text))
    return len(cur) >= 4 and cur in prior_norm


def dup_user(text: str, messages: list[dict]) -> bool:
    if not messages or messages[-1]["role"] != "user":
        return False
    cur, last = norm(text), norm(messages[-1]["content"])
    return bool(cur) and (cur == last or (len(cur) >= 2 and (cur in last or last in cur)))


def _boundary(text: str, early: bool) -> int:
    in_brackets = False
    for i, ch in enumerate(text):
        if ch == "[":
            in_brackets = True
        elif ch == "]":
            in_brackets = False
        if in_brackets or ch not in "。！？!?\n.,，:：—–-":
            continue
        before, after = text[:i], text[i + 1:]
        if ch in "。！？!?\n":
            return i + 1
        if ch == ".":
            # Hold a trailing dot until the next delta resolves decimals/domains/abbreviations.
            if not after or _ABBREVIATION.search(before):
                continue
            if after[0].isascii() and (after[0].isalnum() or after[0] in "._-"):
                continue
            return i + 1
        ascii_dash = ch == "-" and after.startswith("-")
        if early and (ch in ",，:：—–" or ascii_dash):
            if ch == ":" and before.lower().endswith(("http", "https")):
                continue
            if ch == "," and before[-1:].isdigit() and (not after or after[0].isdigit()):
                continue
            before = plain_text(before)
            if len(_HAN.findall(before)) >= 8 or len(_WORD.findall(before)) >= 4:
                return i + (2 if ascii_dash else 1)
    return 0


class SentenceBuffer:
    def __init__(self, prior: str = "") -> None:
        self._buf = ""
        self._prior = prior
        self._first = True

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        result = []
        while (idx := _boundary(self._buf, self._first)):
            seg = self._clean(self._buf[:idx])
            self._buf = self._buf[idx:]
            if seg:
                result.append(seg)
                self._first = False
        return result

    def finish(self) -> str:
        return self._clean(self._buf)

    def _clean(self, text: str) -> str:
        seg = strip_hallucinations(plain_text(text))
        return seg if any(ch.isalnum() for ch in seg) and not is_echo(seg, self._prior) else ""
