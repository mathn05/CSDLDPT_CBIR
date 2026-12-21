import io
from pathlib import Path

import numpy as np
from PIL import Image


def decode_image(source):
    """Decode the input at its original dimensions."""
    if isinstance(source, np.ndarray):
        if source.dtype == np.uint8 and source.shape == (384, 384, 3):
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
    if source.size != (384, 384):
        raise ValueError("Ảnh đầu vào phải có kích thước 384 × 384 px.")
    rgb = np.asarray(source.convert("RGB"))
    alpha = None
    if "A" in source.getbands() or "transparency" in source.info:
        channel = np.asarray(source.convert("RGBA"))[:, :, 3]
        if np.any(channel < 255):
            alpha = np.where(channel >= 128, 255, 0).astype(np.uint8)
            if not alpha.any():
                raise ValueError("Ảnh trong suốt không có vùng hoa.")
            if alpha.all():
                alpha = None
    return rgb, alpha


def load_image(source):
    return decode_image(source)[0]
