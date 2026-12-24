"""Chuẩn hóa có chọn lọc để giữ nguyên các histogram xác suất của F1 và F3."""

import numpy as np

from flower_cbir.core.schema import F2, F4, FEATURE_DIM


class SelectiveNormalizer:
    """Học tham số Z-score trên kho ảnh và dùng lại cho mọi ảnh truy vấn."""

    def __init__(self, mean: np.ndarray = None, std: np.ndarray = None, epsilon: float = 1e-12):
        self.epsilon = epsilon
        if mean is not None and std is not None:
            self.mean = np.array(mean, dtype=np.float32)
            self.std = np.array(std, dtype=np.float32)
        else:
            self.mean = np.zeros(FEATURE_DIM, dtype=np.float32)
            self.std = np.ones(FEATURE_DIM, dtype=np.float32)

    def fit(self, raw_features_matrix: np.ndarray):
        """Mỗi hàng là một ảnh. Tính trung bình và độ lệch chuẩn tổng thể theo cột."""
        matrix = np.asarray(raw_features_matrix)
        if matrix.ndim != 2 or len(matrix) == 0 or not np.isfinite(matrix).all():
            raise ValueError("Normalization requires a nonempty finite feature matrix.")
        if matrix.shape[1] != FEATURE_DIM:
            raise ValueError(f"Expected 163 dimensions, got {matrix.shape[1]}")

        # Tính bằng float64 trước khi lưu tham số dưới dạng float32.
        mean = np.mean(matrix, axis=0, dtype=np.float64)
        std = np.std(matrix, axis=0, ddof=0, dtype=np.float64)

        # F1 và F3 giữ nguyên vì (x - 0) / 1 = x. Chỉ thay tham số của F2 và F4.
        self.mean = np.zeros(FEATURE_DIM, dtype=np.float32)
        self.std = np.ones(FEATURE_DIM, dtype=np.float32)
        for group in (F2, F4):
            self.mean[group] = mean[group]
            # Với cột gần như hằng, chỉ trừ trung bình để tránh chia cho 0.
            self.std[group] = np.where(std[group] <= self.epsilon, 1.0, std[group])
        return self

    def transform(self, vector_or_matrix: np.ndarray) -> np.ndarray:
        """Áp dụng cùng công thức cho một vector (163,) hoặc cả ma trận (N, 163)."""
        values = np.asarray(vector_or_matrix)
        if values.ndim not in (1, 2) or values.shape[-1] != FEATURE_DIM or not np.isfinite(values).all():
            raise ValueError("Expected finite 163D vectors.")
        if (
            self.mean.shape != (FEATURE_DIM,)
            or self.std.shape != (FEATURE_DIM,)
            or not np.isfinite(self.mean).all()
            or not np.isfinite(self.std).all()
            or np.any(self.std <= 0)
        ):
            raise ValueError("Invalid normalization parameters.")
        return ((values - self.mean) / self.std).astype(np.float32)

    def to_dict(self) -> dict:
        return {
            "mean": self.mean.tolist(),
            "std": self.std.tolist(),
            "dims": FEATURE_DIM,
            "epsilon": self.epsilon,
        }

    @classmethod
    def from_dict(cls, data: dict):
        return cls(
            mean=np.array(data["mean"]),
            std=np.array(data["std"]),
            epsilon=data.get("epsilon", 1e-12),
        )
