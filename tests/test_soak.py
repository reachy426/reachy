"""浸泡/基线脚本体：只验解析与统计，不加载模型。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from scripts.bench_voice import percentile, run_metrics, summarize
from scripts.soak import Sampler, child_rss_mb, swap_used_mb


def _ps(text):
    return SimpleNamespace(stdout=text)


class SoakToolsTest(unittest.TestCase):
    def test_swap_used_parsing(self):
        out = "total = 2048.00M  used = 812.25M  free = 1235.75M  (encrypted)"
        with mock.patch("scripts.soak.subprocess.run", return_value=_ps(out)):
            self.assertEqual(swap_used_mb(), 812.25)
        with mock.patch("scripts.soak.subprocess.run", return_value=_ps("unavailable")):
            self.assertIsNone(swap_used_mb())

    def test_child_rss_sums_processes(self):
        rss = iter(["1048576", "524288"])  # 1024MB + 512MB
        with mock.patch("scripts.soak.subprocess.run", side_effect=[
                _ps("111\n222\n"), _ps(next(rss)), _ps(next(rss))]):
            self.assertEqual(child_rss_mb(1), 1536.0)

    def test_sampler_report_peaks_and_swap_delta(self):
        sampler = Sampler()
        with mock.patch("scripts.soak.rss_mb", side_effect=[100.0, 220.0]), \
                mock.patch("scripts.soak.child_rss_mb", side_effect=[10.0, 90.0]), \
                mock.patch("scripts.soak.cpu_pct", side_effect=[12.0, 88.5]):
            sampler.sample()
            sampler.sample()
        report = sampler.report(600.0, 100.0, 175.5, 9.8, {"ran": True})
        self.assertEqual((report["rss_peak_main_mb"], report["rss_peak_tts_mb"]), (220.0, 90.0))
        self.assertEqual((report["swap_delta_mb"], report["cpu_peak_pct"]), (75.5, 88.5))
        self.assertEqual((report["samples"], report["vision_fps"]), (2, 9.8))


class DrillTest(unittest.IsolatedAsyncioTestCase):
    async def test_drill_returns_offline_engine_and_recovers(self):
        import asyncio

        import httpx

        from scripts.soak import _drill

        class Chat:
            _cloud = SimpleNamespace()
            engine = "cloud"

            def speech_segments(self, text, on_visible, *, on_search=None):
                async def run():
                    if self.engine == "cloud":
                        raise httpx.ConnectError("offline")
                    yield "本地回答。"
                self.engine = "cloud" if self._cloud.stream is original else "local"
                return run()

        chat = Chat()

        async def cloud_stream(*_a, **_k):
            yield "云端回答。"

        chat._cloud.stream = cloud_stream
        original = cloud_stream
        result = await _drill(chat)
        self.assertTrue(result["offline"].startswith("local"))
        self.assertTrue(result["recovered"].startswith("cloud"))
        self.assertIs(chat._cloud.stream, original)
        await asyncio.sleep(0)


class BenchMathTest(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        values = [40.0, 10.0, 30.0, 20.0]
        self.assertEqual((percentile(values, 50), percentile(values, 95)), (20.0, 40.0))
        self.assertIsNone(percentile([None, None], 50))
        self.assertEqual(percentile([5.0], 95), 5.0)

    def test_run_metrics_and_summary(self):
        marks = {"user_tail": 1.0, "endpoint": 1.1, "stt_done": 1.5,
                 "first_token": 2.0, "first_sound": 2.4, "engine": "cloud"}
        row = run_metrics(marks)
        self.assertEqual((row["stt_ms"], row["ttft_ms"], row["e2e_first_sound_ms"]),
                         (400.0, 500.0, 1400.0))
        summary = summarize([row, row])
        self.assertEqual(summary["stt_ms"], {"p50": 400.0, "p95": 400.0})
        self.assertEqual(set(summary), {"stt_ms", "ttft_ms", "e2e_first_sound_ms"})


if __name__ == "__main__":
    unittest.main()
