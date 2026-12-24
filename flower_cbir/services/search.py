"""Truy vấn ảnh hoa bằng cách so sánh vector với toàn bộ kho trong bộ nhớ."""

import hashlib
import time
from contextlib import closing

import numpy as np
from PIL import Image

from flower_cbir.core.contract import file_sha256, verify_contract
from flower_cbir.core.distance import compute_overall_distance
from flower_cbir.core.pipeline import extract_image
from flower_cbir.core.preprocess import decode_image
from flower_cbir.core.schema import FEATURE_DIM
from flower_cbir.settings import default_weights, validate_weights


def _read_gallery_mask(record):
    """Chỉ đọc mặt nạ đã duyệt nếu tệp vẫn khớp với phiên bản chỉ mục."""
    if file_sha256(record["mask_path"]) != record["mask_sha256"]:
        raise ValueError("Gallery mask changed. Rebuild the index.")
    with Image.open(record["mask_path"]) as image:
        return np.asarray(image.convert("L"))


def _result_row(meta, rank, index, distances, similarities, details, weights):
    """Gắn điểm số của một hàng trong ma trận với ảnh và hạng tương ứng."""
    parts = {key: float(details[key][index]) for key in ("D1", "D2", "D3", "D4")}
    contributions = {
        f"w{i}_D{i}": weight * parts[f"D{i}"]
        for i, weight in enumerate(weights, 1)
    }
    f4_details = {
        key: float(details[f"d4_{key}"][index])
        for key in ("scalars", "fourier", "iap", "iep")
    }
    return {
        "rank": rank,
        "image_id": meta["image_id"],
        "filename": meta["filename"],
        "image_path": meta.get("image_path"),
        "mask_path": meta.get("mask_path"),
        "distance": float(distances[index]),
        "similarity": float(similarities[index]),
        **parts,
        "contributions": contributions,
        "f4_details": f4_details,
    }


class FlowerSearchEngine:
    """Tìm tối đa 5 ảnh gần nhất theo khoảng cách có trọng số của F1–F4."""

    TOP_K = 5

    def __init__(self, index_data: dict = None):
        if index_data is None:
            from flower_cbir.services.database import FlowerDatabase

            with closing(FlowerDatabase()) as database:
                index_data = database.load_index()

        self.metadata = index_data["metadata"]
        self.raw_matrix = index_data["raw_features"]
        self.normalized_matrix = index_data["normalized_features"]
        self.normalizer = index_data["normalizer"]
        self.num_images = len(self.metadata)
        self.version_id = index_data.get("version_id", "unversioned")
        self.contract = index_data.get("contract")
        self.manifest = index_data.get("manifest", {})
        self._validate_index()

        self.image_ids = np.array([item["image_id"] for item in self.metadata])
        # Nhận diện được cả RGB đã xóa nền lẫn RGB của ảnh gốc trước phân đoạn.
        self.pixel_lookup = {
            item["pixel_sha256"]: item for item in self.metadata if "pixel_sha256" in item
        }
        for item in self.metadata:
            if item.get("source_pixel_sha256"):
                self.pixel_lookup[item["source_pixel_sha256"]] = item

    def _validate_index(self):
        if self.contract is not None:
            verify_contract(self.contract)
        expected = (self.num_images, FEATURE_DIM)
        if (
            not self.num_images
            or self.raw_matrix.shape != expected
            or self.normalized_matrix.shape != expected
        ):
            raise ValueError("Index shape does not match metadata.")
        if not np.isfinite(self.raw_matrix).all() or not np.isfinite(self.normalized_matrix).all():
            raise ValueError("Index contains nonfinite values.")

    def match_source(self, image):
        """Tra cứu theo nội dung pixel RGB, độc lập với tên và định dạng tệp."""
        if image.shape != (384, 384, 3):
            return None
        digest = hashlib.sha256(image.tobytes()).hexdigest()
        return self.pixel_lookup.get(digest)

    def search_by_vector(self, query_norm_vector: np.ndarray, weights=None, exclude_filename: str = None):
        """Tính khoảng cách một lần cho cả kho, sau đó chọn các ảnh gần nhất."""
        started = time.perf_counter()
        weights = default_weights() if weights is None else validate_weights(weights)
        distances, similarities, details = compute_overall_distance(
            query_norm_vector, self.normalized_matrix, weights=weights
        )

        # lexsort dùng khóa cuối làm khóa chính. Nếu cùng khoảng cách, ưu tiên mã ảnh nhỏ.
        order = np.lexsort((self.image_ids, distances))
        results = []
        for index in order:
            meta = self.metadata[index]
            if exclude_filename and meta["filename"] == exclude_filename:
                continue

            rank = len(results) + 1
            results.append(_result_row(meta, rank, index, distances, similarities, details, weights))
            if rank == self.TOP_K:
                break

        return results, (time.perf_counter() - started) * 1000.0

    def _extract_query(self, rgb, alpha, record):
        """Chọn mặt nạ đã duyệt, alpha hoặc DeepLab và kiểm tra nguồn phân đoạn."""
        started = time.perf_counter()
        mask = _read_gallery_mask(record) if record is not None else None
        mask_read_ms = (time.perf_counter() - started) * 1000

        # Cùng RGB nhưng khác alpha nghĩa là người dùng đã chọn một vùng hoa khác.
        if record is not None and alpha is not None and not np.array_equal(alpha, mask):
            record = None

        if record is not None:
            foreground_rgb = np.where(mask[:, :, None] > 0, rgb, 0)
            if hashlib.sha256(foreground_rgb.tobytes()).hexdigest() != record["pixel_sha256"]:
                raise ValueError("Original RGB content does not match the indexed flower.")
            query = extract_image(rgb, supplied_mask=mask)
            query["segmentation"] = {"method": record["mask_provenance"], "filename": record["filename"]}
        elif alpha is not None:
            query = extract_image(rgb, supplied_mask=alpha)
            query["segmentation"] = {"method": "png_alpha"}
        else:
            query = extract_image(rgb, supplied_mask=None)
            if self.contract:
                runtime = self.manifest["model_runtime"]
                if any(query["segmentation"].get(key) != value for key, value in runtime.items()):
                    raise ValueError("Query model runtime differs from the indexed model.")

        query["timings"]["segmentation_ms"] += mask_read_ms
        return query

    def search(self, query_source, weights=None):
        """Đọc ảnh, trích đặc trưng, chuẩn hóa theo kho và tìm 5 ảnh gần nhất."""
        if self.contract is not None:
            verify_contract(self.contract)
        weights = default_weights() if weights is None else validate_weights(weights)
        total_start = time.perf_counter()
        rgb, alpha = decode_image(query_source)
        record = self.match_source(rgb)
        decode_ms = (time.perf_counter() - total_start) * 1000

        query_info = self._extract_query(rgb, alpha, record)
        timings = query_info.pop("timings")
        timings["decode_ms"] += decode_ms

        started = time.perf_counter()
        norm_vector = self.normalizer.transform(query_info["raw_vector"])
        timings["normalization_ms"] = (time.perf_counter() - started) * 1000.0
        query_info["norm_vector"] = norm_vector

        results, search_ms = self.search_by_vector(norm_vector, weights=weights)
        timings["search_ms"] = search_ms
        timings["total_backend_ms"] = (time.perf_counter() - total_start) * 1000.0
        return {
            "query_info": query_info,
            "results": results,
            "timings": timings,
            "version_id": self.version_id,
            "weights": list(weights),
            "reused_query_features": False,
        }

    def rerank(self, previous_result, weights=None):
        """Khi chỉ đổi trọng số, dùng lại vector đã chuẩn hóa của cùng phiên bản kho."""
        if self.contract is not None:
            verify_contract(self.contract)
        if previous_result.get("version_id") != self.version_id:
            raise ValueError("Query belongs to another index version. Run a new query.")

        weights = default_weights() if weights is None else validate_weights(weights)
        norm_vector = previous_result["query_info"]["norm_vector"]
        results, elapsed = self.search_by_vector(norm_vector, weights=weights)
        return {
            **previous_result,
            "results": results,
            "weights": list(weights),
            "timings": {
                "decode_ms": 0.0,
                "segmentation_ms": 0.0,
                "extraction_ms": 0.0,
                "normalization_ms": 0.0,
                "search_ms": elapsed,
                "total_backend_ms": elapsed,
            },
            "reused_query_features": True,
        }
