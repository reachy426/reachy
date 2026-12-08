"""残留进程清理：只认 ppid=1 的本仓库进程，swap 解析与清理日志可测。"""
import unittest
from unittest import mock

from app.reclaim import find_orphans, kill_orphans, parse_ps, swap_used_mb, sweep

PS = """  100     1 python -u -m app.bridge --handshake h.json
  200   100 /usr/bin/python main.py
  300     1 /Users/j/Reachy/main.py
  400     1 /Users/j/.reachy-mini/bin/audio_tap
  500     1 /Applications/Spotify.app/Contents/MacOS/Spotify
  bad line without numbers
"""


class ParseTest(unittest.TestCase):
    def test_parse_skips_noise(self):
        rows = parse_ps(PS)
        self.assertEqual([pid for pid, _ppid, _cmd in rows], [100, 200, 300, 400, 500])

    def test_only_orphans_of_this_repo(self):
        rows = parse_ps(PS)
        self.assertEqual([pid for pid, _ in find_orphans(rows)], [100, 300, 400])
        self.assertEqual([pid for pid, _ in find_orphans(rows, keep=100)], [300, 400])

    def test_swap_parsing(self):
        out = "total = 11264.00M  used = 10410.38M  free = 853.62M  (encrypted)\n"
        with mock.patch("app.reclaim.subprocess.run",
                        return_value=mock.Mock(stdout=out)):
            self.assertEqual(round(swap_used_mb() or 0.0, 2), 10410.38)


class KillTest(unittest.TestCase):
    def test_kill_targets_survivors_and_reports(self):
        rows = parse_ps(PS)
        with mock.patch("app.reclaim.ps_rows", return_value=rows), \
                mock.patch("app.reclaim.os.kill") as kill:
            killed = kill_orphans()
        self.assertEqual([pid for pid, _ in killed], [100, 300, 400])
        self.assertGreaterEqual(kill.call_count, 3)   # TERM 后补 KILL

    def test_sweep_logs_swap_delta(self):
        lines: list[str] = []
        with mock.patch("app.reclaim.swap_used_mb", side_effect=[50000.0, 10400.0]), \
                mock.patch("app.reclaim.kill_orphans", return_value=[(47628, "app.bridge")]):
            sweep(log=lines.append)
        self.assertTrue(any("清理残留进程 1 个" in line for line in lines))
        self.assertTrue(any("50000MB → 10400MB" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
