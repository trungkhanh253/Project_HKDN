# Báo cáo Kiểm thử API – Cụm 2 (Đỗ Thị Thanh Thùy)

- **Phạm vi:** 6 API Sinh viên & Điểm danh khuôn mặt (STT 9–14)
- **Nhánh Git:** `dev-thuy` (đã đồng bộ `origin/main`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_api_cluster2_students_face.py`
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/cluster2_students_face_thuy.postman_collection.json`

---

## 1. Danh sách 6 API thuộc phạm vi kiểm thử

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 9 | `GET` | `/api/v1/students` | Tìm kiếm, phân trang, sắp xếp, RBAC Giảng viên vs Super Admin, ẩn trường nhạy cảm |
| 10 | `POST` | `/api/v1/students` | Tạo mới JSON & Multipart có ảnh 512D (MBF), trùng mã, chống trùng ảnh SHA-256 & trùng khuôn mặt |
| 11 | `GET` | `/api/v1/students/{student_id}` | Bắt buộc xác thực JWT, RBAC phạm vi môn phụ trách, ẩn trường nhạy cảm (`STU-17`) |
| 12 | `PUT` | `/api/v1/students/{student_id}` | Sửa thông tin, chặn ghi đè trường sinh trắc qua JSON, cập nhật ảnh & rollback khi lỗi |
| 13 | `DELETE` | `/api/v1/students/{student_id}` | Xóa mềm, RBAC, kiểm tra trạng thái sau xóa (`404` trên `GET`/`PUT`/`DELETE` lần 2) |
| 14 | `POST` | `/api/v1/attendance/face` | Điểm danh khuôn mặt 512D, kiểm tra `Enrolled`, idempotency `uuid`, lỗi Face Service không lưu DB, biên ngưỡng `0.40` |

---

## 2. Ma trận Test Case (Gồm 14 mục gợi ý + các ca mở rộng)

### A. Kiểm thử nghiệp vụ ảnh 512 chiều, chống trùng, rollback & ngưỡng biên (Unit / Service)

| Mã ca | Kịch bản kiểm thử | Kết quả mong đợi |
|---|---|---|
| `CL2-U01` | Đăng ký ảnh hợp lệ | Trích xuất & lưu đủ vector 192, vector 512 (`model="mbf"`), `photo_sha256`, lưu file ảnh |
| `CL2-U02` | Ảnh rỗng (0 byte), file text giả đuôi `.jpg`, PNG hỏng | Ném `PhotoValidationError`, không gọi AI và không tạo bản ghi |
| `CL2-U03` | Ảnh không có mặt / nhiều khuôn mặt / Face Service tắt / timeout / sai model | Từ chối tạo SV, không để lại file ảnh rác |
| `CL2-U04` | 2 sinh viên dùng **cùng 1 file ảnh** | Chặn ngay bằng `DuplicatePhotoError` (`FACE_ALREADY_REGISTERED`), không gọi AI dư thừa |
| `CL2-U05` | 2 sinh viên dùng **2 ảnh khác nhau nhưng cùng khuôn mặt** | Chặn bằng `DuplicateFaceError` (`FACE_ALREADY_REGISTERED`), không lưu ảnh |
| `CL2-U06` | Cập nhật ảnh mới hợp lệ (`PUT` multipart) | Cập nhật vector 512 mới (`mbf`), lưu ảnh mới và xóa file ảnh cũ |
| `CL2-U07` | Cập nhật ảnh thất bại (lỗi DB) | Rollback DB, xóa ảnh mới tạm, **giữ nguyên ảnh cũ và vector cũ** |
| `CL2-U08` | **Giá trị biên ngưỡng nhận diện `0.40`** (cả `mbf` và `r50`) | `0.3999` → **FAIL** (`422`); `0.4000` và `0.4001` → **PASS** (`200`) |
| `CL2-U09` | SV chưa đăng ký vector 512 / thiếu nhãn model (`NULL`) / so sánh chéo `mbf`–`r50` | Từ chối `422` (`MISSING_VECTOR_512`, `MISSING_MODEL_512`, `MODEL_MISMATCH`) |
| `CL2-U10` | Face Service tắt / timeout / không mặt / nhiều mặt / sai model khi điểm danh | Ném đúng `FaceServiceUnavailableError` / `FaceNotDetectedError`, không cho qua |

### B. Kiểm thử API HTTP trực tiếp trên Server Docker (Pytest + Postman)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi |
|---|---|---|---|
| `CL2-A01` | `GET /students` | Không token / token sai chữ ký | `401 Unauthorized` |
| `CL2-A02` | `GET /students` | Tìm kiếm tiếng Việt, phân trang `limit`/`offset`, SQL Injection `q=' OR '1'='1`, ẩn trường nhạy cảm | `200 OK`, không lỗi 500, không lộ `checkin_password`/`face_embedding*` |
| `CL2-A03` | `GET /students` | Phân trang biên `limit=0`, `-5`, `abc`, `offset=-1` | `400` / `422` |
| `CL2-A04` | `GET /students` | RBAC Giảng viên | Chỉ thấy SV lớp mình phụ trách, không thấy SV lớp khác |
| `CL2-A05` | `POST /students` | Không token (`401`), trùng mã SV (`409`), thiếu trường / sai Họ tên, Email, SĐT (`422`), GV thiếu `subject_id` (`422`), GV gán môn người khác (`403`) | Đúng mã lỗi, không lưu dữ liệu sai |
| `CL2-A06` | `POST /students` | Multipart file ảnh giả/hỏng | `400 INVALID_PHOTO`, không tạo SV trong DB |
| `CL2-A07` | `GET /students/{id}` | Không token (`401`), không tồn tại (`404`), GV xem SV lớp khác (`403`), GV xem SV lớp mình (`200`, ẩn trường nhạy cảm) | Đạt cả 2 assertion của `STU-17` |
| `CL2-A08` | `PUT /students/{id}` | Sửa hợp lệ (`200`), sai Họ tên/Email/SĐT (`422`), chặn ghi đè `photo_path`/`face_embedding`/`face_embedding_512`/`photo_sha256` (`400`), ảnh multipart hỏng (`400`), RBAC (`403`) | Đúng mã lỗi & nghiệp vụ |
| `CL2-A09` | `DELETE /students/{id}` | Không token (`401`), GV xóa SV lớp khác (`403`), xóa mềm (`200`), gọi `GET`/`PUT`/`DELETE` lần 2 sau xóa (`404`) | Xóa mềm hoạt động đúng |
| `CL2-A10` | `POST /attendance/face` | Không token (`401`), thiếu ảnh (`422 MISSING_IMAGE`), SV không tồn tại (`404`), GV điểm danh môn khác (`403`), SV chưa ghi danh hoặc trạng thái `Dropped` (`422 STUDENT_NOT_ENROLLED`), SV chưa có vector 512 (`422 MISSING_VECTOR_512`) | Từ chối đúng mã lỗi |
| `CL2-A11` | `POST /attendance/face` | Giá trị biên HTTP: `0.3999` (`422`, **không lưu DB**), `0.4000` (`201`, lưu DB), trùng `uuid` (`200 created=False`), Face Service lỗi (`503`, **không lưu DB**), không thấy mặt (`422`, **không lưu DB**) | Xác minh sạch DB khi nhận diện thất bại |

---

## 3. Báo cáo chi tiết: Lúc đầu FAIL chỗ nào, vì sao FAIL và đã FIX như thế nào

### 3.1. Tổng hợp kết quả trước & sau khi fix
- **Lần chạy đầu tiên (trên source nguyên trạng):** **35 PASSED / 1 FAILED** (tổng 36 test case trong `10.29s`).
  - Toàn bộ 34 ca kiểm thử chức năng CRUD, ảnh 512D (`mbf`/`r50`), chống trùng ảnh (SHA-256) & chống trùng khuôn mặt (vector 512), rollback khi lỗi, RBAC, xóa mềm, điểm danh khuôn mặt và giá trị biên ngưỡng `0.3999` / `0.4000` / `0.4001`: **PASSED (34/34)**.
  - Ca kiểm tra `PUT /students/{id}` JSON gửi `face_embedding_512_model`: **PASSED** (server đã từ chối hợp lệ).
  - Duy nhất **1 ca FAILED**: `test_bug_cl2_01_post_and_put_student_should_not_leak_sensitive_fields` → phát hiện lỗi bảo mật thật **`BUG-CL2-01`**.
- **Lần chạy sau khi fix trên nhánh `dev-thuy`:** **36/36 PASSED** (xanh 100%, không còn rò rỉ trường nhạy cảm trên bất kỳ API CRUD sinh viên nào).

### 3.2. Chi tiết lỗi đã phát hiện & cách fix

| Mã phát hiện | Test case FAIL ban đầu | Nguyên nhân gốc rễ (Vì sao FAIL) | Cách đã fix trên `dev-thuy` |
|---|---|---|---|
| **`BUG-CL2-01`** *(Bảo mật – High, ĐÃ FIX)* | `test_bug_cl2_01_post_and_put_student_should_not_leak_sensitive_fields` (và request `02.1`, `03.1` trên Postman) — Response của `POST /api/v1/students` và `PUT /api/v1/students/{student_id}` vẫn trả kèm 3 trường nhạy cảm `checkin_password`, `face_embedding`, `face_embedding_512` | Trước đó nhóm mới sửa `GET /students` và `GET /students/{student_id}` (theo `BUG-STU-SUB-003`) sang `to_public_dict()`, nhưng bỏ sót 2 hàm `create_student()` (dòng 861) và `update_student()` (dòng 1023) trong `server/app/routes.py` nên vẫn gọi `student.to_dict()` và `updated.to_dict()`. | Đổi `"student": student.to_dict()` → `"student": student.to_public_dict()` trong `create_student()` (`POST /students`) và `"student": updated.to_dict()` → `"student": updated.to_public_dict()` trong `update_student()` (`PUT /students/{student_id}`) tại `server/app/routes.py`, đồng bộ schema trả về `StudentPublic` trong `docs/openapi.yml`. |
| **`SEC-CL2-03`** *(Cảnh báo cấu hình triển khai)* | Kiểm tra cấu hình `FaceMatchingService` | Header `X-Mock-Face-Matching` mặc định đang bật (chỉ tắt khi đặt `DISABLE_MOCK_FACE_HEADER=true`). Nếu triển khai môi trường thật mà quên đặt biến này, client có thể giả lập điểm nhận diện. | Giữ nguyên hỗ trợ trong môi trường test tự động; khuyến nghị bắt buộc đặt `DISABLE_MOCK_FACE_HEADER=true` trong `.env` khi triển khai production/staging. |

---

## 4. Hướng dẫn chạy kiểm chứng (Docker + Postman)

### Chạy `pytest` trong Docker (Windows PowerShell – dùng `docker.exe`)
```powershell
cd D:\Project_HKDN-main\Project_HKDN-main
docker.exe restart hkdn_api
Start-Sleep -Seconds 3
docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 hkdn_api python -m pytest tests/test_api_cluster2_students_face.py -v
```
*(Kết quả kỳ vọng sau khi fix `BUG-CL2-01`: **36 passed in ~10s** — toàn bộ 36/36 ca đều xanh!)*

### Test thủ công khi tắt Face Service (chứng minh không lưu điểm danh sai)
```powershell
docker.exe stop face-recognition-service
# Gọi POST /api/v1/attendance/face (không dùng X-Mock-Face-Matching) với SV đã có vector 512 -> nhận 503 và không tạo bản ghi checkin_history
docker.exe start face-recognition-service
```
