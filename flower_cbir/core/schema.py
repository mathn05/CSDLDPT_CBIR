"""Thứ tự cố định của vector đặc trưng dùng chung cho trích xuất, so sánh và lưu trữ."""

import numpy as np


EXTRACTOR_VERSION = "report1-163-v4-rgba"
GROUP_LENGTHS = (78, 18, 28, 39)
FEATURE_DIM = sum(GROUP_LENGTHS)

# Các khoảng chỉ số trong vector 163 chiều, không bao gồm cận phải.
F1, F2, F3, F4 = slice(0, 78), slice(78, 96), slice(96, 124), slice(124, 163)
GROUP_SLICES = (F1, F2, F3, F4)
HS, VALUE = slice(0, 72), slice(72, 78)
LBP8, LBP16 = slice(96, 106), slice(106, 124)
HISTOGRAM_SLICES = (HS, VALUE, LBP8, LBP16)
SCALARS, RADIAL = slice(124, 128), slice(128, 140)
IAP, IEP = slice(140, 156), slice(156, 163)

F1_NAMES = (
    [f"hs_h{h:02d}_s{s:02d}" for h in range(12) for s in range(6)]
    + [f"v_{v:02d}" for v in range(6)]
)
F2_NAMES = [
    f"lab_r{ring}_{channel}_{stat}"
    for ring in range(1, 4)
    for channel in ("L", "a", "b")
    for stat in ("mean", "std")
]
F3_NAMES = (
    [f"lbp8_r1_{i:02d}" for i in range(10)]
    + [f"lbp16_r2_{i:02d}" for i in range(18)]
)
F4_NAMES = (
    ["circularity", "solidity", "aspect_ratio_rotated", "rotated_extent"]
    + [f"radial_spectrum_{i:02d}" for i in range(1, 13)]
    + [f"iap_ring{r}_angle{a}" for r in range(1, 5) for a in range(4)]
    + [f"iep_ring{r}_density" for r in range(1, 6)]
    + ["iep_slope", "iep_cv"]
)
FEATURE_NAMES = F1_NAMES + F2_NAMES + F3_NAMES + F4_NAMES


def validate_features(values):
    """Kiểm tra số chiều, tính hữu hạn và tổng xác suất của từng histogram."""
    array = np.asarray(values)
    if array.ndim not in (1, 2) or array.shape[-1] != FEATURE_DIM or not np.isfinite(array).all():
        raise ValueError("Expected finite 163-dimensional feature vectors.")
    if array.ndim == 2 and not len(array):
        raise ValueError("The feature matrix is empty.")

    for part in HISTOGRAM_SLICES:
        hist = array[..., part]
        if np.any(hist < 0) or not np.allclose(hist.sum(axis=-1), 1, rtol=0, atol=2e-6):
            raise ValueError("Each HS, V, LBP8 and LBP16 histogram must sum to one.")
    return array


def feature_columns(vector):
    """PostgreSQL lưu trung bình và độ lệch chuẩn Lab ở hai cột riêng."""
    values = validate_features(vector).tolist()
    lab = values[F2]
    means, stds = lab[::2], lab[1::2]
    return (
        values[HS], values[VALUE], means, stds, values[F3],
        *values[SCALARS], values[RADIAL], values[IAP], values[IEP],
    )


def vector_from_columns(columns):
    """Ghép lại các cặp trung bình, độ lệch chuẩn theo đúng thứ tự trong F2."""
    hs, value, means, stds, lbp, circularity, solidity, aspect, extent, radial, iap, iep = columns
    lab = np.column_stack((means, stds)).ravel().tolist()
    scalars = [circularity, solidity, aspect, extent]
    return np.asarray(hs + value + lab + lbp + scalars + radial + iap + iep, dtype=np.float32)
