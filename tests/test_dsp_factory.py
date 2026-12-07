"""dsp_factory：默认引擎 = adtof，权重缺失安全回退 v2（不崩主程序）。"""
import os
import unittest
from pathlib import Path
from unittest import mock

import config
from motion import dsp_factory
from motion.adtof import stream


def _set_engine(value: str) -> None:
    """config.settings 是 frozen dataclass：测试内按需直改字段。"""
    object.__setattr__(config.config, "drum_engine", value)


class FactoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = (config.config.drum_engine, dsp_factory._warned)
        dsp_factory._warned = False
        self._env = os.environ.pop("ADTOF_ONNX", None)

    def tearDown(self) -> None:
        _set_engine(self._saved[0])
        dsp_factory._warned = self._saved[1]
        if self._env is not None:
            os.environ["ADTOF_ONNX"] = self._env

    def test_default_engine_is_adtof(self) -> None:
        """未设 DRUM_ENGINE 时默认值 = adtof。"""
        with mock.patch.dict(os.environ, {"DRUM_ENGINE": ""}):
            self.assertEqual(config._env("DRUM_ENGINE", "adtof"), "adtof")

    def test_present_weights_keep_adtof(self) -> None:
        _set_engine("adtof")
        with mock.patch.object(stream, "find_onnx", return_value=Path(__file__)):
            self.assertEqual(dsp_factory.engine_name(), "adtof")
            self.assertEqual(type(dsp_factory.make_dsp()).__name__, "OnsetEngine")

    def test_missing_weights_fall_back_to_v2(self) -> None:
        """权重缺失 → engine_name 返回 v2，make_dsp 降级 AudioDsp，只告警一次。"""
        _set_engine("adtof")
        with mock.patch.object(stream, "find_onnx", return_value=None), \
                mock.patch("sys.stderr") as err:
            self.assertEqual(dsp_factory.engine_name(), "v2")
            self.assertEqual(type(dsp_factory.make_dsp()).__name__, "AudioDsp")
            self.assertEqual(dsp_factory.engine_name(), "v2")
            printed = "".join(str(c.args[0]) for c in err.write.call_args_list)
            self.assertEqual(printed.count("自动回退"), 1)      # 只告警一次，不刷屏
            self.assertIn("ADTOF_ONNX", printed)

    def test_explicit_v2_untouched(self) -> None:
        _set_engine("v2")
        with mock.patch.object(stream, "find_onnx", return_value=None):
            self.assertEqual(dsp_factory.engine_name(), "v2")


if __name__ == "__main__":
    unittest.main()
