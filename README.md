# Truy vấn ảnh hoa theo nội dung

Ứng dụng Streamlit tìm 5 ảnh gần nhất trong kho 1.000 ảnh hoa. Mỗi ảnh được mô tả bằng 163 giá trị về màu sắc, kết cấu và hình dạng. PostgreSQL lưu đường dẫn, vector và phiên bản chỉ mục. Python nạp các vector vào RAM và dùng NumPy để xếp hạng.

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

Tạo một database PostgreSQL trống và chạy [database/schema.sql](database/schema.sql) trong database đó. Sao chép `database/connection.example.json` thành `database/connection.local.json`, điền tên database, tài khoản, mật khẩu và cổng thực tế. Tệp cấu hình riêng được Git bỏ qua.

Lập chỉ mục lần đầu, sau đó mở ứng dụng bằng hai lệnh

```powershell
.venv\Scripts\python.exe main.py --index
.venv\Scripts\python.exe main.py --app
```

Những lần sau chỉ cần `--app`. Chạy lại `--index` khi thay ảnh, mask, mô hình hoặc quy trình trích đặc trưng. Dự án có sẵn trọng số DeepLabV3+ trong `flower_cbir/model/` và chạy suy luận trên CPU.

## Thử truy vấn

Ảnh đầu vào cần có kích thước 384 × 384 pixel. Dùng ảnh trong kho để kiểm tra mask đã duyệt hoặc ảnh trong `examples/` để thử DeepLabV3+.

```powershell
.venv\Scripts\python.exe main.py --search "dataset/images/long_dom_xuan_001.png"
.venv\Scripts\python.exe main.py --search "examples/flower_07_huong_duong_2.png"
```

Khi chưa tải ảnh lên, giao diện hiển thị kho PNG đã tách nền, 10 ảnh mỗi trang. Sau khi chọn ảnh 384 × 384 và nhấn **Truy vấn**, hàng đầu hiển thị ảnh tải lên, mask và ảnh tách nền. Nếu tệp tải lên đã trong suốt thì ảnh gốc cũng hiển thị đúng độ trong suốt đó. Năm kết quả chỉ hiển thị PNG RGBA. Phần bên dưới trình bày đặc trưng F1–F4, vector trước và sau chuẩn hóa, khoảng cách và đóng góp của từng nhóm theo trọng số.

Ảnh RGB trùng khớp với ảnh nguồn hoặc ảnh trong kho được nhận diện bằng SHA-256 của pixel. Hệ thống kiểm tra lại màu vùng hoa trước khi dùng mask đã lưu. Với ảnh RGB mới hoặc ảnh có alpha hoàn toàn đục, DeepLabV3+ v2 phân đoạn trên RGB đầu vào. Ảnh có nền trong suốt dùng alpha, lấy ngưỡng 128 và giữ thành phần liên thông 8 hướng lớn nhất. Mask rỗng hoặc phủ kín toàn ảnh bị từ chối. Khi alpha khác mask trong kho, hệ thống xử lý như một truy vấn mới.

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
| `dataset/masks/` | Mask một kênh, nền 0 và hoa 255 |

Kênh alpha khớp từng pixel với mask PNG một kênh. Màu RGB của vùng hoa được giữ nguyên. PostgreSQL lưu đường dẫn tương đối đến `images/` và `masks/` cùng đặc trưng, tham số chuẩn hóa và thông tin phiên bản. Chỉ lấy các bản ghi của phiên bản có `cbir_index_versions.active = TRUE` khi đếm hoặc truy vấn kho hiện hành. Mỗi bản ghi của `cbir_index_entries` có `metadata.original_path` trỏ tới bản RGB. Tệp nguồn dùng để kiểm tra, giao diện kho vẫn chỉ hiển thị ảnh tách nền.

### Siêu dữ liệu

`dataset/metadata.json` là tệp mô tả chung của CBIR và DeepLab. Mục `images` có đúng một bản ghi cho mỗi tên tệp hiện hành. Khi lập chỉ mục, hệ thống kiểm tra tên ảnh, nguồn, nhãn và mã băm. Nếu sửa nhãn, cần chạy lại lệnh lập chỉ mục để cập nhật PostgreSQL.

| Trường | Ý nghĩa |
|---|---|
| `previous_filename` | Tên đánh số trước khi phân nhóm, dùng để đối chiếu lịch sử. Khi có thay ảnh, kiểm tra thêm mã băm RGB |
| `replaces_source_sha256` | Mã băm RGB trước khi thay ảnh cùng tên ở nhóm Hải quỳ rừng, Trà mi và Hồng |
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

500 ảnh đầu theo tên thuộc 26 nhóm, mỗi nhóm có ít nhất 6 ảnh trong phần này. Toàn kho có 783 ảnh thuộc 62 lớp [Oxford Flowers 102](https://www.robots.ox.ac.uk/~vgg/data/flowers/102/), gồm 772 ảnh đối chiếu bằng SIFT và RANSAC và 11 ảnh nhập trực tiếp. Trường `labels_sha256` lưu mã băm của `imagelabels.mat`. Khi đánh giá theo nhãn Oxford, chỉ lấy hai loại nguồn Oxford trong `label_provenance`. Có 782 lượt hỏi hợp lệ sau khi loại ảnh tự khớp.

98 ảnh từ [iNaturalist](https://www.inaturalist.org/) dùng mã nhóm để tra cứu. Thông tin phân loại theo từng quan sát có thể chi tiết hơn tên nhóm. Trường `inat_quality_grade` cho biết trạng thái quan sát khi rà soát. 119 ảnh nhận diện từ hình dùng mã nội bộ từ 1001. Nhãn không tham gia tính khoảng cách. Toàn kho có 845 ảnh ở mức `source_category`, 107 ảnh ở mức `likely` và 48 ảnh ở mức `uncertain`.

Nhóm Cẩm quỳ dùng tên `cam_quy_001.png` đến `cam_quy_014.png`. Trường `renamed_from` lưu tên tệp trước lần sửa nhãn này. Khi lập lại chỉ mục sau khi đổi tên, hệ thống kiểm tra mã băm của toàn bộ ảnh và giữ nguyên mã cơ sở dữ liệu.

**Nguồn và quyền sử dụng** của từng ảnh mới nằm trong [metadata.json](dataset/metadata.json), gồm trang nguồn, tác giả, giấy phép và vùng cắt `crop_xyxy`. Ảnh được cắt vuông, đổi kích thước và tách nền. Trong 98 ảnh iNaturalist có 72 ảnh CC BY, 21 ảnh CC0 và 5 ảnh CC BY-NC. Năm ảnh CC BY-NC chỉ được dùng cho mục đích phi thương mại theo giấy phép. Xem điều kiện riêng của Oxford cho ảnh từ bộ đó.

Chạy `main.py --index` khi nâng cấp kho cũ. Hệ thống sao lưu PostgreSQL và kiểm tra mã băm RGB của toàn bộ kho trước khi chuyển tên. Ảnh giữ nguyên nội dung sẽ giữ mã cơ sở dữ liệu. Trường `retired_source_sha256` xác định 98 ảnh đã loại ở đợt đầu, còn `replaces_source_sha256` ghi mã băm của ảnh ngay trước lần thay gần nhất. Khi một vị trí đã thay ảnh hai lần, `earlier_source_sha256` giúp kiểm tra bản cũ hơn. Nhóm Cúc mắt đen hiện có 20 ảnh, gồm 11 ảnh mới từ `cuc_mat_den_010` đến `cuc_mat_den_020` thay cho toàn bộ nhóm Atisô. Các bản ghi lịch sử của chúng được giữ riêng với tiền tố `retired:` để ảnh mới nhận mã riêng, kể cả khi dùng lại tên tệp. Chỉ mục đang hoạt động có 1.000 ảnh.

### Cập nhật dữ liệu

Khi sửa mask, tạo lại ảnh PNG RGBA trong `dataset/images/` từ ảnh RGB trước tách nền bằng `make_cutout(rgb, clean_mask(mask))`. Phải dùng bản RGB gốc nếu muốn mở rộng vùng hoa vì pixel nền trong PNG đã bị xóa. Cập nhật dấu vân tay nguồn nếu thay ảnh. Lệnh lập chỉ mục sẽ dừng nếu thiếu thành phần trong bộ ba, sai mã băm RGB, sai pixel vùng hoa, alpha khác mask hoặc nền còn màu.

```powershell
.venv\Scripts\python.exe main.py --index
.venv\Scripts\python.exe ..\deeplabv3\predict.py --sync-gallery --overwrite
```

Lệnh thứ hai chỉ dùng khi có dự án `deeplabv3` bên cạnh CBIR. Lệnh này sao chép mask và ảnh tách nền sang `deeplabv3/gallery_384`, giữ nguyên dữ liệu huấn luyện. Bản sao lưu cục bộ nằm trong `output/backups/` và không đưa lên Git.
