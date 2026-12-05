import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

import numpy as np

from brain.stt import STT
from scripts.bench_stt import bench, load_corpus, summarize


class BenchSTTTest(unittest.IsolatedAsyncioTestCase):
    def test_manifest_validates_counts_and_loads_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "corpus.jsonl"
            with wave.open(str(manifest.with_name("sample.wav")), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                wav.writeframes(bytes(3200))
            cases = [{"wav": "sample.wav", "lang": lang, "text": text}
                     for lang, text, n in (("zh", "你好", 8), ("en", "hi", 6), ("mixed", "来一个 test", 6))
                     for _ in range(n)]
            manifest.write_text("\n".join(map(json.dumps, cases[:-1])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "need at least"):
                load_corpus(manifest)
            with manifest.open("a", encoding="utf-8") as f:
                f.write("\n" + json.dumps(cases[-1]))
            corpus = load_corpus(manifest)
            self.assertEqual(len(corpus), 20)
            np.testing.assert_array_equal(corpus[0][2], np.zeros(1600, np.float32))

    def test_scores_cer_english_wer_and_only_language_rejections(self):
        rows = [("zh", "你好", "你", 10.0, False), ("en", "hi", "", 20.0, True),
                ("mixed", "来 check！", "來 check", 30.0, False)]
        self.assertEqual(summarize(rows), {"n": 3, "t_p50": 20.0, "t_p95": 29.0, "cer": 0.4,
                                          "wer": 0.5, "lang_false_rejects": 1,
                                          "lang_false_reject_rate": 1 / 3})
        self.assertIsNone(summarize(rows[:1])["wer"])

    async def test_bench_excludes_warmup_and_groups_results(self):
        corpus = [(lang, "hi", np.zeros(1600)) for lang in ("zh", "en", "mixed")]
        stt = Mock(spec=STT, last_language_rejected=False)
        stt.transcribe.return_value = "hi"
        result = await bench(stt, corpus)
        self.assertEqual(stt.transcribe.await_count, 4)
        self.assertEqual(result["all"]["n"], 3)
        self.assertEqual(result["mixed"]["cer"], 0)
