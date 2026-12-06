"""Separate approved gestures from model text. Unknown/incomplete brackets stay silent."""
ACTIONS = frozenset({"nod", "shake", "tilt", "perk", "laugh", "surprise", "think",
                     "shy", "agree", "curious", "doze"})


def split(text: str) -> tuple[str, str | None]:
    """Return clean text and the latest approved action in this segment."""
    start = depth = 0
    action = None
    plain = []
    for i, ch in enumerate(text):
        if ch == "[":
            if not depth:
                start = i + 1
            depth += 1
        elif ch == "]" and depth:
            depth -= 1
            if not depth and (name := text[start:i]) in ACTIONS:
                action = name
        elif not depth and ch != "]":
            plain.append(ch)
    return "".join(plain).strip(), action


def strip(text: str) -> str:
    return split(text)[0]
