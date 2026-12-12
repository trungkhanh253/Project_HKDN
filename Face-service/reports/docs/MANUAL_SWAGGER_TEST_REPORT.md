# BÁO CÁO KIỂM THỬ THỦ CÔNG SWAGGER (MANUAL SWAGGER TEST REPORT) – A1 ĐẾN A9

**Ngày lập báo cáo:** 2026-12-03  
**Đối tượng kiểm thử:** `Face-service` (FastAPI Swagger UI `/docs`)  
**Nguồn kết quả:** **Do người dùng trực tiếp thực hiện kiểm thử thủ công trên Swagger UI và cung cấp kết quả.** *(Lưu ý: Các ca A1–A9 là manual Swagger testing do người dùng chạy thực tế, độc lập với 160 automated unit/integration tests chạy bằng `pytest` ở Phase B3).*

---

## 1. Bảng Tổng Hợp Kết Quả (13 Trường Hợp / Nhóm Kiểm Thử)

| Mã | Nhóm / Trường hợp kiểm thử | Endpoint | Kết quả thực tế | Đánh giá |
|---|---|---|---|---|
| **A1** | Health check | `GET /health` | HTTP 200 | **PASS** |
| **A2** | Embedding mặc định R50 | `POST /v1/embeddings` | HTTP 200, `dim=512`, `model=r50`, `face_count=1`, RetinaFace | **PASS** |
| **A3** | Embedding MBF | `POST /v1/embeddings?model=mbf` | HTTP 200, `dim=512`, `model=mbf`, vector khác R50 | **PASS** |
| **A4** | MBF 512D + MobileFaceNet 192D | `POST /v1/embeddings?model=mbf&include_192=true` | HTTP 200, `dim=512`, `model=mbf`, `dim_192=192` | **PASS** |
| **A5** | FaceStore tách riêng MBF và R50 (A5.1–A5.4) | `POST /v1/faces`, `GET /v1/faces` | Lưu riêng `mbf` và `r50`; tổng 8 bản ghi (1 MBF + 7 R50), giữ nguyên dữ liệu cũ | **PASS** |
| **A6** | Ngăn chặn cross-model matching (A6.1–A6.2) | `POST /v1/faces/{face_id}/match` | HTTP 422 cả 2 chiều R50↔MBF, thông báo model không khớp | **PASS** |
| **A7** | Match mặc định R50 | `POST /v1/faces/{face_id}/match` | HTTP 200, `Match`, `similarity=1`, `threshold=0.4`, `model=r50` | **PASS** |
| **A8.1** | Compare mặc định R50 | `POST /v1/compare` | HTTP 200, `Match`, `similarity=1`, `threshold=0.4`, `model=r50` | **PASS** |
| **A8.2** | Compare MBF (2 ảnh giống nhau) | `POST /v1/compare` | HTTP 200, `Match`, `similarity=1`, `threshold=0.4`, `model=mbf` | **PASS** |
| **A8.3** | Compare MBF (2 khuôn mặt khác nhau) | `POST /v1/compare` | HTTP 200, `0 Match`, `similarity=0.0508193...`, `threshold=0.4`, `model=mbf` | **PASS** |
| **A9.1** | Identify MBF | `POST /v1/identify` | HTTP 200, `Match`, candidate `test_mbf_a5` (`1.0`), `model=mbf` | **PASS** |
| **A9.2** | Identify R50 | `POST /v1/identify` | HTTP 200, `Match`, `test_r50_a5` (`1.0`) + các bản ghi R50 cũ, `model=r50` | **PASS** |
| **A9.3** | Identify mặc định R50 | `POST /v1/identify` | HTTP 200, `Match`, khớp `test_r50_a5`, không có candidate MBF, `model=r50` | **PASS** |

**Tổng kết:** **13/13** trường hợp/nhóm kiểm thử thủ công Swagger đạt **PASS**.

---

## 2. Chi Tiết Từng Trường Hợp Kiểm Thử (A1 – A9)

### A1 – Health check
- **Mục tiêu:** Xác nhận `Face-service` khởi động thành công và sẵn sàng phục vụ.
- **Request:** `GET /health`
- **Expected result:** HTTP 200 kèm trạng thái service.
- **Kết quả thực tế (User-confirmed):** HTTP 200.
- **Đánh giá:** **PASS**.
- **Ý nghĩa:** Service vận hành ổn định sau khi tích hợp thêm `w600k_mbf.onnx` và nâng cấp `FaceStore`.

---

### A2 – Embedding mặc định R50
- **Mục tiêu:** Xác minh khi không truyền tham số `model`, hệ thống vẫn sử dụng ArcFace R50 mặc định.
- **Request:** `POST /v1/embeddings` (upload ảnh có đúng 1 khuôn mặt, không truyền `model`).
- **Expected result:** HTTP 200, `dim=512`, `model=r50`, `face_count=1`.
- **Kết quả thực tế (User-confirmed):**
  - HTTP 200, `dim = 512`, `model = r50`, `face_count = 1`, Detector: `RetinaFace`.
- **Đánh giá:** **PASS**.
- **Ý nghĩa:** Bảo toàn tương thích ngược 100% cho các request API cũ từ Backend.

---

### A3 – Embedding MBF
- **Mục tiêu:** Xác minh MBF 512D trích xuất vector hoạt động độc lập trên cùng ảnh đầu vào.
- **Request:** `POST /v1/embeddings?model=mbf` (upload cùng ảnh có 1 khuôn mặt).
- **Expected result:** HTTP 200, `dim=512`, `model=mbf`, vector trả về khác vector R50.
- **Kết quả thực tế (User-confirmed):**
  - HTTP 200, `dim = 512`, `model = mbf`, `face_count = 1`, Detector: `RetinaFace`.
  - Vector MBF khác vector R50 trên cùng ảnh.
- **Đánh giá:** **PASS**.
- **Ý nghĩa:** `MbfRecognizer` inference độc lập thành công và không dùng nhầm session R50.

---

### A4 – MBF 512D kết hợp MobileFaceNet 192D
- **Mục tiêu:** Xác minh tham số `include_192=true` hoạt động đồng thời khi chọn `model=mbf`.
- **Request:** `POST /v1/embeddings?model=mbf&include_192=true`
- **Expected result:** HTTP 200, trả đủ vector `512D` (`mbf`) và vector `192D` (`MobileFaceNet`).
- **Kết quả thực tế (User-confirmed):**
  - HTTP 200, `dim = 512`, `embedding` có 512 phần tử, `model = mbf`.
  - `dim_192 = 192`, `embedding_192` có 192 phần tử, `face_count = 1`.
- **Đánh giá:** **PASS**.
- **Ý nghĩa:** Có thể trích xuất song song MBF 512D và MobileFaceNet 192D trong một lần gọi API mà không gây xung đột.

---

### A5 – FaceStore tách riêng MBF và R50

#### A5.1 – Enroll MBF
- **Request:** `POST /v1/faces` với `label = test_mbf_a5`, `return_embedding = false`, `model = mbf`.
- **Kết quả thực tế (User-confirmed):** HTTP 200, ID `dc90debe72ca40718f106b965c7a7da2`, `dim = 512`, `embedding = null`, `face_count = 1`, `model = mbf`.
- **Đánh giá:** **PASS**.

#### A5.2 – List MBF
- **Request:** `GET /v1/faces?model=mbf`
- **Kết quả thực tế (User-confirmed):** Chỉ hiển thị bản ghi `test_mbf_a5` thuộc MBF.
- **Đánh giá:** **PASS**.

#### A5.3 – Enroll R50
- **Request:** `POST /v1/faces` với `label = test_r50_a5`, `return_embedding = false`, `model = r50`.
- **Kết quả thực tế (User-confirmed):** HTTP 200, ID `2f5503bc72c64f3588635aa5e0203e00`, `dim = 512`, `embedding = null`, `face_count = 1`, `model = r50`.
- **Đánh giá:** **PASS**.

#### A5.4 – Kiểm tra list và bảo toàn dữ liệu cũ
- **Request:** `GET /v1/faces?model=mbf` và `GET /v1/faces?model=r50`
- **Kết quả thực tế (User-confirmed):**
  - `GET /v1/faces?model=mbf`: chỉ trả về riêng MBF (`test_mbf_a5`, 1 bản ghi).
  - `GET /v1/faces?model=r50`: trả về 7 bản ghi R50 gồm `test_r50_a5`, `hieuthu2`, `ht2`, `ht2`, `SonTung`, `Jack`, `string`.
  - Tổng số bản ghi tại thời điểm kiểm thử: `8` (`1` MBF + `7` R50). *(Lưu ý: đây là trạng thái database tại thời điểm người dùng kiểm thử, không tự suy diễn thành trạng thái cố định về sau).*
- **Đánh giá:** **PASS**.
- **Ý nghĩa nhóm A5:** `FaceStore` phân tách chính xác theo `model` và bảo toàn toàn bộ bản ghi R50 cũ sau migration.

---

### A6 – Ngăn chặn cross-model matching

#### A6.1 – Match R50 ID bằng query `model=mbf`
- **Request:** `POST /v1/faces/2f5503bc72c64f3588635aa5e0203e00/match` (Reference thuộc R50), truyền `model = mbf`.
- **Expected result:** HTTP 422, chặn so khớp chéo.
- **Kết quả thực tế (User-confirmed):** HTTP 422, thông báo model không khớp, không cho phép so khớp R50 với MBF.
- **Đánh giá:** **PASS**.

#### A6.2 – Match MBF ID bằng query `model=r50`
- **Request:** `POST /v1/faces/dc90debe72ca40718f106b965c7a7da2/match` (Reference thuộc MBF), truyền `model = r50`.
- **Expected result:** HTTP 422, chặn so khớp chéo.
- **Kết quả thực tế (User-confirmed):** HTTP 422, thông báo model không khớp, không cho phép so khớp MBF với R50.
- **Đánh giá:** **PASS**.
- **Ý nghĩa nhóm A6:** Cross-model matching bị chặn hoàn toàn ở cả hai chiều.

---

### A7 – Match mặc định R50
- **Mục tiêu:** Xác minh `match` vẫn mặc định dùng R50 và ngưỡng `0.40` khi không truyền `model` và `threshold`.
- **Request:** `POST /v1/faces/2f5503bc72c64f3588635aa5e0203e00/match`, ảnh truy vấn là ảnh đã dùng enroll, bỏ trống `model` và `threshold`.
- **Expected result:** HTTP 200, `Match`, `similarity ≈ 1`, `threshold = 0.4`, `model = r50`.
- **Kết quả thực tế (User-confirmed):**
  - `result = Match`, `match = 1`, `similarity = 1`, `distance = 0`, `threshold = 0.4`, `reference_id = 2f5503bc72c64f3588635aa5e0203e00`, `model = r50`, `face_count = 1`.
- **Đánh giá:** **PASS**.
- **Ý nghĩa:** Endpoint `/match` bảo toàn hành vi mặc định cho R50.

---

### A8 – Compare (`POST /v1/compare`)

#### A8.1 – Compare mặc định R50
- **Request:** `POST /v1/compare`, bỏ trống `model`, 2 ảnh giống nhau.
- **Kết quả thực tế (User-confirmed):** `result = Match`, `match = 1`, `similarity = 1`, `distance = 0`, `threshold = 0.4`, `reference_id = null`, `model = r50`, cả 2 ảnh có 1 khuôn mặt.
- **Đánh giá:** **PASS**.

#### A8.2 – Compare MBF (2 ảnh giống nhau)
- **Request:** `POST /v1/compare`, `model = mbf`, 2 ảnh giống nhau.
- **Kết quả thực tế (User-confirmed):** `result = Match`, `match = 1`, `similarity = 1`, `distance = 0`, `threshold = 0.4`, `reference_id = null`, `model = mbf`.
- **Đánh giá:** **PASS**.

#### A8.3 – Compare MBF (2 khuôn mặt khác nhau)
- **Request:** `POST /v1/compare`, `model = mbf`, 2 ảnh khuôn mặt khác nhau.
- **Kết quả thực tế (User-confirmed):** `result = 0 Match`, `match = 0`, `similarity = 0.05081930384039879`, `distance = 0.9491806961596012`, `threshold = 0.4`, `model = mbf`.
- **Đánh giá:** **PASS**.
- **Ý nghĩa nhóm A8:** Compare mặc định vẫn dùng R50; compare MBF hoạt động độc lập và dùng cùng 1 model cho cả 2 ảnh. *(Lưu ý: threshold `0.4` của MBF chỉ là giá trị tạm thời chưa hiệu chuẩn).*

---

### A9 – Identify (`POST /v1/identify`)

#### A9.1 – Identify MBF
- **Request:** `POST /v1/identify`, `model = mbf`, ảnh truy vấn là ảnh đăng ký `test_mbf_a5`.
- **Kết quả thực tế (User-confirmed):** `result = Match`, `match = 1`, `threshold = 0.4`, Candidate ID `dc90debe72ca40718f106b965c7a7da2`, `label = test_mbf_a5`, `similarity = 1.0`, `match = 1`, `model = mbf`, `face_count = 1`.
- **Đánh giá:** **PASS**.

#### A9.2 – Identify R50
- **Request:** `POST /v1/identify`, `model = r50`, ảnh truy vấn là ảnh đăng ký `test_r50_a5`.
- **Kết quả thực tế (User-confirmed):** `result = Match`, `match = 1`, `threshold = 0.4`, `model = r50`. Candidate `test_r50_a5` (`2f5503bc72c64f3588635aa5e0203e00`) đạt `similarity = 1.0`, `match = 1`, cùng các candidate R50 cũ.
- **Đánh giá:** **PASS**.
- **Ghi chú dữ liệu quan trọng:** Response có nhiều candidate đạt `similarity = 1.0` (`ht2`, `test_r50_a5`, `hieuthu2`, `ht2`). Có khả năng các bản ghi cũ này được tạo từ cùng ảnh hoặc embedding giống nhau; cần đánh giá riêng dữ liệu gallery gốc, không kết luận nguyên nhân khi chưa kiểm tra ảnh gốc và đây **không phải lỗi của MBF**.

#### A9.3 – Identify mặc định
- **Request:** `POST /v1/identify`, bỏ trống `model`, ảnh truy vấn là ảnh `test_r50_a5`.
- **Kết quả thực tế (User-confirmed):** Giống A9.2 (`result = Match`, `match = 1`, `test_r50_a5` đạt `1.0`, các candidate cũ thuộc R50, **không có candidate MBF**, `model = r50`).
- **Đánh giá:** **PASS**.
- **Ý nghĩa nhóm A9:** Identify mặc định R50 và chỉ tìm kiếm trong gallery của đúng model được chọn.
