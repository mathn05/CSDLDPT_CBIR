# Truy vấn ảnh hoa theo nội dung

Ứng dụng Streamlit tìm 5 ảnh gần nhất trong kho 1.000 ảnh hoa. Mỗi ảnh được mô tả bằng 163 giá trị về màu sắc, kết cấu và hình dạng. PostgreSQL lưu danh mục ảnh và đặc trưng thô trong [hai bảng](docs/Giai_thich_CSDL_CBIR.md). Python học tham số chuẩn hóa trên kho hiện hành khi nạp vào RAM và dùng NumPy để xếp hạng.

## Cài đặt trên Windows

Cần Git LFS, PostgreSQL, Python 3.12 cho ứng dụng và Python 3.14 cho tiến trình DeepLabV3+. Sau khi clone, mở PowerShell tại thư mục gốc của dự án và chạy

```powershell
git lfs install
git lfs pull
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
py -3.14 -m venv .venv-deeplab
.venv-deeplab\Scripts\python.exe -m pip install -r requirements-deeplab.txt
```

Tạo một database PostgreSQL trống. Sao chép `database/connection.example.json` thành `database/connection.local.json`, điền tên database, tài khoản, mật khẩu và cổng thực tế. Tệp cấu hình riêng được Git bỏ qua.

**Tự trích lại từ ảnh.** Lệnh đầu tự tạo [hai bảng](database/schema.sql) nếu kho trống, đọc lại 1.000 ảnh và thay bộ đặc trưng hiện tại.

```powershell
.venv\Scripts\python.exe main.py --index
.venv\Scripts\python.exe main.py --app
```

**Nạp nhanh trên máy mới.** Có thể chạy [schema.sql](database/schema.sql) rồi [flower_data.sql](database/flower_data.sql) trong cùng schema trống bằng pgAdmin, sau đó dùng `--app`. Tệp dữ liệu chỉ gồm hai bảng của kho hiện hành. Nếu môi trường trích rút, ảnh RGBA hoặc mã xử lý khác, chạy `--index` để đồng bộ. Dự án có sẵn trọng số DeepLabV3+ trong `flower_cbir/model/` và chạy suy luận trên CPU.

**Nâng cấp từ bảy bảng.** Sao lưu bằng pgAdmin (Backup, định dạng Custom) hoặc `pg_dump -Fc` và giữ các tệp ảnh. Sau đó chạy `.venv\Scripts\python.exe main.py --index --migrate`. Lệnh này bỏ các phiên bản cũ, bảng lịch sử và VIEW cũ trong cùng giao dịch với việc lập hai bảng và đọc kiểm tra. Mã ảnh được đối chiếu theo nội dung RGB gốc. Nếu có lỗi, PostgreSQL hoàn tác giao dịch. Không chạy riêng tệp trong `database/migrations/`. Trên kho hai bảng chỉ cần `--index` khi ảnh hoặc bộ trích thay đổi.

Xem [các câu truy vấn minh họa](docs/Demo_vector_PostgreSQL.sql). Dùng `.venv\Scripts\python.exe tools/export_gallery.py` để xuất lại dữ liệu SQL sau khi cập nhật. Lệnh `.venv\Scripts\python.exe tools/inspect_vectors.py` tạo trang `docs/Demo_163_chieu.html` cục bộ từ kho đã nạp.

## Thử truy vấn

Ảnh đầu vào cần có kích thước 384 × 384 pixel. Dùng ảnh trong kho để kiểm tra mask đã duyệt hoặc ảnh trong `examples/` để thử DeepLabV3+.

```powershell
.venv\Scripts\python.exe main.py --search "dataset/images/long_dom_xuan_001.png"
.venv\Scripts\python.exe main.py --search "examples/flower_07_huong_duong_2.png"
```

Khi chưa tải ảnh lên, giao diện hiển thị kho PNG đã tách nền, 10 ảnh mỗi trang. Sau khi chọn ảnh 384 × 384 và nhấn **Truy vấn**, hàng đầu hiển thị ảnh tải lên, mask và ảnh tách nền. Nếu tệp tải lên đã trong suốt thì ảnh gốc cũng hiển thị đúng độ trong suốt đó. Năm kết quả chỉ hiển thị PNG RGBA. Phần bên dưới trình bày đặc trưng F1–F4, vector trước và sau chuẩn hóa, khoảng cách và đóng góp của từng nhóm theo trọng số.

Ảnh RGB trùng khớp với ảnh nguồn hoặc ảnh trong kho được nhận diện bằng SHA-256 của pixel. Hệ thống kiểm tra lại màu vùng hoa trước khi dùng alpha của PNG trong kho. Với ảnh RGB mới hoặc ảnh có alpha hoàn toàn đục, DeepLabV3+ v2 phân đoạn trên RGB đầu vào. Ảnh có nền trong suốt dùng alpha, lấy ngưỡng 128 và giữ thành phần liên thông 8 hướng lớn nhất. Mask rỗng hoặc phủ kín toàn ảnh bị từ chối. Khi alpha khác mask trong kho, hệ thống xử lý như một truy vấn mới.

Sau khi xác định mask, hệ thống đặt cả ba kênh màu của pixel nền về 0. Alpha chỉ xác định vùng hoa. Bốn nhóm đặc trưng vẫn dùng RGB và mask. LBP, Sobel và Canny có thể thay đổi gần đường biên do màu lân cận đã thay đổi. Vì vậy phải tính lại vector và tham số chuẩn hóa của cả kho khi chuyển từ dữ liệu RGB cũ.

| Nhóm | Số chiều | Đặc trưng | Khoảng cách |
|---|---:|---|---|
| F1 | 78 | Histogram HSV | Hellinger |
| F2 | 18 | Màu Lab trên ba vành | RMS sau chuẩn hóa Z-score |
| F3 | 28 | Hai histogram LBP | Hellinger |
| F4 | 39 | Đường bao, phổ bán kính, hướng gradient và biên trong | Trung bình bốn khối RMS sau chuẩn hóa Z-score |

Mỗi khoảng cách RMS được đổi thành `r / (1 + r)`. Mặc định bốn nhóm có trọng số bằng nhau. Giao diện cho phép thay trọng số và xếp hạng lại mà không cần chạy lại DeepLab. Kết quả được sắp theo khoảng cách D tăng dần, sau đó theo mã ảnh. Điểm tương đồng là `1 − D`.

## Dữ liệu

Ứng dụng và bộ lập chỉ mục sử dụng `CBIR/dataset`. Ba thư mục dưới đây dùng Git LFS và có cùng 1.000 tên tệp. Chọn sắp xếp theo **Tên tăng dần** để xem 65 nhóm tên hoa. Ví dụ, `dong_tien_001.png` và `dong_tien_002.png` nằm cạnh nhau. Số thứ tự bắt đầu từ 001 trong từng nhóm và không phải mã ảnh trong PostgreSQL.

Các ảnh giữ lại có thứ tự ban đầu theo độ giống nhau bằng phân cụm phân cấp liên kết trung bình và tối ưu thứ tự lá. Trọng số F1–F4 lần lượt là 35%, 35%, 8% và 22% để ưu tiên màu và hình dáng. Các ảnh thay thế giữ vị trí theo tên trong nhóm. Thứ tự này chỉ dùng khi đặt tên. Trọng số truy vấn mặc định vẫn là 25% mỗi nhóm. Trên giao diện, dùng **Lọc theo tên hoa**, **Chỉ xem ảnh cần xác minh nhãn** và **Xem nhãn** để kiểm tra ảnh, tên cũ và căn cứ nhận diện.

| Thư mục | Nội dung |
|---|---|
| `dataset/originals/` | PNG RGB 384 × 384 trước phân đoạn, dùng để kiểm định và hiệu chỉnh |
| `dataset/images/` | PNG RGBA 384 × 384 chính thức để hiển thị và trích đặc trưng. Nền là (0, 0, 0, 0) |
| `dataset/masks/` | Bản mặt nạ một kênh dùng khi đối chiếu hoặc chỉnh dữ liệu, tùy chọn lúc chạy |

PostgreSQL lưu tên PNG, mã nhận diện nguồn, 12 thuộc tính thô và mã kiểm tra trích rút. Thư mục ảnh lấy từ cấu hình. Khi lập chỉ mục, hệ thống kiểm tra ảnh RGB gốc, vùng hoa theo alpha và nền đã xóa. Khi tìm, mặt nạ được lấy từ alpha của PNG trong kho, không cần đọc thêm PNG ở `masks/`.

### Siêu dữ liệu

`dataset/metadata.json` là tệp mô tả chung của CBIR và DeepLab. Mục `images` có đúng một bản ghi cho mỗi tên tệp hiện hành. Khi lập chỉ mục, hệ thống kiểm tra tên ảnh, nguồn, nhãn và mã băm. Nhãn và thông tin quyền sử dụng được đọc từ tệp, không nhân bản vào PostgreSQL. Khi thiếu tệp này vẫn có thể tìm trong kho đã nạp theo nội dung, nhưng không có thông tin nhãn. Khi lập lại kho cần tệp này để kiểm tra nguồn.

| Trường | Ý nghĩa |
|---|---|
| `previous_filename` | Tên đánh số trước khi phân nhóm, dùng để đối chiếu lịch sử. Khi có thay ảnh, kiểm tra thêm mã băm RGB |
| `replaces_source_sha256` | Mã băm RGB của ảnh bị thay, kể cả khi đổi tên nhóm |
| `original_filename` | Tên nguồn hoặc mã nội bộ khi chưa xác minh được tên gốc |
| `source_group` | Nhóm xuất xứ để phân biệt các mã tệp trùng số |
| `label`, `label_name`, `taxon` | Mã tra cứu, tên Việt và tên phân loại tham chiếu. Một chi có thể gồm nhiều loài |
| `label_provenance` | `oxford_image_match` khi khớp ảnh, `Oxford_imagelabels.mat` khi nhập trực tiếp, `iNaturalist_observation` khi dùng nhãn quan sát, `visual_review` khi nhận diện từ hình |
| `oxford_id`, `oxford_category` | Số ảnh nguồn và tên lớp nguyên bản của Oxford |
| `match_inliers`, `match_correlation` | Số điểm SIFT khớp hình học và tương quan mức xám sau căn chỉnh |
| `confidence`, `label_note` | Mức bằng chứng và ghi chú nhận diện. `source` chỉ xác nhận lớp ảnh nguồn |
| `identification_confidence` | Mức tin cậy của tên hoa sau rà soát, tách riêng với độ tin cậy của nguồn |
| `model_suggestions` | Gợi ý tham khảo cho các ảnh nhận diện từ hình. Không dùng làm đáp án chấm CBIR |
| `gbif_usage_key` | Mã tên tra được trên GBIF nếu có. Không xác minh loài từ ảnh |
| `source_pixel_sha256` | SHA-256 của RGB 384 × 384 trước tách nền |

500 ảnh đầu theo tên thuộc 26 nhóm, trong đó ảnh thứ 500 là `dua_can_001.png`. Toàn kho có 767 ảnh thuộc 61 lớp [Oxford Flowers 102](https://www.robots.ox.ac.uk/~vgg/data/flowers/102/), gồm 757 ảnh đối chiếu bằng SIFT và RANSAC và 10 ảnh nhập trực tiếp. Trường `labels_sha256` lưu mã băm của `imagelabels.mat`. Khi đánh giá theo nhãn Oxford, chỉ lấy hai loại nguồn Oxford trong `label_provenance`. Có 766 lượt hỏi hợp lệ sau khi loại ảnh tự khớp.

114 ảnh từ [iNaturalist](https://www.inaturalist.org/) dùng mã nhóm để tra cứu. Thông tin phân loại theo từng quan sát có thể chi tiết hơn tên nhóm. Trường `inat_quality_grade` cho biết trạng thái quan sát khi rà soát. 119 ảnh nhận diện từ hình dùng mã nội bộ từ 1001. Nhãn không tham gia tính khoảng cách. Toàn kho có 845 ảnh ở mức `source_category`, 107 ảnh ở mức `likely` và 48 ảnh ở mức `uncertain`.

Nhóm Dừa cạn (*Catharanthus roseus*) gồm 16 ảnh từ `dua_can_001.png` đến `dua_can_016.png`, thay cho 16 ảnh Cúc cầu gai. Nhóm này dùng mã nội bộ 1132 và nguồn `iNaturalist_observation`. Khi đánh giá theo lớp Oxford, loại các ảnh Dừa cạn theo trường nguồn.

Nhóm Cẩm quỳ dùng tên `cam_quy_001.png` đến `cam_quy_014.png`. Trường `renamed_from` lưu tên tệp trước lần sửa nhãn này. Khi đổi tên, ứng dụng đối chiếu mã băm RGB nguồn để giữ nguyên mã ảnh.

**Nguồn và quyền sử dụng** của từng ảnh mới nằm trong [metadata.json](dataset/metadata.json), gồm trang nguồn, tác giả, giấy phép và vùng cắt `crop_xyxy`. Ảnh được cắt vuông, đổi kích thước và tách nền. Trong 114 ảnh iNaturalist có 84 ảnh CC BY, 25 ảnh CC0 và 5 ảnh CC BY-NC. Năm ảnh CC BY-NC chỉ được dùng cho mục đích phi thương mại theo giấy phép. Xem điều kiện riêng của Oxford cho ảnh từ bộ đó.

Một ảnh thay thế có RGB gốc khác nhận mã mới. Ảnh không còn trong kho được loại khỏi hai bảng khi cập nhật toàn bộ. Việc xếp hạng và đổi trọng số diễn ra trong RAM. Ứng dụng không lưu ảnh người dùng tải lên hoặc lịch sử tìm kiếm vào kho.

### Cập nhật dữ liệu

Khi sửa mask, tạo lại ảnh PNG RGBA trong `dataset/images/` từ ảnh RGB trước tách nền bằng `make_cutout(rgb, clean_mask(mask))`. Phải dùng bản RGB gốc nếu muốn mở rộng vùng hoa vì pixel nền trong PNG đã bị xóa. Cập nhật dấu vân tay nguồn nếu thay ảnh. Lệnh lập chỉ mục sẽ dừng nếu thiếu ảnh RGB hoặc RGBA, sai mã băm RGB, sai pixel vùng hoa, alpha không hợp lệ hoặc nền còn màu. Nếu duy trì thư mục mask rời để hiệu chỉnh, cập nhật đồng thời bản rời và kênh alpha.

```powershell
.venv\Scripts\python.exe main.py --index
.venv\Scripts\python.exe ..\deeplabv3\predict.py --sync-gallery --overwrite
```

Lệnh thứ hai chỉ dùng khi có dự án `deeplabv3` bên cạnh CBIR. Lệnh này sao chép mask và ảnh tách nền sang `deeplabv3/gallery_384`, giữ nguyên dữ liệu huấn luyện. Thư mục `output/backups/` dành cho bản sao lưu cục bộ và không đưa lên Git.
