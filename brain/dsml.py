"""Discard tool markup DeepSeek occasionally emits as ordinary content."""

import re

_START = re.compile(r"</?\|\|DSML\|\|")
_END = re.compile(r"</\|\|DSML\|\|\s{0,16}(?:function_calls|tool_calls|calls)\s{0,16}>")
_PREFIXES = ("<||DSML||", "</||DSML||")
_END_TAIL = 64  # Longer than the longest closing tag accepted by _END.


class DSMLFilter:
    def __init__(self) -> None:
        self._inside = False
        self._pending = ""

    def feed(self, chunk: str) -> str:
        text, self._pending = self._pending + chunk, ""
        clean: list[str] = []
        while text:
            normalized = text.replace("｜", "|")  # Match both forms without changing visible text.
            if self._inside:
                end = _END.search(normalized)
                if end is None:
                    self._pending = text[-_END_TAIL:]
                    break
                text, self._inside = text[end.end():], False
            elif start := _START.search(normalized):
                clean.append(text[:start.start()])
                text, self._inside = text[start.start():], True
            else:
                for n in range(min(len(text), len(_PREFIXES[1]) - 1), 0, -1):
                    if any(marker.startswith(normalized[-n:]) for marker in _PREFIXES):
                        self._pending, text = text[-n:], text[:-n]
                        break
                clean.append(text)
                break
        return "".join(clean)

    def finish(self) -> str:
        # A lone angle bracket is normal text; a truncated DSML block is not.
        return self._pending if not self._inside and self._pending in ("<", "</") else ""
