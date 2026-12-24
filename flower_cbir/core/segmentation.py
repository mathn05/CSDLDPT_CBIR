"""Làm sạch mặt nạ và tạo ảnh tách nền từ RGB."""

import cv2
import numpy as np


def clean_mask(mask_binary):
    """Giữ thành phần liên thông 8 hướng lớn nhất, trả về uint8 với nền 0 và hoa 255."""
    mask = np.asarray(mask_binary)
    if mask.ndim != 2 or mask.size == 0 or not np.isfinite(mask).all():
        raise ValueError("Mask must be a finite nonempty 2D array.")
    if not set(np.unique(mask)).issubset({0, 1, 255}):
        raise ValueError("Mask must be binary (0/1 or 0/255).")

    binary = (mask > 0).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    if count <= 1:
        raise ValueError("Mask has no foreground. Check the input image.")

    # OpenCV dành nhãn 0 cho nền. Sau khi bỏ hàng đó, cần cộng 1 để lấy đúng nhãn.
    areas = stats[1:, cv2.CC_STAT_AREA]
    largest_label = 1 + int(np.argmax(areas))
    return np.where(labels == largest_label, 255, 0).astype(np.uint8)


def create_mask_overlay(image_rgb: np.ndarray, mask_binary: np.ndarray) -> np.ndarray:
    """Làm tối nền và vẽ đường bao xanh để kiểm tra kết quả phân đoạn."""
    background = (image_rgb * 0.3).astype(np.uint8)
    overlay = np.where(mask_binary[:, :, None] > 0, image_rgb, background)
    contours, _ = cv2.findContours(mask_binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(overlay, contours, -1, (0, 255, 0), 2)
    return overlay


def make_cutout(rgb, mask):
    """Ghép mặt nạ đã làm sạch vào kênh alpha và đặt mọi pixel nền về (0, 0, 0, 0)."""
    if rgb.dtype != np.uint8 or rgb.shape != (*mask.shape, 3):
        raise ValueError("Expected an RGB uint8 image aligned with its mask.")
    if mask.dtype != np.uint8 or not np.all((mask == 0) | (mask == 255)):
        raise ValueError("Expected a uint8 mask with values 0 and 255.")
    if not mask.any() or mask.all():
        raise ValueError("Mask must contain both flower and background.")

    rgba = np.dstack((rgb, mask))
    rgba[mask == 0] = 0
    return rgba
