"""Pick a single answer route before speech; classification never calls a model."""

import re

_REPAIR = re.compile(r"不是这个意思|不是這個意思|不对|不對|重答|重新回答|没回答|沒回答|我不满意|我不滿意|你理解错|你理解錯|\b(?:try again|wrong answer|that's not what I meant)\b", re.IGNORECASE)
_COMPLEX = re.compile(r"仔细想|仔細想|认真分析|認真分析|深入分析|比较.{0,20}(区别|差异|取舍)|比較|逐步|权衡|權衡|推理|核对|核對|\b(?:think carefully|trade.?offs?|compare|step by step)\b", re.IGNORECASE)
_SIMPLE = re.compile(r"^(你好|嗨|早上好|晚安|谢谢|謝謝|你好啊|hi|hello|thanks|good night)[.?!。？！\s]*$", re.IGNORECASE)


def repair(text: str) -> bool:
    return bool(_REPAIR.search(text))


def difficult(text: str) -> bool:
    return bool(_COMPLEX.search(text)) or (len(text) >= 90 and sum(text.count(c) for c in "、，,；;") >= 3)


def simple(text: str) -> bool:
    return bool(_SIMPLE.fullmatch(text.strip()))
