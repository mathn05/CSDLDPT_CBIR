"""Đọc ảnh ở kích thước gốc và tách kênh alpha nếu có thể dùng làm mặt nạ."""

import io
from pathlib import Path

import numpy as np
from PIL import Image


IMAGE_SIZE = (384, 384)
ALPHA_THRESHOLD = 128


def _alpha_mask(image):
    """Chỉ dùng alpha khi sau khi phân ngưỡng còn cả hoa và nền."""
    if "A" not in image.getbands() and "transparency" not in image.info:
        return None

    alpha = np.asarray(image.convert("RGBA"))[:, :, 3]
    foreground = alpha >= ALPHA_THRESHOLD
    if not foreground.any():
        raise ValueError("Ảnh trong suốt không có vùng hoa.")
    if foreground.all():
        return None
    return np.where(foreground, 255, 0).astype(np.uint8)


def decode_image(source):
    """Trả về RGB và mặt nạ 0/255 hoặc None. Giữ nguyên tọa độ để khớp ảnh với mask."""
    if isinstance(source, np.ndarray):
        if source.dtype == np.uint8 and source.shape == (*IMAGE_SIZE, 3):
            return source, None
        if source.dtype != np.uint8 or source.ndim not in (2, 3):
            raise ValueError("Expected a uint8 image.")
        source = Image.fromarray(source)

    if isinstance(source, bytes):
        source = io.BytesIO(source)
    if isinstance(source, (str, Path, io.BytesIO)):
        with Image.open(source) as image:
            return decode_image(image)

    if not isinstance(source, Image.Image):
        raise ValueError(f"Unsupported image input type: {type(source)}")
    if source.size != IMAGE_SIZE:
        raise ValueError("Ảnh đầu vào phải có kích thước 384 × 384 px.")

    rgb = np.asarray(source.convert("RGB"))
    return rgb, _alpha_mask(source)


def load_image(source):
    """Đọc riêng ba kênh màu của ảnh."""
    rgb, _ = decode_image(source)
    return rgb
