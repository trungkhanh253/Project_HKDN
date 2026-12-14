# Báo cáo Kiểm thử API – Cụm 6 (Bùi Văn Trọng)

- **Phạm vi:** 7 API Đồng bộ Offline–Online 2 chiều, Nhập hàng loạt CSV & Quản lý danh bạ Admin (STT 35–41) *(Báo cáo 13 API mới tích hợp Mục 3, 4, 5 xem tại `docs/api_test_report_muc_3_4_5_trong.md`)*
- **Nhánh Git:** `dev-trong` (đã đồng bộ `origin/main`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_trong_api_35_41.py` (**7/7 cụm kịch bản PASSED**)
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/VanTrong_API_35_41.postman_collection.json` (**27/27 requests PASSED**, kèm 5 tệp mẫu tại `docs/postman/csv_samples/`)

---

## 1. Danh sách 7 API thuộc phạm vi kiểm thử (Phân theo 3 nhóm chức năng)

### 1.1. Nhóm Đồng bộ Offline–Online 2 chiều (4 API: STT 35–38)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 35 | `POST` | `/api/v1/sync/push` | Đồng bộ đa bảng từ Android lên Server, giải quyết xung đột theo mốc thời gian mới hơn (LWW), gửi đúp cùng UUID, phân quyền RBAC theo môn, rollback toàn bộ gói khi lỗi khóa ngoại hoặc ảnh khuôn mặt hỏng |
| 36 | `GET` | `/api/v1/sync/pull` | Kéo dữ liệu đồng bộ theo cả 2 chế độ `after_seq` (gom 6 bảng) và `since_seq` (danh sách phẳng theo trình tự thời gian), phân trang `limit`, nhận diện bản ghi xóa mềm (`deleted_at`), lọc RBAC theo giảng viên |
| 37 | `POST` | `/api/v1/sync/pull` | Kéo đồng bộ qua body JSON, tương đương `GET /sync/pull`, chặn JSON sai cú pháp hoặc sai kiểu mảng (`400`), kiểm tra biên `after_seq`/`limit` (`422`) |
| 38 | `GET` | `/api/v1/sync/status` | Kiểm tra trạng thái đồng bộ và mốc `latest_seq` hiện tại trên máy chủ, kiểm tra xác thực (`401`) |

### 1.2. Nhóm Nhập dữ liệu hàng loạt CSV (1 API: STT 39)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 39 | `POST` | `/api/v1/import/csv` | Nhập hàng loạt qua hàng đợi nền (`202 Accepted` + `job_id`), đọc tiếng Việt có dấu kèm UTF-8 BOM, bảo toàn số `0` đầu SĐT, băm mật khẩu điểm danh, chặn file rỗng (`400`) và chặn giảng viên thường tự nâng quyền `SUPER_ADMIN` (`403`) |

### 1.3. Nhóm Quản lý & Phân quyền Danh bạ Admin (2 API: STT 40–41)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 40 | `GET` | `/api/v1/admins` | Danh sách tài khoản quản trị: `SUPER_ADMIN` xem toàn trường, Giảng viên thường chỉ thấy đúng bản ghi của chính mình, tìm kiếm tiếng Việt `q`, sắp xếp an toàn chống SQL Injection, biên `limit`/`offset` (`422`), ẩn hoàn toàn `password` |
| 41 | `GET` | `/api/v1/admins/{admin_id}` | Chi tiết hồ sơ quản trị viên: xem chính mình (`200`), chặn giảng viên xem hồ sơ người khác hoặc dò quét ID (`403`), `SUPER_ADMIN` tra mã không tồn tại (`404`) |

---

## 2. Ma trận Test Case (Sắp xếp theo từng Nhóm & theo thứ tự API 35 → 41)

### A. Nhóm Đồng bộ Offline–Online 2 chiều (API 35 → API 38)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `CL6-01` | `[API 35]` `POST /sync/push` | Đẩy đồng bộ nhiều bảng cùng lúc (Môn học + Sinh viên + Ghi danh + Điểm danh) | `200 OK`, cấp `seq` mới tăng dần cho từng bản ghi | **PASS** |
| `CL6-02` | `[API 35]` `POST /sync/push` | Xung đột 2 máy sửa cùng 1 sinh viên khi mất mạng (Last-Write-Wins) & gửi đúp cùng `uuid` | Giữ bản có `updated_at` mới hơn, bỏ qua bản cũ (`skipped`), không sinh bản ghi trùng | **PASS** |
| `CL6-03` | `[API 35]` `POST /sync/push` | Giao dịch khép kín (Rollback) khi gói đồng bộ có 1 mục sai khóa ngoại hoặc ảnh khuôn mặt sinh viên mới bị hỏng | Hủy sạch toàn bộ gói, trả mã lỗi `409` / `422`, không lưu dữ liệu nửa vời | **PASS** |
| `CL6-04` | `[API 35]` `POST /sync/push` | Phân quyền RBAC: Giảng viên cố đẩy sửa môn người khác hoặc tự nâng vai trò lên `SUPER_ADMIN` | Chặn ngay với mã `403 FORBIDDEN` | **PASS** |
| `CL6-05` | `[API 36]` `GET /sync/pull` | Kéo đồng bộ theo `after_seq` (6 bảng), theo `since_seq` (phẳng), phân trang `limit` & đồng bộ xóa mềm (`deleted_at != null`) | Không sót, không trùng giữa các trang, nhận diện đúng lệnh xóa mềm | **PASS** |
| `CL6-06` | `[API 37]` `POST /sync/pull` | Kéo đồng bộ qua body JSON hợp lệ (`200`), gửi JSON sai cú pháp hoặc gửi mảng `[1,2,3]` (`400`), `after_seq` âm (`422`) | Không văng lỗi `500`, bắt đúng lỗi `400` và `422` | **PASS (Đã Fix)** |
| `CL6-07` | `[API 38]` `GET /sync/status` | Kiểm tra thiếu token (`401`) và lấy mốc `latest_seq` chuẩn trước/sau khi đồng bộ (`200`) | `status == "ok"`, `latest_seq` tăng đúng sau mỗi lượt ghi | **PASS** |

### B. Nhóm Nhập dữ liệu hàng loạt CSV (API 39)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `CL6-08` | `[API 39]` `POST /import/csv` | Thiếu file / file rỗng (`400`); nhập CSV tiếng Việt UTF-8 BOM hợp lệ (`202` + `job_id`), giữ số `0` đầu SĐT & bảo toàn mật khẩu điểm danh khi Android kéo `/sync/pull` | Tác vụ nền xử lý chuẩn tiếng Việt, mật khẩu được băm chuẩn trước khi lưu | **PASS (Đã Fix)** |
| `CL6-09` | `[API 39]` `POST /import/csv` | Giảng viên thường (`ADMIN`) cố tải CSV loại `admin` hoặc chứa cột nâng quyền `SUPER_ADMIN` / môn người khác | Chặn ngay tại tầng HTTP với mã `403 FORBIDDEN` trước khi đẩy vào hàng đợi | **PASS (Đã Fix)** |

### C. Nhóm Quản lý & Phân quyền Danh bạ Admin (API 40 → API 41)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `CL6-10` | `[API 40]` `GET /admins` | Chưa đăng nhập (`401`); `SUPER_ADMIN` xem toàn danh sách & ẩn trường `password` (`200`) | Đúng mã HTTP, không lộ mật khẩu/token | **PASS** |
| `CL6-11` | `[API 40]` `GET /admins` | Giảng viên thường (`ADMIN`) gọi danh sách chỉ thấy đúng 1 bản ghi của bản thân | `200 OK`, `total == 1`, cô lập dữ liệu cá nhân | **PASS** |
| `CL6-12` | `[API 40]` `GET /admins` | Tìm kiếm tiếng Việt `q`, sắp xếp `sort`, chống chèn cột ảo/SQLi và kiểm tra biên `limit=0`, `-5`, `offset=-1` | Trả đúng kết quả (`200`), cột lạ tự fallback an toàn, biên âm/0 trả `422` | **PASS** |
| `CL6-13` | `[API 41]` `GET /admins/{id}` | Giảng viên xem chính mình (`200`), cố xem ID người khác hoặc dò ID ảo (`403`); `SUPER_ADMIN` tra ID ảo (`404`) | Chặn quyền trước khi tra cứu DB chống dò quét ID | **PASS** |

---

## 3. Kết quả chạy thực tế & Các lỗi phát hiện đã khắc phục

- **Kết quả chạy `pytest` (`test_trong_api_35_41.py`):** **`7/7 cụm kịch bản PASSED (100%)`**.
- **Kết quả chạy Postman qua Newman CLI (`VanTrong_API_35_41.postman_collection.json`):** **`27/27 requests, 29/29 assertions PASSED`** (0 Failed).
- **Các lỗi thực tế phát hiện trong quá trình kiểm thử và đã khắc phục:**

| Mã bug | Vị trí / API | Mô tả vấn đề (đã tái hiện trước khi fix) | Cách đã khắc phục |
|---|---|---|---|
| **`BUG-CL6-01`** *(Bảo mật – High)* | `[API 39]` `POST /api/v1/import/csv` (`routes.py` & `tasks.py`) | Endpoint chỉ kiểm tra đăng nhập mà chưa kiểm tra vai trò theo loại CSV: Giảng viên thường có thể tải file CSV loại `admin` ghi `role=SUPER_ADMIN` hoặc gán sinh viên vào môn của giảng viên khác. | Chặn `403 FORBIDDEN` ngay ở API nếu tài khoản không phải `SUPER_ADMIN` mà import loại `admin`/`subject` hoặc chỉ định môn học không thuộc quyền phụ trách; đồng thời kiểm tra lại quyền chủ sở hữu bên trong worker. |
| **`BUG-CL6-02`** *(Nhất quán dữ liệu – Major)* | `[API 39 -> 36]` `POST /api/v1/import/csv` $\rightarrow$ `GET /api/v1/sync/pull` (`tasks.py`) | Sinh viên nhập qua CSV có cột `checkin_password` bị lưu dạng văn bản thô chưa băm, khiến tầng lọc an toàn của `/sync/pull` xóa bỏ mật khẩu khi Android kéo dữ liệu về. | Chuẩn hóa băm mật khẩu điểm danh (`PBKDF2-SHA256`) ngay khi xử lý dòng CSV trong `tasks.py`. |
| **`BUG-CL6-03`** *(Xử lý lỗi – Medium)* | `[API 37]` `POST /api/v1/sync/pull` (`routes.py`) | Gửi body JSON dạng danh sách `[1, 2, 3]` làm máy chủ văng lỗi `500`; gửi JSON hỏng cú pháp lại bị lờ đi và trả `200 OK` thay vì báo lỗi. | Kiểm tra chặt cú pháp JSON và bắt buộc body (nếu gửi kèm) phải là đối tượng JSON `{...}`, trả `400 INVALID_JSON` khi sai định dạng. |

---

## 4. Hướng dẫn chạy kiểm chứng

### 4.1. Chạy `pytest`
```powershell
python -m pytest server/tests/test_trong_api_35_41.py -v
# Hoặc trên Docker:
docker compose exec api pytest tests/test_trong_api_35_41.py -v
```

### 4.2. Chạy kiểm thử trên Postman / Newman CLI
1. Mở Postman -> **Import** file `docs/postman/VanTrong_API_35_41.postman_collection.json`.
2. Trong các request upload CSV, trỏ file mẫu tương ứng trong thư mục `docs/postman/csv_samples/` (hoặc chạy tự động bằng Newman CLI từ thư mục gốc repo với `--working-dir .`).
