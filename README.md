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
.venv\Scripts\python.exe main.py --search "dataset/images/image 987.png"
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

Kho duy nhất mà ứng dụng và bộ lập chỉ mục sử dụng là `CBIR/dataset`. Hai thư mục dưới đây lưu bằng Git LFS, cùng dãy tên từ `image 1.png` đến `image 1000.png`.

| Thư mục | Nội dung |
|---|---|
| `dataset/images/` | PNG RGBA 384 × 384 chính thức để hiển thị và trích đặc trưng. Nền là (0, 0, 0, 0) |
| `dataset/masks/` | Mask một kênh, nền 0 và hoa 255 |

Kênh alpha khớp từng pixel với mask PNG một kênh. Màu RGB của vùng hoa được giữ nguyên. PostgreSQL lưu đường dẫn tương đối đến `images/` và `masks/` cùng đặc trưng, tham số chuẩn hóa và thông tin phiên bản. Chỉ lấy các bản ghi của phiên bản có `cbir_index_versions.active = TRUE` khi đếm hoặc truy vấn kho hiện hành. Sau khi dọn dữ liệu, PostgreSQL còn 1.000 ảnh, một phiên bản chỉ mục và một bộ tham số chuẩn hóa. Bản sao lưu trước khi dọn nằm ngoài Git, trong `output/backups/`.

### Siêu dữ liệu

`dataset/metadata.json` là tệp mô tả chung của CBIR và DeepLab. Mục `images` có đúng một bản ghi cho mỗi tên tệp hiện hành. Khi lập chỉ mục, hệ thống kiểm tra tên ảnh, nguồn, nhãn và mã băm. Nếu sửa nhãn, cần chạy lại lệnh lập chỉ mục để cập nhật PostgreSQL.

| Trường | Ý nghĩa |
|---|---|
| `original_filename` | Tên nguồn hoặc mã nội bộ khi chưa xác minh được tên gốc |
| `label` | Mã loài tạm từ 1 đến 102 hoặc `null` khi chưa có nhãn |
| `label_provenance` | Phân biệt ảnh có ánh xạ nguồn, ảnh bổ sung và ảnh thay thế |
| `source_pixel_sha256` | SHA-256 của chuỗi byte RGB 384 × 384 trước khi tách nền, dùng để nhận lại ảnh gốc |
| `visual_group`, `visual_rank` | Nhóm màu và thứ tự thị giác của 66 ảnh bổ sung |

Có 842 ảnh có nhãn tạm. 158 ảnh chưa có nhãn gồm 66 ảnh bổ sung, 90 ảnh thay thế và 2 ảnh có mã nguồn nằm ngoài bảng nhãn. Nhãn loài không tham gia tính khoảng cách. Trường `labels_sha256` ở cấp ngoài cùng ghi mã băm của bảng nhãn nguồn khi chuyển đổi. Chỉ mục tính cả giá trị nhãn của từng ảnh vào mã nhận diện phiên bản.

### Cập nhật dữ liệu

Khi sửa mask, tạo lại ảnh PNG RGBA trong `dataset/images/` từ ảnh RGB trước tách nền bằng `make_cutout(rgb, clean_mask(mask))`. Phải dùng bản RGB gốc nếu muốn mở rộng vùng hoa vì pixel nền trong PNG đã bị xóa. Cập nhật dấu vân tay nguồn nếu thay ảnh. Lệnh lập chỉ mục sẽ dừng nếu thiếu cặp, alpha khác mask hoặc nền còn màu.

```powershell
.venv\Scripts\python.exe main.py --index
.venv\Scripts\python.exe ..\deeplabv3\predict.py --sync-gallery --overwrite
```

Lệnh thứ hai chỉ dùng khi có dự án `deeplabv3` bên cạnh CBIR. Lệnh này sao chép mask và ảnh tách nền sang `deeplabv3/gallery_384`, giữ nguyên dữ liệu huấn luyện. Bản sao lưu cục bộ nằm trong `output/backups/` và không đưa lên Git.
