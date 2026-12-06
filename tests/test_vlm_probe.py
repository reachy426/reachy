"""VLM 探测/自检与 Mirage sidecar：只测纯函数，不联网、不加载模型。"""
import base64
import unittest

from scripts.vlm_mirage_server import _cn, _image_bytes, _question, describe_to_text
from scripts.vlm_probe import check_line, classify, format_size, summarize


class ProbeClassifyTest(unittest.TestCase):
    def test_cactus_repo_points_at_our_sidecar(self):
        kind, command = classify(["config.json", "mirage.cact", "mirage.safetensors"],
                                 "cactus-compute")
        self.assertEqual(kind, "cactus")
        self.assertIn("vlm_mirage_server.py --port 8082", command)

    def test_gguf_and_mlx_have_single_commands(self):
        self.assertEqual(classify(["q4.gguf"], "")[0], "gguf")
        self.assertIn("llama-server -m q4.gguf", classify(["q4.gguf"], "")[1])
        self.assertEqual(classify(["config.json", "model.safetensors"], "")[0], "mlx")
        self.assertEqual(classify(["weights.onnx"], "")[0], "unknown")

    def test_format_size_and_summary_lines(self):
        self.assertEqual(format_size(21611043), "20.6MB")
        self.assertEqual(format_size(None), "?")
        payload = {"id": "Cactus-Compute/mirage", "library_name": "cactus-compute",
                   "cardData": {"license": "apache-2.0"},
                   "siblings": [{"rfilename": "mirage.cact", "size": 21611043}]}
        text = summarize(payload)
        self.assertIn("license=apache-2.0", text)
        self.assertIn("mirage.cact=20.6MB", text)
        self.assertIn("判定: cactus", text)


class ProbeCheckLineTest(unittest.TestCase):
    def test_ok_and_degraded_lines(self):
        ok = {"ok": True, "status": 200, "first_ms": 78.4, "total_ms": 88.0,
              "text": "画面里可见：蓝色方形。", "degraded": False}
        self.assertTrue(check_line(ok).startswith("[OK] HTTP 200 first=78ms total=88ms"))
        bad = dict(ok, text="看不清", degraded=True)
        self.assertTrue(check_line(bad).startswith("[DEGRADED]"))


class MirageTextTest(unittest.TestCase):
    def test_objects_text_and_fallback(self):
        payload = {"objects": [
            {"name": "blue square", "position": "bottom left", "score": 0.76},
            {"name": "red circle", "position": "center", "score": 0.80},
            {"name": "noise", "position": "top", "score": 0.10},
        ], "text": [{"string": "HELLO12"}]}
        text = describe_to_text(payload)
        self.assertIn("左下蓝色方形", text)
        self.assertIn("中间红色圆形", text)
        self.assertNotIn("noise", text)          # 低分物体被丢掉
        self.assertIn("画面文字：HELLO12", text)
        self.assertEqual(describe_to_text({"objects": [], "text": []}), "看不清")

    def test_word_and_position_translation(self):
        self.assertEqual(_cn("black rectangle"), "黑色矩形")
        self.assertEqual(_cn("person"), "人")
        self.assertEqual(_cn(""), "物体")


class MirageRequestTest(unittest.TestCase):
    def test_image_bytes_from_data_url(self):
        raw = b"\xff\xd8jpeg"
        url = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
        message = {"role": "user", "content": [
            {"type": "text", "text": "有什么"}, {"type": "image_url", "image_url": {"url": url}}]}
        self.assertEqual(_image_bytes(message), raw)
        self.assertEqual(_question([message]), "有什么")
        self.assertIsNone(_image_bytes({"role": "user", "content": "纯文本"}))
        self.assertEqual(_question([]), "")


if __name__ == "__main__":
    unittest.main()
