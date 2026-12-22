"""Inspect a query, its segmentation, and the features behind the top five matches."""
import hashlib
import io
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from PIL import Image
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flower_cbir.core.schema import FEATURE_NAMES, GROUP_LENGTHS, GROUP_SLICES
from flower_cbir.services.database import FlowerDatabase
from flower_cbir.services.search import FlowerSearchEngine
from flower_cbir.settings import default_weights, validate_weights


GROUPS = ("F1 · Màu HSV", "F2 · Màu Lab theo vành", "F3 · Kết cấu LBP", "F4 · Hình dạng và cấu trúc")
RINGS = ("Trong", "Giữa", "Ngoài")


@st.cache_resource
def database():
    return FlowerDatabase()


@st.cache_resource(max_entries=1)
def load_engine(version_id):
    return FlowerSearchEngine(database().load_index())


def show_cutout(column, record, caption):
    # Serve the PNG itself. Never flatten transparency or substitute an RGB source.
    path = Path(record["image_path"])
    with Image.open(path) as image:
        if image.mode != "RGBA" or image.format != "PNG":
            raise ValueError(f"{path.name} chưa phải ảnh PNG tách nền. Hãy kiểm tra lại kho ảnh.")
    column.image(str(path), caption=caption, output_format="PNG", width="stretch")


def show_gallery(engine):
    records = sorted(engine.metadata, key=lambda row: row["filename"])
    if any(row.get("identification_confidence") == "uncertain" for row in records):
        if st.checkbox("Chỉ xem ảnh cần xác minh nhãn"):
            records = [row for row in records if row.get("identification_confidence") == "uncertain"]
    groups = list(dict.fromkeys(row["label_name"] for row in records if row.get("label_name")))
    if groups:
        selected = st.selectbox("Lọc theo tên hoa", ["Tất cả"] + groups)
        if selected != "Tất cả":
            records = [row for row in records if row.get("label_name") == selected]
    per_page = 10
    pages = (len(records) + per_page - 1) // per_page
    title, control = st.columns([4, 1], vertical_alignment="center")
    title.subheader("Kho ảnh đã tách nền")
    page = control.number_input(f"Trang · tổng {pages}", min_value=1, max_value=pages, step=1)
    start = (page - 1) * per_page
    items = records[start:start + per_page]
    title.caption(f"Ảnh {start + 1}–{start + len(items)} trong {len(records):,} ảnh".replace(",", "."))
    for i in range(0, len(items), 5):
        for column, row in zip(st.columns(5), items[i:i + 5]):
            show_cutout(column, row, row["filename"])
            if row.get("label_name"):
                status = {"uncertain": " · Cần xác minh", "likely": " · Dự đoán"}.get(
                    row.get("identification_confidence"), "")
                column.caption(f"{row['label_name']} · {row['taxon']}{status}")
                if row.get("label_note"):
                    with column.expander("Xem nhãn"):
                        if row.get("previous_filename"):
                            st.write(f"Tên cũ: {row['previous_filename']}")
                        st.write(row["label_note"])
                        if row.get("source_page"):
                            st.caption(row["attribution"])
                            st.link_button("Nguồn ảnh", row["source_page"])


def show_segmentation(query, source):
    mask, seg = query["mask_binary"], query["segmentation"]
    method = {
        "final_segmentation_v2": "Mask đã lưu trong kho",
        "png_alpha": "Kênh alpha của ảnh tải lên",
        "replacement_ce049a3": "Mask đi kèm ảnh thay thế",
        "manual_review": "Mask đã chỉnh thủ công",
        "color_refined": "Mask đã tinh chỉnh theo màu",
        "deeplabv3plus_v2_postprocessed": "Mask DeepLabV3+ đã hậu xử lý",
        "deeplabv3plus_v2": "DeepLabV3+ dự đoán trên ảnh truy vấn",
    }.get(seg["method"], seg["method"])
    if "filename" in seg:
        method += f" · Trùng với {seg['filename']}"
    st.subheader("Ảnh truy vấn")
    original, binary, cutout = st.columns(3)
    # Preserve the uploaded alpha in the input preview, even if the file contains hidden RGB.
    with Image.open(io.BytesIO(source)) as image:
        original.image(image.convert("RGBA"), caption="Ảnh gốc tải lên", output_format="PNG", width=264)
    binary.image(mask, caption="Mask · trắng là hoa, đen là nền", output_format="PNG", width=264)
    cutout.image(query["cutout_rgba"], caption="Ảnh tách nền dùng để truy vấn", output_format="PNG", width=264)
    pixels = int(np.count_nonzero(mask))
    st.caption(f"{method} · Vùng hoa chiếm {pixels / mask.size:.1%} ảnh ({pixels:,} pixel) · 384 × 384 px")


def show_results(result):
    rows = result["results"]
    st.subheader("5 ảnh gần nhất")
    for col, row in zip(st.columns(len(rows)), rows):
        show_cutout(col, row, f"#{row['rank']} · {row['filename']}")
        col.markdown(f"**{row['similarity']:.2%}** tương đồng")
        col.caption(f"Khoảng cách {row['distance']:.5f}")


def show_distances(result):
    rows = result["results"]
    weights = result["weights"]
    st.markdown("**Khoảng cách theo từng nhóm đặc trưng**")
    formula = " + ".join(f"{w:.4f} × D{i}" for i, w in enumerate(weights, 1))
    st.caption(f"D = {formula}. Xếp theo D tăng dần. Độ tương đồng S = 1 − D.")
    table = pd.DataFrame([{
        "Hạng": row["rank"], "Ảnh": row["filename"], "D1 · HSV": row["D1"],
        "D2 · Lab": row["D2"], "D3 · LBP": row["D3"], "D4 · Hình dạng": row["D4"],
        "D tổng": row["distance"], "S": row["similarity"],
    } for row in rows])
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption("D1 và D3 dùng khoảng cách Hellinger. D2 và từng phần của D4 dùng RMS chuyển đổi theo r / (1 + r).")
    st.markdown("**Mỗi nhóm đóng góp bao nhiêu vào D?**")
    parts = pd.DataFrame([[r["contributions"][f"w{i}_D{i}"] for i in range(1, 5)] for r in rows],
                         index=[r["filename"] for r in rows], columns=GROUPS)
    st.bar_chart(parts, horizontal=True, stack=True, height=240, x_label="Khoảng cách sau khi nhân trọng số")
    with st.expander("Bốn thành phần của D4"):
        st.caption("D4 là trung bình cộng của bốn khoảng cách dưới đây.")
        st.dataframe(pd.DataFrame([{"Ảnh": r["filename"], **r["f4_details"]} for r in rows]).rename(
            columns={"scalars": "Hình học", "fourier": "Phổ bán kính", "iap": "Hướng gradient", "iep": "Cạnh trong"}),
            hide_index=True, width="stretch")


def show_features(query):
    explanation = query["explanation"]
    geom = explanation["geometry"]
    raw = query["raw_vector"]
    tabs = st.tabs([f"{name} ({size})" for name, size in zip(GROUPS, GROUP_LENGTHS)])
    with tabs[0]:
        st.caption("78 chiều gồm 72 ô sắc độ và độ bão hòa (H × S), cùng 6 mức sáng (V). Mỗi histogram có tổng bằng 1.")
        hs, value = st.columns([2, 1])
        hs.markdown("**Sắc độ theo 6 mức bão hòa**")
        bins = pd.DataFrame(explanation["f1"]["hs_2d"], index=[f"{i * 30:03d}°" for i in range(12)],
                            columns=[f"S{i + 1}" for i in range(6)])
        hs.bar_chart(bins, stack=True, x_label="Góc bắt đầu của khoảng H", y_label="Tần suất", height=270)
        value.markdown("**Độ sáng từ tối đến sáng**")
        value.bar_chart(pd.Series(raw[72:78], index=range(1, 7), name="Tần suất"), height=270)
        with st.expander("Xem đủ 72 giá trị H × S"):
            st.dataframe(bins, width="stretch")
    with tabs[1]:
        st.caption("Ba vành tính từ tâm hoa. Mỗi vành có trung bình μ và độ lệch chuẩn σ của ba kênh L*, a*, b*.")
        left, right = st.columns([1, 3])
        palette = np.array([[250, 209, 99], [71, 175, 155], [99, 118, 213]], dtype=np.uint8)
        rings = np.dstack((palette[geom["f2_ring_map"]], query["mask_binary"]))
        left.image(rings, caption="Vàng · trong / Xanh lục · giữa / Xanh lam · ngoài", output_format="PNG")
        stats = pd.DataFrame(explanation["f2"]["ring_stats"])
        stats["ring"] = stats["ring"].map(dict(enumerate(RINGS)))
        stats.columns = ["Vành", "Pixel", "μ L*", "σ L*", "μ a*", "σ a*", "μ b*", "σ b*"]
        right.dataframe(stats, hide_index=True, width="stretch")
    with tabs[2]:
        st.caption("Mẫu nhị phân cục bộ (LBP) mô tả kết cấu tại các pixel thuộc vùng hoa. Mỗi biểu đồ có tổng tần suất bằng 1.")
        for col, part, label in zip(st.columns(2), (slice(96, 106), slice(106, 124)),
                                    ("8 điểm · bán kính 1 px · 10 ô", "16 điểm · bán kính 2 px · 18 ô")):
            col.markdown(f"**{label}**")
            col.bar_chart(pd.Series(raw[part], name="Tần suất"), x_label="Mã LBP", height=250)
    with tabs[3]:
        shape = explanation["f4"]
        st.caption("39 chiều gồm 4 chỉ số hình học, 12 hệ số phổ bán kính, 16 giá trị hướng gradient và 7 giá trị cạnh trong.")
        left, center, right = st.columns([1, 1.4, 2])
        left.image(geom["m_int_binary"], caption="Vùng đo cấu trúc sau co biên 5 × 5", output_format="PNG")
        center.markdown("**Hình học đường bao**")
        center.dataframe(pd.Series(shape["scalars"], name="Giá trị").rename(index={
            "circularity": "Độ tròn", "solidity": "Độ đặc",
            "aspect_ratio": "Tỷ lệ dài / rộng", "rotated_extent": "Tỷ lệ lấp đầy"}))
        right.markdown("**Phổ bán kính**")
        right.bar_chart(pd.Series(shape["radial_spectrum"], index=range(1, 13), name="Biên độ"), height=190)
        angles, edges = st.columns(2)
        angles.markdown("**Hướng gradient tương đối (IAP)**")
        angles.dataframe(pd.DataFrame(shape["iap_matrix"], index=[f"Vành {i}" for i in range(1, 5)],
                                      columns=["0°", "45°", "90°", "135°"]))
        edges.markdown("**Mật độ cạnh theo 5 vành (IEP)**")
        edges.bar_chart(pd.Series(shape["d_vals"], index=range(1, 6), name="Mật độ cạnh"), height=190)
        edges.caption(f"Độ dốc {shape['s_edge']:.5f} · Hệ số biến thiên {shape['cv_edge']:.5f}")


def show_normalization(query, normalizer):
    st.caption("F1 và F3 giữ nguyên tần suất. F2 và F4 dùng (giá trị thô − μ) / σ của kho ảnh. Khi σ gần 0, hệ số chia là 1.")
    table = pd.DataFrame({
        "Nhóm": [name.split(" · ")[0] for name, part in zip(GROUPS, GROUP_SLICES) for _ in FEATURE_NAMES[part]],
        "Đặc trưng": FEATURE_NAMES, "Giá trị thô": query["raw_vector"],
        "μ áp dụng": normalizer.mean, "σ áp dụng": normalizer.std,
        "Sau chuẩn hóa": query["norm_vector"],
    })
    group = st.selectbox("Xem các chiều đặc trưng", ["Tất cả", "F1", "F2", "F3", "F4"])
    st.dataframe(table if group == "Tất cả" else table[table["Nhóm"] == group], hide_index=True, width="stretch")


def main():
    st.set_page_config(page_title="Truy vấn ảnh hoa", layout="wide")
    st.title("Truy vấn ảnh hoa theo nội dung")
    try:
        db = database()
        engine = load_engine(db.active_version())
    except Exception as exc:
        st.error(str(exc))
        return
    with st.sidebar:
        st.header("Trọng số khoảng cách")
        values = [st.slider(name, 0.0, 1.0, value=w, step=0.05)
                  for name, w in zip(GROUPS, default_weights())]
        if not any(values):
            st.warning("Chọn ít nhất một trọng số lớn hơn 0.")
            return
        weights = validate_weights(values)
        st.caption("Trọng số sau chuẩn hóa")
        st.write(" · ".join(f"F{i} {w:.1%}" for i, w in enumerate(weights, 1)))

    upload = st.file_uploader("Chọn ảnh truy vấn 384 × 384 px", type=["png", "jpg", "jpeg", "webp"])
    if upload is None:
        st.session_state.pop("identity", None)
        st.session_state.pop("result", None)
        try:
            show_gallery(engine)
        except (ValueError, OSError) as exc:
            st.error(str(exc))
        return
    source, filename = upload.getvalue(), upload.name
    identity = (engine.version_id, hashlib.sha256(source).hexdigest())
    if st.session_state.get("identity") != identity:
        st.session_state.pop("result", None)
    try:
        if st.button("Truy vấn", type="primary"):
            with st.spinner("Đang trích đặc trưng và xếp hạng…"):
                result = engine.search(source, weights=weights)
                st.session_state.update(identity=identity, result=result)
                info = result["query_info"]
                db.log_retrieval(filename, info["norm_vector"], result["results"], result["weights"],
                                 result["timings"]["total_backend_ms"], engine.version_id,
                                 {"segmentation": info["segmentation"]}, source)
        result = st.session_state.get("result")
        if result is None:
            return
        if not np.allclose(result["weights"], weights):
            result = engine.rerank(result, weights)
            st.session_state.result = result
        show_segmentation(result["query_info"], source)
        show_results(result)
        st.divider()
        st.subheader("Các bước tính kết quả")
        features, normalization, distances = st.tabs(
            ["1 · Trích 163 đặc trưng", "2 · Chuẩn hóa vector", "3 · Tính khoảng cách và xếp hạng"])
        with features:
            show_features(result["query_info"])
        with normalization:
            show_normalization(result["query_info"], engine.normalizer)
        with distances:
            show_distances(result)
    except (ValueError, OSError, RuntimeError) as exc:
        st.error(str(exc))


if __name__ == "__main__":
    main()
