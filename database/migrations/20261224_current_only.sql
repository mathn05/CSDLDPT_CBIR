-- Chỉ chạy qua main.py --index --migrate sau khi sao lưu.
-- Các lệnh này cùng giao dịch với việc tạo lại hai bảng, nạp và đọc kiểm tra.
-- Không dùng CASCADE. Nếu đối tượng ngoài dự án phụ thuộc vào bảng cũ, dừng và hoàn tác.
LOCK TABLE flower_images, flower_features, feature_normalization, normalized_features,
           cbir_index_versions, cbir_index_entries, retrieval_history IN ACCESS EXCLUSIVE MODE;

CREATE TEMP TABLE previous_ids ON COMMIT DROP AS
SELECT e.image_id, e.metadata->>'source_pixel_sha256' AS source_pixel_sha256
FROM cbir_index_entries e JOIN cbir_index_versions v USING (version_id)
WHERE v.active;

DROP VIEW IF EXISTS flower_dataset;
DROP TABLE retrieval_history, cbir_index_entries, normalized_features, cbir_index_versions,
           feature_normalization, flower_features, flower_images;
