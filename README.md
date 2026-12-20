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

Khi các pixel RGB trùng khớp với ảnh trong kho, hệ thống dùng lại mask theo mã băm nội dung. Ảnh đó có thể đứng đầu với khoảng cách bằng 0. Với ảnh mới, DeepLabV3+ dự đoán mask trước khi trích đặc trưng.

| Nhóm | Số chiều | Đặc trưng | Khoảng cách |
|---|---:|---|---|
| F1 | 78 | Histogram HSV | Hellinger |
| F2 | 18 | Màu Lab trên ba vành | RMS sau chuẩn hóa Z-score |
| F3 | 28 | Hai histogram LBP | Hellinger |
| F4 | 39 | Đường bao, phổ bán kính, hướng gradient và biên trong | Trung bình bốn khối RMS sau chuẩn hóa Z-score |

Mỗi khoảng cách RMS được đổi thành `r / (1 + r)`. Mặc định bốn nhóm có trọng số bằng nhau. Giao diện cho phép thay trọng số và xếp hạng lại mà không cần chạy lại DeepLab. Kết quả được sắp theo khoảng cách D tăng dần, sau đó theo mã ảnh. Điểm tương đồng là `1 − D`.

## Dữ liệu

Ba thư mục dưới đây lưu bằng Git LFS, cùng dãy tên từ `image 1.png` đến `image 1000.png`.

| Thư mục | Nội dung |
|---|---|
| `dataset/images/` | Ảnh gốc RGB dùng để trích đặc trưng và hiển thị |
| `dataset/masks/` | Mask một kênh, nền 0 và hoa 255 |
| `dataset/ảnh tách nền/` | PNG giữ màu RGB gốc và dùng mask làm kênh alpha |

Kho gồm 934 ảnh giữ lại và 66 ảnh bổ sung. `filename_map.json` đối chiếu tên hiện hành với tên nguồn. `added_images.json` ghi thứ tự thị giác, nhóm màu và các thay đổi mask của 66 ảnh mới. `excluded_images.json` phân biệt các bản ghi đã loại với ảnh mới dùng lại cùng số. Giữ cả ba tệp này cùng `imagelabels.mat` trong `dataset/`. Nhãn tra theo tên gốc là nhãn tạm. Các ảnh bổ sung chưa được gán nhãn loài.

Khi chỉnh mask, cập nhật cả PNG trong suốt tương ứng và chạy lại `--index`. Thư mục `flower_cbir/data/` chứa chỉ mục tạo cục bộ và ảnh truy vấn đã tải lên. Báo cáo, bản sao lưu PostgreSQL và dữ liệu nguồn chưa chọn được giữ ngoài Git.
