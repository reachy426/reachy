"""Compare auto-language STT on a JSONL corpus. See docs/ROADMAP.md."""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import unicodedata
import wave
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter

import numpy as np

from brain.hallucination import norm_text
from brain.stt import ENGINES, STT
from brain.stt_whisper import MIN_SAMPLES
from scripts.voice_replay import load_wav

_MIN_CASES = {"zh": 8, "en": 6, "mixed": 6}
_EN_WORD = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")


def load_corpus(manifest: Path) -> list[tuple[str, str, np.ndarray]]:
    corpus = []
    for number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
            lang, text = case["lang"], case["text"]
            if lang not in _MIN_CASES or not isinstance(text, str) or not norm_text(text):
                raise ValueError("expected zh/en/mixed and a nonempty reference")
            pcm = load_wav(manifest.parent / case["wav"])
            corpus.append((lang, text, np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768))
        except (KeyError, TypeError, ValueError, OSError, EOFError, wave.Error) as exc:
            raise ValueError(f"{manifest}:{number}: {exc}") from exc
    counts = Counter(lang for lang, _, _ in corpus)
    if any(counts[lang] < n for lang, n in _MIN_CASES.items()):
        raise ValueError(f"need at least {_MIN_CASES}; got {dict(counts)}")
    if not any(audio.size >= MIN_SAMPLES for _, _, audio in corpus):
        raise ValueError("need at least one clip long enough to warm up STT (100ms)")
    return corpus


def edit_distance(ref, hyp) -> int:
    row = list(range(len(hyp) + 1))
    for i, a in enumerate(ref, 1):
        next_row = [i]
        for j, b in enumerate(hyp, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1, row[j - 1] + (a != b)))
        row = next_row
    return row[-1]


def summarize(rows) -> dict:
    char_err = char_total = word_err = word_total = 0
    for lang, ref, hyp, _, _ in rows:
        char_ref, char_hyp = (norm_text(unicodedata.normalize("NFKC", s)) for s in (ref, hyp))
        char_err += edit_distance(char_ref, char_hyp)
        char_total += len(char_ref)
        if lang != "zh":
            ref_words, hyp_words = (_EN_WORD.findall(unicodedata.normalize("NFKC", s).lower().replace("’", "'"))
                                    for s in (ref, hyp))
            word_err += edit_distance(ref_words, hyp_words)
            word_total += len(ref_words)
    p50, p95 = np.percentile([row[3] for row in rows], [50, 95])
    rejected = sum(row[4] for row in rows)
    return {"n": len(rows), "t_p50": round(float(p50), 2), "t_p95": round(float(p95), 2),
            "cer": char_err / char_total, "wer": word_err / word_total if word_total else None,
            "lang_false_rejects": rejected, "lang_false_reject_rate": rejected / len(rows)}


async def bench(stt: STT, corpus) -> dict:
    # Exclude one real decode/model load from the steady-state percentiles.
    await stt.transcribe(next(audio for _, _, audio in corpus if audio.size >= MIN_SAMPLES))
    rows = []
    for lang, ref, audio in corpus:
        start = perf_counter()
        hyp = await stt.transcribe(audio)
        rows.append((lang, ref, hyp, (perf_counter() - start) * 1000, stt.last_language_rejected))
    return {"latency_unit": "ms", "all": summarize(rows),
            **{lang: summarize([row for row in rows if row[0] == lang]) for lang in _MIN_CASES}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--engine", choices=(*ENGINES, "both"), default="both")
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--mlx-model", help="Hugging Face repo or local MLX weights directory")
    args = parser.parse_args()
    try:
        corpus = load_corpus(args.manifest)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    engines = ("whisper", "mlx_whisper") if args.engine == "both" else (args.engine,)
    for engine in engines:
        with redirect_stdout(sys.stderr):
            result = asyncio.run(bench(STT(args.whisper_model, engine=engine, mlx_model=args.mlx_model), corpus))
        print(json.dumps({"engine": engine, **result}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
