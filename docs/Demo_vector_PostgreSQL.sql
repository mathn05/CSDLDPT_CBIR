-- Chạy riêng từng SELECT hoặc WITH trong pgAdmin. Không thay đổi dữ liệu.

-- 1. Danh mục và số đo khớp nhau khi đủ 1.000 cặp và không thiếu đặc trưng.
SELECT count(*) AS so_anh, count(f.image_id) AS co_dac_trung,
       count(*) FILTER (WHERE f.image_id IS NULL) AS thieu_dac_trung,
       count(DISTINCT i.source_pixel_sha256) AS so_nguon_rgb
FROM flower_images i LEFT JOIN flower_features f USING (image_id);

-- 2. Khóa và ràng buộc. Khóa chính image_id trên bảng đặc trưng cũng là khóa ngoại.
SELECT conrelid::regclass AS bang, conname AS ten, pg_get_constraintdef(oid) AS dieu_kien
FROM pg_constraint WHERE conrelid IN ('flower_images'::regclass, 'flower_features'::regclass)
ORDER BY 1, 2;

-- 3. Ghép đúng 163 chiều. Phải xen kẽ từng cặp trung bình và độ lệch chuẩn Lab.
WITH vec AS (
    SELECT i.filename, f.hs_histogram || f.v_histogram ||
        ARRAY(SELECT v FROM generate_series(1,9) AS g(k)
              CROSS JOIN LATERAL (VALUES (1,f.lab_mean[k]),(2,f.lab_std[k])) AS t(ord,v)
              ORDER BY k,ord) ||
        f.lbp_histogram || ARRAY[f.circularity,f.solidity,f.aspect_ratio,f.rotated_extent] ||
        f.radial_spectrum || f.iap || f.iep AS x
    FROM flower_images i JOIN flower_features f USING(image_id)
    WHERE i.filename = 'mao_luong_007.png'
)
SELECT filename, j-1 AS python, j AS sql, cardinality(x) AS so_chieu,
       CASE WHEN j<=72 THEN 'F1 HS' WHEN j<=78 THEN 'F1 V'
            WHEN j<=96 THEN 'F2 Lab' WHEN j<=106 THEN 'F3 LBP8'
            WHEN j<=124 THEN 'F3 LBP16' WHEN j<=128 THEN 'F4 Hình học'
            WHEN j<=140 THEN 'F4 Fourier' WHEN j<=156 THEN 'F4 IAP'
            ELSE 'F4 IEP' END AS nhom, x[j] AS gia_tri_tho
FROM vec CROSS JOIN LATERAL generate_subscripts(x,1) AS s(j) ORDER BY j;

-- 4. Một màu tập trung vào rất ít ô. Tần suất các ô còn lại bằng 0.
SELECT i.filename, j-1 AS python, (j-1)/6 AS khoang_h, (j-1)%6 AS khoang_s,
       f.hs_histogram[j] AS tan_suat, sum(f.hs_histogram[j]::float8) OVER () AS tong_hs
FROM flower_images i JOIN flower_features f USING(image_id)
CROSS JOIN LATERAL generate_subscripts(f.hs_histogram, 1) AS s(j)
WHERE i.filename='mao_luong_007.png' AND f.hs_histogram[j]>0 ORDER BY j;

-- 5. Độ tròn sau chuẩn hóa. Thống kê phải tính trên toàn kho trước khi lọc tên.
WITH kho AS (
    SELECT i.filename, f.circularity, avg(f.circularity::float8) OVER () AS mu,
           stddev_pop(f.circularity::float8) OVER () AS sigma
    FROM flower_images i JOIN flower_features f USING (image_id)
)
SELECT *, (circularity-mu)/CASE WHEN sigma<=1e-12 THEN 1 ELSE sigma END AS z
FROM kho WHERE filename='anh_thao_001.png';

-- 6. Tỷ lệ phần tử 0 và số ảnh có nguyên khối bằng 0 trong từng nhóm.
WITH nhom AS (
    SELECT image_id, g.ten, g.x
    FROM flower_features f CROSS JOIN LATERAL (VALUES
        ('F1',f.hs_histogram||f.v_histogram), ('F1 HS',f.hs_histogram),
        ('F2',f.lab_mean||f.lab_std), ('F3',f.lbp_histogram),
        ('F4',ARRAY[f.circularity,f.solidity,f.aspect_ratio,f.rotated_extent]||
              f.radial_spectrum||f.iap||f.iep), ('F4 IEP',f.iep)
    ) AS g(ten,x)
)
SELECT ten, count(*) AS so_o, count(*) FILTER (WHERE val=0) AS so_o_0,
       round(100.0*count(*) FILTER (WHERE val=0)/count(*),2) AS phan_tram_0,
       count(DISTINCT image_id) FILTER (WHERE 0=ALL(x)) AS so_anh_ca_khoi_0
FROM nhom CROSS JOIN LATERAL unnest(x) AS t(val) GROUP BY ten ORDER BY ten;
