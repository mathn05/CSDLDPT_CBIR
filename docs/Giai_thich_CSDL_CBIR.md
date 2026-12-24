# Cơ sở dữ liệu tìm kiếm ảnh hoa

**Hai bảng PostgreSQL quản lý kho hiện hành.** Mỗi ảnh có một định danh và tối đa một bộ số đo thô. Ứng dụng kiểm tra đủ 1.000 cặp trước khi xác nhận giao dịch. Thay đổi ảnh hoặc quy trình trích rút sẽ cập nhật kho hiện hành. Muốn khôi phục kho trước khi thay đổi cần bản sao lưu và các tệp ảnh tương ứng.

```mermaid
erDiagram
    flower_images ||--o| flower_features : "có bộ số đo"
    flower_images {
        int image_id PK
        text filename UK
        text source_pixel_sha256 UK
    }
    flower_features {
        int image_id PK,FK
        real_array hs_histogram
        real_array v_histogram
        real_array lab_mean
        real_array lab_std
        real_array lbp_histogram
        real circularity
        real solidity
        real aspect_ratio
        real rotated_extent
        real_array radial_spectrum
        real_array iap
        real_array iep
        text extraction_sha256
    }
```

Ký hiệu `real_array` trong hình là `real[]` của PostgreSQL. Xem [các kiểu và ràng buộc SQL](../database/schema.sql).

## Có cần lưu metadata và mặt nạ không?

| Câu hỏi | Quyết định và căn cứ |
|---|---|
| Có cần metadata để xếp hạng không? | Công thức khoảng cách chỉ nhận vector và trọng số. Tên loài, nhãn, tác giả, giấy phép và ghi chú nhận diện không tham gia tính điểm. |
| Vì sao còn `dataset/metadata.json`? | Tệp này đối chiếu ảnh gốc lúc nhập, cung cấp nhãn lọc trên giao diện, xác định nguồn nhãn để đánh giá, lưu tác giả và quyền sử dụng. Lập kho cần tệp này. Tìm trong kho đã nạp vẫn chạy khi thiếu tệp, nhưng sẽ thiếu các chức năng dựa trên nhãn. Không sao chép toàn bộ JSON vào từng dòng SQL. |
| Vì sao cần mặt nạ khi đã xóa nền? | Mặt nạ xác định pixel nào thuộc hoa. Nếu chọn pixel theo điều kiện RGB khác đen, có thể loại nhầm nhụy hoặc cánh màu đen. Mặt nạ còn quyết định diện tích, chu vi, tâm và các vành. Khi đã có vector, bước so sánh hai vector không cần mặt nạ. |
| Có cần lưu thêm ảnh mask trong PostgreSQL hoặc một tệp riêng không? | PNG RGBA đã chứa mặt nạ ở kênh alpha. Trên 1.000 ảnh đã kiểm tra, alpha khớp từng pixel với bản mask rời. Dùng alpha cho lập kho và truy vấn. Thư mục `dataset/masks/` được giữ để kiểm tra, sửa dữ liệu và tương thích với công cụ khác. Bộ lập kho và tìm kiếm không đọc thư mục này. |
| Với ảnh truy vấn mới thì sao? | Khi nhận diện đúng ảnh trong kho, lấy alpha từ PNG tương ứng, trừ trường hợp người dùng cung cấp alpha khác. Với ảnh mới có alpha hợp lệ, dùng alpha của ảnh mới. Ảnh RGB mới cần DeepLabV3+ để tách hoa. Ảnh và mặt nạ truy vấn chỉ được dùng trong phiên. |
| Vì sao giữ ảnh RGB gốc? | Khi lập kho, đối chiếu vùng hoa trên PNG với RGB nguồn. Nếu cần mở rộng vùng hoa sau này, phải lấy màu từ ảnh gốc vì nền PNG đã bị xóa. Tìm kiếm thường ngày chỉ cần PNG của kho. |

## Lý do có từng bảng và cột

### 1. `flower_images` quản lý danh tính của ảnh

| Cột | Lý do cần |
|---|---|
| `image_id` | Khóa chính số nguyên. Khóa liên kết gọn và ổn định khi đổi tên ảnh. Cũng là tiêu chí phụ khi hai ảnh có cùng khoảng cách. Không cần mã liên tiếp từ 1 tới 1.000. |
| `filename` | Tên PNG duy nhất dùng để mở ảnh từ thư mục cấu hình. Nếu đổi nơi lưu cả kho chỉ cần sửa thư mục trong cấu hình. Không cần lưu lặp đường dẫn ảnh và mask. |
| `source_pixel_sha256` | Nhận diện nội dung pixel RGB gốc, độc lập với tên tệp. Ràng buộc UNIQUE ngăn cùng ảnh nguồn được nhập hai lần. Đổi tên vẫn giữ mã, thay nội dung cùng tên nhận mã mới. Khi người dùng đưa ảnh gốc vào, có thể tra đúng PNG đã tách nền. |

Mã băm nguồn cũng có trong tệp mô tả để đối chiếu khi nhập. Việc giữ khóa này trong PostgreSQL giúp xác định ảnh cũ ngay cả khi tên và tệp mô tả trên đĩa đã được cập nhật. Tên tệp chỉ duy nhất ở một thời điểm nên không thay thế được khóa nội dung.

### 2. `flower_features` quản lý kết quả trích rút mới nhất

| Cột | Chiều | Ý nghĩa và lý do giữ |
|---|---:|---|
| `image_id` | — | PK kiêm FK. Không thể gắn hai bộ số đo hiện hành cho cùng ảnh hoặc gắn một bộ số đo vào ảnh không tồn tại. Xóa ảnh sẽ xóa số đo theo `ON DELETE CASCADE`. |
| `hs_histogram` | 72 | 12 khoảng sắc độ × 6 khoảng bão hòa. Cho biết tông màu nào chiếm ưu thế và mức bão hòa của màu. |
| `v_histogram` | 6 | Tần suất theo 6 mức sáng. Hỗ trợ phân biệt hai hoa cùng sắc độ nhưng sáng tối khác nhau. |
| `lab_mean` | 9 | Trung bình L*, a*, b* tại 3 vành. Giúp phân biệt hoa tâm vàng cánh trắng với hoa tâm trắng cánh vàng. |
| `lab_std` | 9 | Độ phân tán từng kênh trong từng vành. Phân biệt màu đều với vùng có đốm dù trung bình gần nhau. |
| `lbp_histogram` | 28 | Hai phân bố LBP 10 và 18 ô ở hai bán kính, mô tả độ mịn và vân bề mặt. |
| `circularity` | 1 | Độ tròn theo 4πA/P². Cùng diện tích, chu vi càng dài thì độ tròn càng thấp. |
| `solidity` | 1 | Diện tích hoa chia diện tích bao lồi. Phản ánh khoảng lõm giữa các cánh. |
| `aspect_ratio` | 1 | Cạnh dài chia cạnh ngắn của hình chữ nhật xoay bao hoa. Phân biệt dáng thuôn dù mọi tệp ảnh đều vuông. |
| `rotated_extent` | 1 | Tỷ lệ diện tích hoa trong hộp xoay. Hai hình cùng lồi có thể lấp đầy hộp khác nhau. |
| `radial_spectrum` | 12 | Biên độ Fourier chuẩn hóa của dãy bán kính theo 128 hướng, mô tả tính lặp lại của đường viền. |
| `iap` | 16 | Tỷ trọng độ mạnh gradient ở 4 hướng tương đối trên 4 vành trong, mô tả hướng của các vân. |
| `iep` | 7 | Mật độ cạnh trong 5 vành, độ dốc và hệ số biến thiên. Phân biệt chi tiết tập trung ở tâm hay ngoài cánh. |
| `extraction_sha256` | — | Kiểm tra ảnh RGBA gồm cả alpha, khóa nguồn, quy tắc trích và 163 giá trị thô có còn khớp khi nạp kho. Chỉ lưu một mã kiểm tra cho bộ hiện hành. |

Hai mã SHA-256 phục vụ hai câu hỏi khác nhau. Nếu đổi mặt nạ nhưng giữ nguyên ảnh RGB, mã nguồn giữ nguyên và mã kiểm tra trích rút thay đổi. Nếu sửa sai một số đo trong SQL, khi nạp lại ứng dụng phát hiện sai lệch dù số chiều vẫn đủ. Mã kiểm tra không tham gia tính khoảng cách và không có tác dụng xác thực trước người có quyền sửa cả dữ liệu lẫn mã.

**Tổng 163 chiều** gồm 78 chiều F1, 18 chiều F2, 28 chiều F3 và 39 chiều F4. F2 được ghép xen kẽ trung bình và độ lệch chuẩn theo từng kênh. Các histogram HS, V, LBP8 và LBP16 có tổng riêng bằng 1 trong sai số 0,000002. Cột mảng kiểm tra một chiều, số phần tử, chỉ số đầu, giá trị hữu hạn và không có phần tử NULL.

## Câu hỏi phản biện khi trình diễn

**Vì sao dùng hai bảng khi quan hệ là một–một?** Gộp thành một bảng cũng thực hiện được. Hai bảng cho phép quản lý danh tính ảnh độc lập với việc tính lại đặc trưng, và truy vấn danh mục mà không cần lấy các mảng số. CSDL cho phép một ảnh tạm thời chưa có đặc trưng. Khi hoàn tất cập nhật, ứng dụng bắt buộc mỗi ảnh có đúng một bộ số đo. Nếu giao dịch thất bại thì các thay đổi của giao dịch được hoàn tác.

**Vì sao vẫn dùng PostgreSQL?** Khóa duy nhất, khóa ngoại, kiểm tra mảng và giao dịch bảo vệ dữ liệu ngay cả khi nhập bằng SQL. Các thuộc tính như độ tròn có thể truy vấn riêng. Ma trận 1.000 × 163 số float32 chiếm 652.000 byte. Python nạp ma trận vào RAM để tính chính xác bốn khoảng cách theo trọng số. B-tree hỗ trợ khóa và phép ghép bảng. Việc tìm 5 ảnh tương đồng chạy bằng NumPy.

**Vì sao bỏ bảng tham số và vector chuẩn hóa?** Khi nạp kho, tính trung bình và độ lệch chuẩn tổng thể của từng cột F2 và F4 trên cả kho. Giữ F1 và F3 dưới dạng phân bố cho Hellinger. Dùng lại bộ tham số này cho ảnh mới. Khi kho thay đổi phải tính lại cho toàn kho. Các số đo `lab_std` là độ lệch chuẩn giữa pixel trong từng vành của một ảnh, khác với độ lệch chuẩn giữa nhiều ảnh dùng để chuẩn hóa.

**Vì sao bỏ bảng lịch sử, phiên bản và thành viên?** Chỉ có một kho hiện hành. Khi đổi trọng số, ứng dụng dùng lại vector trong phiên. Khi lập kho, chỉ giữ kết quả mới nhất và loại các ảnh đã thay. Không thể tra cứu lại một lượt tìm hoặc khôi phục phiên bản cũ từ hai bảng. Không có VIEW riêng vì chỉ cần một phép JOIN theo `image_id`.

**Vì sao bỏ các cột còn lại?** Không cần thêm `feature_id` khi đã có PK `image_id`. Không có nhu cầu thống kê thời gian nhập hoặc số lần chỉnh sửa. Kích thước 384 × 384, PNG RGBA và nền đã xóa được kiểm tra trực tiếp trên tệp lúc nhập. Tên gốc và nguồn được quản lý trong tệp mô tả.

## Kiểm chứng tại buổi bảo vệ

Chạy lần lượt [sáu truy vấn SQL](Demo_vector_PostgreSQL.sql) để đếm số ảnh, kiểm tra khóa, đọc 163 chiều, giải thích histogram thưa, tính lại Z-score và thống kê số 0. Ví dụ `mao_luong_007.png` chỉ có 3 ô HS khác 0. Ô Python 11 (SQL 12) chiếm 95,45% pixel vùng hoa. Các ô trống biểu thị khoảng màu không xuất hiện.

Lần chuyển đổi ngày 24/12/2026 giữ nguyên mã ảnh và toàn bộ 163.000 số đo thô của kho đang hoạt động. Chuẩn hóa lại trong RAM cho kết quả khớp từng phần tử. Dùng từng ảnh kho làm truy vấn, loại chính nó và so sánh với 999 ảnh còn lại ở trọng số mặc định, cả 1.000 lượt giữ nguyên danh sách Top-5 và điểm số. Đây là kiểm tra kết quả trước và sau chuyển đổi, không phải tỷ lệ nhận diện đúng loài.
