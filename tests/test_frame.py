"""帧编码：CIImage/CGImage → 标准 JPEG（不碰相机、不触发权限弹窗）。"""
import builtins
import io
import unittest
from unittest.mock import patch

from PIL import Image

from robot.frame import cgimage_jpeg, encode_jpeg, scale_factor

try:
    import Quartz
except ImportError:  # pragma: no cover — 无 pyobjc 的平台跳过真实编码用例
    Quartz = None


def _cgimage(width=1600, height=900):
    quartz = Quartz
    assert quartz is not None
    context = quartz.CIContext.contextWithOptions_(  # ty: ignore[missing-attribute]
        {quartz.kCIContextUseSoftwareRenderer: False})  # ty: ignore[missing-attribute]
    color = quartz.CIColor.colorWithRed_green_blue_alpha_(0.2, 0.5, 0.9, 1.0)  # ty: ignore[missing-attribute]
    image = quartz.CIImage.imageWithColor_(color)  # ty: ignore[missing-attribute]
    rect = quartz.CGRectMake(0, 0, width, height)  # ty: ignore[missing-attribute]
    image = image.imageByCroppingToRect_(rect)
    return context.createCGImage_fromRect_(image, image.extent())


@unittest.skipUnless(Quartz is not None, "需要 pyobjc Quartz")
class CgImageJpegTest(unittest.TestCase):
    def test_cgimage_encodes_scaled_standard_jpeg(self):
        data = cgimage_jpeg(_cgimage())
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertTrue(data.endswith(b"\xff\xd9"))
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.size, (768, 432))
            red, green, blue = image.convert("RGB").tobytes()[:3]
        self.assertGreater(blue, red)
        self.assertGreater(green, red)

    def test_no_camera_and_no_imageio_module_needed(self):
        real_import = builtins.__import__

        def guarded(name, *args, **kwargs):
            if name == "ImageIO":
                raise ModuleNotFoundError("No module named 'ImageIO'")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=guarded):
            data = cgimage_jpeg(_cgimage(640, 480))
        self.assertTrue(data.startswith(b"\xff\xd8"))


class PilEncoderTest(unittest.TestCase):
    def test_encode_jpeg_and_scale_factor(self):
        data = encode_jpeg(Image.new("RGB", (1000, 500), "white"))
        self.assertTrue(data.startswith(b"\xff\xd8"))
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(max(image.size), 768)
        self.assertEqual(scale_factor(4000, 1000, 768), 768 / 4000)
        self.assertEqual(scale_factor(640, 480, 768), 1.0)


if __name__ == "__main__":
    unittest.main()
