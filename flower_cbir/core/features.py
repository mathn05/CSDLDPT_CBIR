"""Trích 163 đặc trưng theo thứ tự F1, F2, F3, F4 quy định trong schema.py.

Mỗi hàm extract_f* trả về một vector dùng để truy vấn và dữ liệu trung gian
để giải thích cách tính từng đặc trưng.
"""

from functools import lru_cache

import cv2
import numpy as np
from skimage.feature import local_binary_pattern

from flower_cbir.core.geometry import compute_geometry
from flower_cbir.core.schema import validate_features


def _normalize_histogram(counts):
    """Chia từng ô cho tổng số mẫu của chính histogram đó."""
    total = float(np.sum(counts))
    return counts / total if total > 0 else counts


def extract_f1(image_rgb: np.ndarray, geom: dict, epsilon: float = 1e-12):
    """F1 gồm 72 ô màu HS và 6 ô độ sáng V. Mỗi histogram có tổng bằng 1."""
    # Với RGB float32 trong [0, 1], OpenCV trả H theo độ, S và V trong [0, 1].
    rgb = image_rgb.astype(np.float32) / 255.0
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue, saturation, value = hsv[geom["m_bool"]].T
    if hue.size == 0:
        return np.zeros(78, dtype=np.float32), {"hs_2d": np.zeros((12, 6)), "v_hist": np.zeros(6)}

    hue_edges = np.linspace(0.0, 360.0, 13)
    unit_edges = np.linspace(0.0, 1.0, 7)
    hs_counts, _, _ = np.histogram2d(
        np.mod(hue, 360.0), saturation, bins=[hue_edges, unit_edges]
    )
    value_counts, _ = np.histogram(value, bins=unit_edges)
    hs_hist = _normalize_histogram(hs_counts)
    value_hist = _normalize_histogram(value_counts).astype(np.float32)

    # Trải theo hàng để ô (h, s) nằm ở vị trí h * 6 + s.
    vector = np.concatenate([hs_hist.ravel().astype(np.float32), value_hist])
    return vector, {"hs_2d": hs_hist, "v_hist": value_hist}


def extract_f2(image_rgb: np.ndarray, geom: dict, epsilon: float = 1e-12):
    """F2 gồm 3 vành từ trong ra ngoài × 3 kênh Lab × (trung bình, độ lệch chuẩn)."""
    rgb = image_rgb.astype(np.float32) / 255.0
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2Lab)
    features = []
    ring_stats = []

    for ring in range(3):
        in_ring = geom["m_bool"] & (geom["f2_ring_map"] == ring)
        count = int(np.sum(in_ring))
        stats = {"ring": ring, "count": count}

        # Tính riêng từng kênh, giữ thứ tự μL, σL, μa, σa, μb, σb kể cả khi vành rỗng.
        for index, channel in enumerate(("L", "a", "b")):
            values = lab[:, :, index][in_ring]
            mean = float(np.mean(values)) if count else 0.0
            std = float(np.std(values, ddof=0)) if count else 0.0
            features.extend([mean, std])
            stats[f"mu_{channel}"] = mean
            stats[f"std_{channel}"] = std
        ring_stats.append(stats)

    return np.array(features, dtype=np.float32), {"ring_stats": ring_stats}


def _lbp_histogram(gray, flower, points, radius):
    """LBP uniform có P + 2 mã. Tính lân cận trên toàn ảnh rồi đếm riêng trong hoa."""
    codes = local_binary_pattern(gray, P=points, R=radius, method="uniform")
    counts, _ = np.histogram(codes[flower], bins=np.arange(points + 3))
    return _normalize_histogram(counts).astype(np.float32)


def extract_f3(image_rgb: np.ndarray, geom: dict, epsilon: float = 1e-12, gray=None):
    """F3 mô tả kết cấu ở hai bán kính bằng hai histogram LBP có 10 và 18 ô."""
    if gray is None:
        gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)
    flower = geom["m_bool"]
    hist8 = _lbp_histogram(gray, flower, points=8, radius=1)
    hist16 = _lbp_histogram(gray, flower, points=16, radius=2)
    return np.concatenate([hist8, hist16]), {"lbp8_hist": hist8, "lbp16_hist": hist16}


def _shape_scalars(geom, epsilon):
    """Độ tròn, độ đặc, tỷ lệ hai cạnh và tỷ lệ lấp đầy hình chữ nhật xoay."""
    area = geom["A"]
    perimeter = geom["perimeter"]
    long_side = geom["side_max"]
    short_side = geom["side_min"]

    circularity = 4.0 * np.pi * area / (perimeter * perimeter + epsilon)
    solidity = area / (geom["hull_area"] + epsilon)
    extent = area / (long_side * short_side + epsilon)
    return {
        "circularity": float(np.clip(circularity, 0.0, 1.0)),
        "solidity": float(np.clip(solidity, 0.0, 1.0)),
        "aspect_ratio": float(long_side / (short_side + epsilon)),
        "rotated_extent": float(np.clip(extent, 0.0, 1.0)),
    }


@lru_cache(maxsize=4)
def radial_sampling_grid(height, width):
    """Dùng chung lưới 128 tia, mỗi bước dọc tia dài 0,25 pixel."""
    angles = np.linspace(0.0, 2.0 * np.pi, 128, endpoint=False)
    steps = np.arange(0.0, np.hypot(width, height), 0.25)
    return steps, np.cos(angles)[:, None] * steps, np.sin(angles)[:, None] * steps


def _radial_spectrum(geom, epsilon):
    """Đo bán kính xa nhất còn thuộc hoa trên mỗi tia và lấy 12 thành phần Fourier."""
    flower = geom["m_bool"]
    height, width = flower.shape
    center_x, center_y = geom["centroid"]
    steps, offsets_x, offsets_y = radial_sampling_grid(height, width)
    x = np.round(center_x + offsets_x).astype(np.int32)
    y = np.round(center_y + offsets_y).astype(np.int32)

    valid = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    inside = np.zeros(valid.shape, dtype=bool)
    inside[valid] = flower[y[valid], x[valid]]
    radii = np.max(np.where(inside, steps[None, :], 0.0), axis=1)

    # Chia biên độ cho thành phần tần số 0 để giảm ảnh hưởng của kích thước hoa.
    coefficients = np.fft.fft(radii)
    dc = np.abs(coefficients[0])
    spectrum = np.zeros(12, dtype=np.float32)
    if dc > epsilon:
        spectrum[:] = np.abs(coefficients[1:13]) / dc
    return radii, spectrum


def _angular_pattern(gray, geom, epsilon):
    """IAP đo độ mạnh gradient theo 4 hướng tương đối trên từng vành bên trong."""
    gx = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3, borderType=cv2.BORDER_REFLECT_101)
    gy = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3, borderType=cv2.BORDER_REFLECT_101)
    magnitude = np.hypot(gx, gy)
    gradient_angle = np.mod(np.degrees(np.arctan2(gy, gx)), 180.0)

    center_x, center_y = geom["centroid"]
    y, x = np.indices(geom["dist_map"].shape)
    radial_angle = np.mod(np.degrees(np.arctan2(y - center_y, x - center_x)), 180.0)
    radial_angle[geom["dist_map"] < epsilon] = 0.0

    # Dịch nửa khoảng (22,5°) để chọn hướng gần nhất trong 0°, 45°, 90°, 135°.
    relative_angle = np.mod(gradient_angle - radial_angle, 180.0)
    bins = np.floor(np.mod(relative_angle + 22.5, 180.0) / 45.0).astype(np.int32)
    bins = np.clip(bins, 0, 3)

    pattern = np.zeros((4, 4), dtype=np.float32)
    for ring in range(4):
        in_ring = geom["m_int_bool"] & (geom["iap_ring_map"] == ring)
        if not np.any(in_ring):
            continue
        strengths = magnitude[in_ring]
        directions = bins[in_ring]
        for direction in range(4):
            pattern[ring, direction] = np.sum(strengths[directions == direction])
        pattern[ring] /= float(np.sum(pattern[ring])) + epsilon
    return pattern


def _edge_profile(gray, geom, epsilon):
    """IEP gồm mật độ biên Canny ở 5 vành, độ dốc và hệ số biến thiên."""
    blurred = cv2.GaussianBlur(gray, (5, 5), sigmaX=1.0)
    edges = cv2.Canny(blurred, 50, 150, apertureSize=3, L2gradient=True)
    densities = np.zeros(5, dtype=np.float32)
    for ring in range(5):
        in_ring = geom["m_int_bool"] & (geom["iep_ring_map"] == ring)
        area = float(np.sum(in_ring))
        if area > 0:
            edge_count = float(np.sum((edges > 0) & in_ring))
            densities[ring] = edge_count / (area + epsilon)

    # Hồi quy theo số thứ tự vành 1..5. Trung bình là 3, tổng bình phương độ lệch là 10.
    offsets = np.array([-2, -1, 0, 1, 2], dtype=np.float32)
    slope = float(np.sum(offsets * densities) / 10.0)
    mean = float(np.mean(densities))
    std = float(np.std(densities, ddof=0))
    return densities, slope, std / (mean + epsilon)


def extract_f4(image_rgb: np.ndarray, geom: dict, epsilon: float = 1e-12, gray=None):
    """F4 ghép 4 chỉ số hình dạng, 12 hệ số phổ, 16 giá trị IAP và 7 giá trị IEP."""
    if gray is None:
        gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)

    scalars = _shape_scalars(geom, epsilon)
    radii, spectrum = _radial_spectrum(geom, epsilon)
    pattern = _angular_pattern(gray, geom, epsilon)
    densities, slope, variation = _edge_profile(gray, geom, epsilon)

    vector = np.concatenate([
        np.array(list(scalars.values()), dtype=np.float32),
        spectrum,
        pattern.ravel(),
        densities,
        np.array([slope, variation], dtype=np.float32),
    ])
    return vector, {
        "scalars": scalars,
        "r_signal": radii,
        "radial_spectrum": spectrum,
        "iap_matrix": pattern,
        "d_vals": densities,
        "s_edge": slope,
        "cv_edge": variation,
    }


def extract_all_features(image_rgb: np.ndarray, mask_binary: np.ndarray, epsilon: float = 1e-12):
    """Trích vector thô từ RGB và mặt nạ cùng kích thước, trước khi chuẩn hóa Z-score."""
    if image_rgb.dtype != np.uint8 or image_rgb.ndim != 3 or image_rgb.shape[2] != 3:
        raise ValueError("Features require a uint8 RGB image.")
    if image_rgb.shape[:2] != mask_binary.shape:
        raise ValueError("Image and mask must share the same coordinate system and shape.")

    geom = compute_geometry(mask_binary, epsilon=epsilon)
    # Khi gọi trực tiếp, màu ẩn dưới nền có thể ảnh hưởng LBP, Sobel và Canny ở mép hoa.
    flower = geom["m_bool"]
    if np.any(image_rgb[~flower]):
        image_rgb = np.where(flower[:, :, None], image_rgb, 0)
    gray = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2GRAY)

    f1, color = extract_f1(image_rgb, geom, epsilon=epsilon)
    f2, ring_color = extract_f2(image_rgb, geom, epsilon=epsilon)
    f3, texture = extract_f3(image_rgb, geom, epsilon=epsilon, gray=gray)
    f4, shape = extract_f4(image_rgb, geom, epsilon=epsilon, gray=gray)

    vector = np.concatenate([f1, f2, f3, f4]).astype(np.float32)
    validate_features(vector)
    return vector, {
        "geometry": geom,
        "f1": color,
        "f2": ring_color,
        "f3": texture,
        "f4": shape,
        "raw_vector": vector,
    }
