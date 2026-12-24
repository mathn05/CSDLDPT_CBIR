"""Quy trình dùng chung cho ảnh trong kho và ảnh truy vấn."""

import time

import numpy as np

from flower_cbir.core.deeplab import run_deeplab
from flower_cbir.core.features import extract_all_features
from flower_cbir.core.preprocess import decode_image
from flower_cbir.core.segmentation import clean_mask, create_mask_overlay, make_cutout
from flower_cbir.settings import load_config


def _select_mask(rgb, supplied_mask, alpha):
    """Ưu tiên mặt nạ truyền vào, sau đó đến alpha. Chỉ chạy DeepLab khi thiếu cả hai."""
    if supplied_mask is None and alpha is None:
        mask, overlay, model_info = run_deeplab(rgb)
        method = load_config()["segmentation"]["method"]
        return mask, overlay, {"method": method, **model_info}

    mask = supplied_mask if supplied_mask is not None else alpha
    if np.shape(mask) != rgb.shape[:2]:
        raise ValueError("Mask dimensions must match the input image.")
    mask = clean_mask(np.asarray(mask))
    if supplied_mask is not None and alpha is not None and not np.array_equal(mask, alpha):
        raise ValueError("Supplied mask and PNG alpha disagree.")

    method = "supplied_mask" if supplied_mask is not None else "png_alpha"
    return mask, create_mask_overlay(rgb, mask), {"method": method}


def segment_image(source, supplied_mask=None):
    """Đọc ảnh, xác định vùng hoa trên RGB gốc rồi mới xóa màu nền."""
    started = time.perf_counter()
    rgb, alpha = decode_image(source)
    decode_ms = (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    mask, overlay, segmentation = _select_mask(rgb, supplied_mask, alpha)
    rgba = make_cutout(rgb, mask)
    segmentation_ms = (time.perf_counter() - started) * 1000
    return {
        "image_rgb": rgb,
        "cutout_rgba": rgba,
        "mask_binary": mask,
        "overlay": overlay,
        "segmentation": segmentation,
        "timings": {"decode_ms": decode_ms, "segmentation_ms": segmentation_ms},
    }


def extract_image(source, supplied_mask=None):
    """Trích đặc trưng từ RGB đã tách nền. Kênh alpha chỉ xác định vùng hoa."""
    result = segment_image(source, supplied_mask)
    started = time.perf_counter()
    rgb = np.ascontiguousarray(result["cutout_rgba"][:, :, :3])
    vector, explanation = extract_all_features(rgb, result["mask_binary"])
    result["timings"]["extraction_ms"] = (time.perf_counter() - started) * 1000
    return {**result, "raw_vector": vector, "explanation": explanation}
