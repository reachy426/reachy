import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from brain.stt import STT, _select_model
from config import config


class STTTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.decode = Mock(return_value={"language": "zh", "text": "那就 check 一下。"})
        self.mx = Mock()
        modules = {"mlx": SimpleNamespace(core=self.mx), "mlx.core": self.mx,
                   "mlx_whisper": SimpleNamespace(transcribe=self.decode)}
        self.enterContext(patch.dict("sys.modules", modules))
        self.stt = STT(engine="mlx_whisper", mlx_model="test-model")
        self.enterContext(patch("brain.stt.config", replace(config, stt_initial_prompt="")))

    async def test_normalization_short_input_and_decoder_options(self):
        self.stt.last_emotion = "old"
        self.stt.last_language_rejected = True
        self.assertEqual(await self.stt.transcribe(np.zeros(1599)), "")
        self.assertIsNone(self.stt.last_emotion)
        self.assertFalse(self.stt.last_language_rejected)
        self.decode.assert_not_called()
        self.mx.clear_cache.assert_not_called()

        self.assertEqual(await self.stt.transcribe(np.full((1600, 2), 2.0), "auto"), "那就 check 一下。")
        args, options = self.decode.call_args
        np.testing.assert_array_equal(args[0], np.ones(1600, np.float32))
        self.assertEqual(args[0].dtype, np.float32)
        self.assertEqual(options, {"path_or_hf_repo": "test-model", "language": None,
                                   "task": "transcribe", "temperature": 0.0, "initial_prompt": None,
                                   "condition_on_previous_text": False, "no_speech_threshold": 0.6,
                                   "without_timestamps": True})
        self.assertNotIn("请用", str(options["initial_prompt"]))
        self.mx.clear_cache.assert_called_once_with()

    async def test_initial_prompt_override_is_natural_text(self):
        with patch("brain.stt.config", replace(config, stt_initial_prompt="今天试试 Python。")):
            await self.stt.transcribe(np.ones(1600))
        self.assertEqual(self.decode.call_args.kwargs["initial_prompt"], "今天试试 Python。")

    async def test_language_filter_drops_only_long_auto_ja_or_ko(self):
        for lang in ("zh", "en", "yue", "ja", "ko"):
            self.decode.return_value = {"language": lang, "text": "你好 test"}
            for n, hint in ((19_200, None), (19_201, None), (19_201, lang)):
                with self.subTest(lang=lang, n=n, hint=hint):
                    rejected = lang in {"ja", "ko"} and n > 19_200 and hint is None
                    result = await self.stt.transcribe(np.ones(n), hint)
                    self.assertEqual(result, "" if rejected else "你好 test")
                    self.assertEqual(self.stt.last_language_rejected, rejected)

    async def test_segments_drop_hallucinations_and_repetition(self):
        self.decode.return_value = {"language": "en", "segments": [
            {"text": "字幕by索兰娅"}, {"text": "check 一下。"},
            {"text": "again " * 20, "compression_ratio": 3.1},
        ]}
        self.assertEqual(await self.stt.transcribe(np.ones(1600)), "check 一下。")
        self.assertFalse(self.stt.last_language_rejected)

    async def test_decode_and_cleanup_stay_on_one_worker_including_on_failure(self):
        decode_threads, clear_threads = [], []

        def decode(*args, **kwargs):
            decode_threads.append(threading.get_ident())
            if len(decode_threads) == 2:
                raise RuntimeError("decode failed")
            return {"text": "hello"}

        self.decode.side_effect = decode
        self.mx.clear_cache.side_effect = lambda: clear_threads.append(threading.get_ident())
        audio = np.ones(1600)
        self.assertEqual(await self.stt.transcribe(audio), "hello")
        with self.assertRaisesRegex(RuntimeError, "decode failed"):
            await self.stt.transcribe(audio)
        self.assertEqual(decode_threads, clear_threads)
        self.assertEqual(len(set(decode_threads)), 1)
        self.assertNotEqual(decode_threads[0], threading.get_ident())

    async def test_cache_failure_does_not_discard_transcript(self):
        self.mx.clear_cache.side_effect = RuntimeError("cache failed")
        with self.assertLogs("brain.stt", "ERROR"):
            self.assertEqual(await self.stt.transcribe(np.ones(1600)), "那就 check 一下。")

    async def test_legacy_override_and_rejection_propagation(self):
        audio = np.ones(1600)
        with patch("brain.stt.config", replace(config, stt_engine="whisper", stt_mlx_model="unused")), \
                patch("brain.stt.WhisperSTT") as factory:
            factory.return_value.transcribe = AsyncMock(return_value="")
            factory.return_value.last_language_rejected = True
            stt = STT()
            self.assertEqual(await stt.transcribe(audio, "auto"), "")
            self.assertTrue(stt.last_language_rejected)
            factory.assert_called_once_with("small", "cpu", "int8", initial_prompt=None)
            factory.return_value.transcribe.assert_awaited_once_with(audio, None)
        self.decode.assert_not_called()

    def test_unknown_engine_fails(self):
        with self.assertRaisesRegex(ValueError, "STT_ENGINE"):
            STT(engine="typo")

    def test_local_model_must_have_weights_and_quantization(self):
        repo = "mlx-community/whisper-large-v3-turbo-q4"
        with tempfile.TemporaryDirectory() as tmp, patch("brain.stt._LOCAL_TURBO", Path(tmp)):
            path = Path(tmp)
            (path / "config.json").write_text('{"quantization":{"bits":4}}')
            self.assertEqual(_select_model(repo), repo)
            (path / "weights.safetensors").touch()
            self.assertEqual(_select_model(repo), tmp)
            self.assertEqual(_select_model("explicit"), "explicit")
            full = "mlx-community/whisper-large-v3-turbo"
            self.assertEqual(_select_model(full), full)
            (path / "config.json").write_text('{}')
            self.assertEqual(_select_model(repo), repo)

    async def test_isolated_silence_phrases_not_embedded_speech(self):
        for phrase in ("Thank you very much.", "謝謝大家", "谢谢大家！", "of anything comprehensive."):
            self.decode.return_value = {"text": phrase}
            self.assertEqual(await self.stt.transcribe(np.ones(1600)), "")
        self.decode.return_value = {"text": "Thank you very much. Now play some music."}
        self.assertIn("Thank you", await self.stt.transcribe(np.ones(1600)))
