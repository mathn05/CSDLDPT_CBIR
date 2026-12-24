"""So sánh một ảnh truy vấn với một ảnh hoặc toàn bộ ma trận đặc trưng đã chuẩn hóa."""

import numpy as np

from flower_cbir.core.schema import F2, FEATURE_DIM, HS, IAP, IEP, LBP8, LBP16, RADIAL, SCALARS, VALUE
from flower_cbir.settings import validate_weights


def hellinger_dist(p: np.ndarray, q: np.ndarray) -> np.ndarray:
    """Khoảng cách Hellinger giữa các histogram xác suất, tính theo chiều cuối."""
    root_p = np.sqrt(np.maximum(p, 0.0))
    root_q = np.sqrt(np.maximum(q, 0.0))
    squared_difference = (root_p - root_q) ** 2
    return np.sqrt(0.5 * np.sum(squared_difference, axis=-1))


def rms_transform(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Tính căn trung bình bình phương sai khác rồi đưa kết quả về [0, 1)."""
    rms = np.sqrt(np.mean((a - b) ** 2, axis=-1))
    return rms / (1.0 + rms)


def compute_group_distances(query_norm: np.ndarray, target_norm: np.ndarray):
    """Tính D1–D4 và giữ từng khoảng cách thành phần để giải thích kết quả."""
    # target[..., phần] chọn cùng các cột cho cả vector (163,) và ma trận (N, 163).
    query, target = query_norm, target_norm

    # F1 và F3 đều gồm hai histogram đã chuẩn hóa độc lập, mỗi histogram góp một nửa.
    d_hs = hellinger_dist(query[HS], target[..., HS])
    d_v = hellinger_dist(query[VALUE], target[..., VALUE])
    d1 = 0.5 * (d_hs + d_v)

    d2 = rms_transform(query[F2], target[..., F2])

    d_lbp8 = hellinger_dist(query[LBP8], target[..., LBP8])
    d_lbp16 = hellinger_dist(query[LBP16], target[..., LBP16])
    d3 = 0.5 * (d_lbp8 + d_lbp16)

    # Bốn khối F4 có số chiều khác nhau nhưng mỗi khối đóng góp 1/4 khoảng cách D4.
    d_scalars = rms_transform(query[SCALARS], target[..., SCALARS])
    d_fourier = rms_transform(query[RADIAL], target[..., RADIAL])
    d_iap = rms_transform(query[IAP], target[..., IAP])
    d_iep = rms_transform(query[IEP], target[..., IEP])
    d4 = 0.25 * (d_scalars + d_fourier + d_iap + d_iep)

    details = {
        "D1": d1,
        "D2": d2,
        "D3": d3,
        "D4": d4,
        "d_hs": d_hs,
        "d_v": d_v,
        "d_lbp8": d_lbp8,
        "d_lbp16": d_lbp16,
        "d4_scalars": d_scalars,
        "d4_fourier": d_fourier,
        "d4_iap": d_iap,
        "d4_iep": d_iep,
    }
    return d1, d2, d3, d4, details


def compute_overall_distance(query_norm: np.ndarray, target_norm: np.ndarray,
                             weights=(0.25, 0.25, 0.25, 0.25)):
    """Trả về khoảng cách có trọng số, độ tương đồng và chi tiết từng nhóm."""
    query = np.asarray(query_norm)
    target = np.asarray(target_norm)
    if query.shape != (FEATURE_DIM,) or target.ndim not in (1, 2) or target.shape[-1] != FEATURE_DIM:
        raise ValueError("Distance requires a 163D query and 163D targets.")
    if not np.isfinite(query).all() or not np.isfinite(target).all():
        raise ValueError("Distance inputs must be finite.")

    w1, w2, w3, w4 = validate_weights(weights)
    d1, d2, d3, d4, details = compute_group_distances(query, target)
    distance = w1 * d1 + w2 * d2 + w3 * d3 + w4 * d4
    similarity = np.clip(1.0 - distance, 0.0, 1.0)
    return distance, similarity, details
