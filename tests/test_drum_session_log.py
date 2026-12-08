"""判定台账：每首歌一个 CSV，自动检出与人工标记同表，切歌换文件且不重复落盘。"""
import csv
import tempfile
import unittest
from pathlib import Path

from motion import drum_debug_bus as debug
from motion.drum_session_log import HEADER, DecisionLog


def _event(t: float, drum: str = "kick", velocity: float = 0.8) -> dict:
    return {"t": t, "drum": drum, "velocity": velocity, "raw": 3.5, "thr": 1.3}


class DecisionLogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.log = DecisionLog(Path(self.tmp.name))
        debug.bus.reset()
        debug.bus.meta = debug.Meta(name="Song", artist="Artist", key="Song|Artist",
                                   preset="edm", anchor=100.0, anchor_ms=0, rate=1.0)

    def tearDown(self) -> None:
        self.tmp.cleanup()
        debug.bus.reset()

    def _path(self) -> Path:
        path = self.log.path
        assert path is not None
        return path

    def _rows(self) -> list[dict]:
        with self._path().open(encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_one_file_per_track_with_header(self) -> None:
        self.assertEqual(self.log.ingest([_event(100.5)]), 1)
        self.assertEqual(self.log.ingest([_event(101.0, "snare")]), 1)
        self.assertEqual(self.log.ingest([_event(101.0, "snare")]), 0)  # 游标幂等
        rows = self._rows()
        self.assertEqual(tuple(rows[0]), HEADER)
        self.assertEqual([row["kind"] for row in rows], ["kick", "snare"])
        self.assertEqual(rows[0]["source"], "auto")
        self.assertEqual(rows[0]["raw_score"], "3.5")
        self.assertEqual(rows[0]["threshold"], "1.3")
        self.assertEqual(rows[0]["track"], "Song")
        self.assertTrue(self._path().name.endswith("-Song-Artist.csv"))

    def test_track_change_starts_new_file(self) -> None:
        self.log.ingest([_event(100.5)])
        first = self._path()
        debug.bus.meta = debug.Meta(name="Next", artist="Band", key="Next|Band",
                                   anchor=200.0, anchor_ms=0, rate=1.0)
        self.log.roll(debug.bus.meta)
        self.assertNotEqual(self.log.path, first)
        self.assertEqual(self.log.rows, 0)
        self.log.ingest([_event(200.5, "snare")])
        self.assertEqual(len(self._rows()), 1)
        with first.open(encoding="utf-8") as handle:      # 上一首的行留在旧文件
            self.assertEqual(len(list(csv.DictReader(handle))), 1)

    def test_late_event_keeps_old_track_file(self) -> None:
        """切歌后迟到的上一首事件必须留在上一首的文件里。"""
        def event(t: float) -> dict:
            return {**_event(t), "key": "Song|Artist", "track": "Song",
                    "artist": "Artist"}

        self.log.ingest([event(100.5)])
        first = self._path()
        debug.bus.meta = debug.Meta(name="Next", artist="Band", key="Next|Band",
                                   anchor=200.0, anchor_ms=0, rate=1.0)
        self.log.ingest([event(101.0)])
        self.assertIsNone(self.log.path)                  # 新曲目还没判定 → 不建空文件
        self.assertEqual(self.log.summary()["songs"], 1)
        with first.open(encoding="utf-8") as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 2)
        self.log.annotate({"kind": "FN", "drum": "snare", "clock": "00:00.5",
                            "position_ms": 500, "note": "",
                            "meta": {"name": "Next", "artist": "Band"}})
        self.assertEqual(self.log.summary()["songs"], 2)

    def test_annotation_goes_into_same_table(self) -> None:
        self.log.ingest([_event(100.5)])
        self.log.annotate({"kind": "FN", "drum": "kick", "clock": "00:01.0",
                           "position_ms": 1000, "note": "漏检",
                           "meta": {"name": "Song", "artist": "Artist", "preset": "edm"}})
        rows = self._rows()
        self.assertEqual([row["source"] for row in rows], ["auto", "FN"])
        self.assertEqual(rows[1]["kind"], "kick")
        self.assertEqual(rows[1]["note"], "漏检")

    def test_rows_are_sorted_by_position(self) -> None:
        """人工标记先写、检测行后到，落盘也必须按 position_ms 单调。"""
        self.log.annotate({"kind": "FN", "drum": "kick", "clock": "00:02.0",
                           "position_ms": 2000, "note": "",
                           "meta": {"name": "Song", "artist": "Artist", "preset": "edm"}})
        self.log.ingest([_event(100.5), _event(101.0, "snare")])
        rows = self._rows()
        self.assertEqual([int(r["position_ms"]) for r in rows], sorted(
            int(r["position_ms"]) for r in rows))
        self.assertEqual(len(rows), 3)

    def test_csv_export_falls_back_to_header(self) -> None:
        self.assertEqual(self.log.csv().strip(), ",".join(HEADER))


if __name__ == "__main__":
    unittest.main()
