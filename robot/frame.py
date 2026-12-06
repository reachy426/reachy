"""robot/frame.py — CVPixelBuffer/CGImage → 标准 JPEG（CoreImage + ImageIO）。

不猜像素格式、不做 PIL raw 解码：`CIImage.imageWithCVPixelBuffer_` 接受任意
格式（BGRA / 420v / 双平面），渲染成独立 CGImage 后即可安全脱离回调持有的
buffer；编码走 ImageIO，长边默认缩到 ≤768。
"""

from __future__ import annotations

import base64
import io

_CI_CONTEXT = None


def _ci_context():
    """复用一个 CIContext（GPU），避免每次抓拍重建。"""
    global _CI_CONTEXT
    if _CI_CONTEXT is None:
        import Quartz

        _CI_CONTEXT = Quartz.CIContext.contextWithOptions_(  # ty: ignore[missing-attribute]
            {Quartz.kCIContextUseSoftwareRenderer: False})  # ty: ignore[missing-attribute]
    return _CI_CONTEXT


def pixel_format(pixel) -> int:
    import Quartz

    return int(Quartz.CVPixelBufferGetPixelFormatType(pixel))  # ty: ignore[missing-attribute]


def frame_cgimage(pixel):
    """CVPixelBuffer（任意像素格式/平面）→ 独立 CGImage，渲染后即与 buffer 解耦。"""
    import Quartz

    ci = Quartz.CIImage.imageWithCVPixelBuffer_(pixel)  # ty: ignore[missing-attribute]
    if ci is None:
        raise RuntimeError("CIImage 创建失败")
    return _ci_context().createCGImage_fromRect_(ci, ci.extent())


def scale_factor(width: int, height: int, max_side: int) -> float:
    return min(1.0, max_side / max(1, max(width, height)))


def cgimage_jpeg(cgimage, max_side: int = 768, quality: float = 0.8) -> bytes:
    """CGImage → 标准 JPEG（长边 ≤max_side）。ImageIO 走 pyobjc 的 Quartz 命名空间。"""
    import Quartz

    width = int(Quartz.CGImageGetWidth(cgimage))  # ty: ignore[missing-attribute]
    height = int(Quartz.CGImageGetHeight(cgimage))  # ty: ignore[missing-attribute]
    scale = scale_factor(width, height, max_side)
    context = _ci_context()
    ci = Quartz.CIImage.imageWithCGImage_(cgimage)  # ty: ignore[missing-attribute]
    if scale < 1.0:
        transform = Quartz.CGAffineTransformMakeScale(scale, scale)  # ty: ignore[missing-attribute]
        ci = ci.imageByApplyingTransform_(transform)
        cgimage = context.createCGImage_fromRect_(ci, ci.extent())
    options = {Quartz.kCGImageDestinationLossyCompressionQuality: quality}  # ty: ignore[missing-attribute]
    try:
        from Foundation import NSMutableData  # ty: ignore[missing-module-member]

        data = NSMutableData.data()
        dest = Quartz.CGImageDestinationCreateWithData(data, "public.jpeg", 1, None)  # ty: ignore[missing-attribute]
        if dest is None:
            raise RuntimeError("JPEG destination 创建失败")
        Quartz.CGImageDestinationAddImage(dest, cgimage, options)  # ty: ignore[missing-attribute]
        if not Quartz.CGImageDestinationFinalize(dest):  # ty: ignore[missing-attribute]
            raise RuntimeError("JPEG 编码失败")
        return bytes(data)
    except AttributeError:  # 旧 pyobjc 未在 Quartz 导出 ImageIO → 用 CIContext 直接编码
        space = Quartz.CGColorSpaceCreateDeviceRGB()  # ty: ignore[missing-attribute]
        blob = context.JPEGRepresentationOfImage_colorSpace_options_(ci, space, options)
        return bytes(blob)


def encode_jpeg(image, max_side: int = 768, quality: int = 80) -> bytes:
    """PIL Image → JPEG（离线工具/单测用，不参与相机链路）。"""
    width, height = image.size
    scale = scale_factor(width, height, max_side)
    if scale < 1.0:
        image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
