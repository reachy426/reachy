"""SMF 真值解析：GM 鼓映射、变长 delta、tempo、running status、未知音符忽略。"""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import drum_midi  # ty: ignore[import-not-found]


def _varint(value: int) -> bytes:
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def _smf(events: list[tuple[int, bytes]], tempo: int = 500_000, ppq: int = 480) -> bytes:
    track = _varint(0) + b"\xff\x51\x03" + tempo.to_bytes(3, "big")
    for delta, payload in events:
        track += _varint(delta) + payload
    track += _varint(0) + b"\xff\x2f\x00"
    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, ppq)
    return header + b"MTrk" + struct.pack(">I", len(track)) + track


class ParseTest(unittest.TestCase):
    def _file(self, data: bytes) -> Path:
        folder = tempfile.mkdtemp()
        path = Path(folder) / "drums.mid"
        path.write_bytes(data)
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        return path

    def test_gm_mapping_and_tempo(self):
        path = self._file(_smf([
            (0, bytes([0x99, 36, 100])),    # kick ch10, 1.0 beat → 0.5s @120
            (480, bytes([0x99, 38, 64])),   # snare 2.0 beats
            (480, bytes([0x99, 42, 32])),   # hat 3.0 beats
            (480, bytes([0x99, 45, 127])),  # tom 4.0 beats
        ]))
        events = drum_midi.parse(path)
        self.assertEqual([drum for _t, drum, _v in events], ["kick", "snare", "hat", "tom"])
        self.assertAlmostEqual(events[0][0], 0.0, places=3)
        self.assertAlmostEqual(events[1][0], 0.5, places=3)
        self.assertAlmostEqual(events[3][0], 1.5, places=3)
        truth = drum_midi.to_truth(events)
        self.assertAlmostEqual(truth[("kick", 0.0)], 100 / 127, places=3)
        self.assertEqual(len(truth), 4)

    def test_running_status_and_unknown_notes(self):
        path = self._file(_smf([
            (0, bytes([0x99, 36, 80])),
            (240, bytes([36, 80])),          # running status
            (240, bytes([99, 90])),          # 非 GM 鼓（FX），忽略
        ]))
        events = drum_midi.parse(path)
        self.assertEqual(len(events), 2)
        self.assertAlmostEqual(events[1][0], 0.25, places=3)

    def test_velocity_zero_is_note_off(self):
        path = self._file(_smf([(0, bytes([0x99, 36, 0]))]))
        self.assertEqual(drum_midi.parse(path), [])

    def test_rejects_non_midi(self):
        with self.assertRaises(ValueError):
            drum_midi.parse(self._file(b"RIFFxxxx"))


if __name__ == "__main__":
    unittest.main()
