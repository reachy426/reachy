"""Incremental Chinese/English segmentation shared by both chat paths."""
from __future__ import annotations

import re
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing

from brain import tags
from brain.hallucination import strip_hallucinations

_NORM = re.compile(r"[\s。！？!?，,、.；;：:\"'“”]+")
_ABBREVIATION = re.compile(r"\b(?:dr|mr|mrs|ms|prof|st|sr|jr|vs|etc|[a-z])$", re.IGNORECASE)
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_WORD = re.compile(r"[a-z]+(?:['’-][a-z]+)*", re.IGNORECASE)
plain_text = tags.strip


async def observe_text(chunks: AsyncGenerator[str, None],
                       on_visible: Callable[[], None] | None) -> AsyncGenerator[str, None]:
    prefix = ""
    async with aclosing(chunks):
        async for delta in chunks:
            if on_visible is not None:
                prefix += delta
                if plain_text(prefix):
                    on_visible()
                    on_visible = None
            yield delta


def norm(text: str) -> str:
    return _NORM.sub("", text).casefold()


def is_echo(text: str, prior_norm: str) -> bool:
    cur = norm(plain_text(text))
    return len(cur) >= 4 and cur in prior_norm


def dup_user(text: str, messages: list[dict]) -> bool:
    if not messages or messages[-1]["role"] != "user":
        return False
    cur, last = norm(text), norm(messages[-1]["content"])
    return bool(cur) and (cur == last or (len(cur) >= 2 and (cur in last or last in cur)))


def _boundary(text: str, early: bool) -> int:
    depth = 0
    for i, ch in enumerate(text):
        if ch == "[":
            depth += 1
        elif ch == "]" and depth:
            depth -= 1
        if depth or ch not in "。！？!?\n.,，:：—–-":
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
            if len(_HAN.findall(before)) >= 12 or len(_WORD.findall(before)) >= 6:
                return i + (2 if ascii_dash else 1)
    return 0


class SentenceBuffer:
    def __init__(self, prior: str = "", *, actions: bool = False) -> None:
        self._actions = actions
        self._buf = self._short = ""
        self._prior = prior
        self._first = True

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        result = []
        while (idx := _boundary(self._buf, self._first)):
            self._short += self._buf[:idx]
            self._buf = self._buf[idx:]
            seg = self._clean(self._short)
            if sum(ch.isalnum() for ch in plain_text(seg)) >= 6:
                result.append(seg)
                self._short = ""
                self._first = False
        return result

    def finish(self) -> str:
        return self._clean(self._short + self._buf)

    def _clean(self, text: str) -> str:
        plain, action = tags.split(text)
        seg = strip_hallucinations(plain)
        if any(ch.isalnum() for ch in seg):
            if is_echo(seg, self._prior):
                return ""
        else:
            seg = ""
        return f"[{action}]{seg}" if self._actions and action else seg


async def render(chunks: AsyncGenerator[str, None], prior: str, sentences: bool,
                 on_visible: Callable[[], None] | None, actions: bool) -> AsyncGenerator[str, None]:
    cutter = SentenceBuffer(prior, actions=actions)
    async with aclosing(observe_text(chunks, on_visible)) as observed:
        async for delta in observed:
            if sentences:
                for segment in cutter.feed(delta):
                    yield segment
            elif delta:
                yield delta
    if sentences and (tail := cutter.finish()):
        yield tail
