"""Tính các đại lượng hình học dùng chung cho màu theo vành (F2) và hình dạng (F4)."""

import cv2
import numpy as np

from flower_cbir.core.segmentation import clean_mask
from flower_cbir.settings import load_config


def _interior_mask(mask):
    """Co vùng hoa một lần bằng phần tử elip 5×5 để loại biên ngoài khi tính IAP và IEP."""
    config = load_config()["geometry"]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, tuple(config["b5_kernel_size"]))
    interior = cv2.erode(
        mask, kernel, iterations=config["erode_iterations"],
        borderType=cv2.BORDER_CONSTANT, borderValue=0,
    )
    if not interior.any():
        raise ValueError("Mask is too thin: erosion removes all foreground.")
    return interior


def _ring_map(rho, count):
    """Đánh số vành từ 0. Điểm có bán kính chuẩn hóa ≥ 1 thuộc vành cuối."""
    indices = np.floor(count * rho).astype(np.int32)
    return np.clip(indices, 0, count - 1)


def _contour_geometry(mask):
    """Lấy đường bao ngoài, bao lồi và hình chữ nhật xoay có diện tích nhỏ nhất."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        raise ValueError("No external contour found in mask.")

    contour = max(contours, key=cv2.contourArea)
    hull = cv2.convexHull(contour)
    rectangle = cv2.minAreaRect(contour)
    width, height = rectangle[1]
    return {
        "main_contour": contour,
        "perimeter": float(cv2.arcLength(contour, True)),
        "hull": hull,
        "hull_area": float(cv2.contourArea(hull)),
        "min_rect": rectangle,
        "side_max": max(width, height),
        "side_min": min(width, height),
    }


def compute_geometry(mask_binary: np.ndarray, epsilon: float = 1e-12) -> dict:
    """Tính trọng tâm trên toàn hoa, nhưng lấy bán kính lớn nhất trên vùng đã co."""
    mask = clean_mask(mask_binary)
    flower = mask > 127
    interior_mask = _interior_mask(mask)
    interior = interior_mask > 127

    # clean_mask đã loại trường hợp không có điểm ảnh hoa nên m00 luôn dương.
    moments = cv2.moments(mask)
    center_x = moments["m10"] / moments["m00"]
    center_y = moments["m01"] / moments["m00"]

    height, width = mask.shape
    y, x = np.ogrid[:height, :width]
    distance = np.hypot(x - center_x, y - center_y)
    radius = float(np.max(distance[interior]))
    if radius <= epsilon:
        radius = 1.0
    rho = distance / radius

    # Các bản đồ phủ toàn ảnh. F2 dùng mặt nạ hoa, IAP và IEP dùng phần bên trong.
    return {
        "A": float(np.sum(flower)),
        "A_int": float(np.sum(interior)),
        "centroid": (center_x, center_y),
        "r_max": radius,
        "m_bool": flower,
        "m_int_bool": interior,
        "m_int_binary": interior_mask,
        "dist_map": distance,
        "rho_map": rho,
        "f2_ring_map": _ring_map(rho, 3),
        "iap_ring_map": _ring_map(rho, 4),
        "iep_ring_map": _ring_map(rho, 5),
        **_contour_geometry(mask),
    }
