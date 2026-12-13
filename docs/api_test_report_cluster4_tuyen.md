# Báo cáo Kiểm thử API – Cụm 4 (Minh Tuyên)

- **Phạm vi:** 6 API Điểm danh, Lịch sử điểm danh, Xóa mềm & Thống kê điểm danh (STT 23–28)
- **Nhánh Git:** `dev-tuyen` (đã đồng bộ `origin/main`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_minh_tuyen_api.py`
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/cluster4_attendance_tuyen.postman_collection.json`

---

## 1. Danh sách 6 API thuộc phạm vi kiểm thử

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 23 | `GET` | `/api/v1/health` | Kiểm tra trạng thái hoạt động của API Server (`200 OK`, `status = "healthy"`) |
| 24 | `POST` | `/api/v1/attendance` | Điểm danh hợp lệ, SV không tồn tại (`404`), chưa ghi danh (`422`), trùng UUID (`200`), gửi đồng thời, múi giờ VN & chuyển ngày `00:00`, tương thích client cũ |
| 25 | `GET` | `/api/v1/attendance` | Lấy danh sách điểm danh, lọc theo môn/ngày/SV, kiểm tra phân trang (`limit`, `offset`) |
| 26 | `GET` | `/api/v1/checkins` | Lịch sử điểm danh (Web), lọc theo môn/SV/khoảng ngày, phân trang biên (`422`), kiểm tra xác thực (`401`) |
| 27 | `DELETE` | `/api/v1/checkins/{checkin_id}` | Xóa mềm lượt điểm danh (`204`), xóa lại hoặc xóa ID không tồn tại (`404`), kiểm tra xác thực (`401`) |
| 28 | `GET` | `/api/v1/subjects/{subject_id}/attendance-summary` | Thống kê điểm danh theo môn & lịch học, đối chiếu PostgreSQL, kiểm tra cập nhật số liệu sau khi xóa mềm, môn không tồn tại (`404`) |

---

## 2. Ma trận Test Case (Phủ đủ 15 nội dung tài liệu + ca biên)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `CL4-01` | `GET /health` | Gọi kiểm tra tình trạng server | `200 OK`, `status == "healthy"` | **PASS** |
| `CL4-02` | `POST /attendance` | Điểm danh hợp lệ (SV đã ghi danh môn) | `201 Created`, `created == true` | **PASS** |
| `CL4-03` | `POST /attendance` | Điểm danh sinh viên không tồn tại | `404 Not Found` | **PASS** |
| `CL4-04` | `POST /attendance` | Điểm danh sinh viên chưa ghi danh môn học | `422 Unprocessable Entity` | **PASS** |
| `CL4-05` | `POST /attendance` | Điểm danh bằng UUID trùng (gửi 2 lần liên tiếp) | Lần 1: `201`; Lần 2: `200` (`already_exists`) | **PASS** |
| `CL4-06` | `POST /attendance` | Gửi đồng thời 5 request **khác UUID** | Cả 5 request trả `201 Created` | **PASS** |
| `CL4-07` | `POST /attendance` | Gửi đồng thời 5 request **cùng 1 UUID** | 1 request `201`, 4 request `200`, không lỗi `500` | **XFAIL (Bug Server)** |
| `CL4-08` | `POST /attendance` | Múi giờ Việt Nam (UTC+7) & ranh giới chuyển ngày `23:59:59` -> `00:00:00` | Lưu và trả về đúng ngày/giờ theo từng mốc | **PASS** |
| `CL4-09` | `POST /attendance` | Tương thích client cũ (không truyền trường `uuid`) | `201 Created`, server tự xử lý bình thường | **PASS** |
| `CL4-10` | `POST /attendance` | Ca biên: thiếu trường bắt buộc | `422 Unprocessable Entity` | **PASS** |
| `CL4-11` | `GET /attendance` & `GET /checkins` | Lọc theo `subject_id`, `student_id`, ngày; phân trang `limit`/`offset`; truyền `limit=abc` hoặc `date_from > date_to` | Trả đúng dữ liệu (`200`); tham số sai trả `422` | **PASS** |
| `CL4-12` | `DELETE /checkins/{id}` | Xóa mềm lượt điểm danh (`204`), xóa lại lần 2 & xóa ID không tồn tại (`404`) | Lần 1: `204`; Lần 2 & ID ảo: `404` | **PASS** |
| `CL4-13` | `GET /checkins` & `DELETE` | Gọi API khi chưa đăng nhập (không có Bearer Token) | `401 Unauthorized` | **PASS** |
| `CL4-14` | `GET /subjects/{id}/attendance-summary` | Thống kê theo lịch học (Thứ 5), đối chiếu PostgreSQL và kiểm tra cập nhật sau khi xóa mềm 1 lượt | Trước xóa: `present_count = 2`; Sau xóa: `present_count = 1`, `absent_count = 1` | **PASS** |
| `CL4-15` | `GET /subjects/{id}/attendance-summary` | Ca biên: truy vấn môn học không tồn tại | `404 Not Found` | **PASS** |

---

## 3. Kết quả chạy thực tế & Lỗi phát hiện trên source hiện tại

- **Kết quả chạy `pytest` trên Docker (`hkdn_api` + `hkdn_postgres`):** **`14 passed, 1 xfailed`** trong `2.64s` (exit code `0`).
- **Kết quả chạy Postman Collection Runner:** **`14/14 Passed`** (0 Failed, 0 Errors, chạy tự động qua thư mục `00. Setup` tạo dữ liệu mẫu).
- **1 lỗi thật phát hiện trên Backend:**

| Mã bug | Vị trí / API | Mô tả vấn đề (đã tái hiện thực tế) | Đề xuất cách fix |
|---|---|---|---|
| **`BUG-CL4-01`** *(Concurrency – Major)* | `POST /api/v1/attendance` (`CheckinRepository.record_checkin`) | Khi gửi đồng thời 5 request có **cùng 1 `uuid`** vào cùng một thời điểm, backend chưa xử lý xung đột (race condition) lúc ghi trùng `uuid` xuống PostgreSQL, dẫn đến có request bị văng **`HTTP 500`** (thực tế trả về `[200, 200, 200, 201, 500]`). | Bắt `IntegrityError` khi `commit()` trùng `uuid`, thực hiện `rollback()` và truy vấn lại bản ghi đã tồn tại để trả về `200 already_exists` thay vì `500`. |

---

## 4. Hướng dẫn chạy kiểm chứng

### 4.1. Chạy `pytest` trong Docker (Windows PowerShell)
```powershell
docker compose exec api pytest tests/test_minh_tuyen_api.py -v
```

### 4.2. Chạy kiểm thử trên Postman
1. Mở Postman -> **Import** file `docs/postman/cluster4_attendance_tuyen.postman_collection.json`.
2. Chuột phải vào Collection -> **Run collection** -> bấm **Run** (Collection tự động đăng nhập, tạo sinh viên/môn học mẫu, chạy cả 6 API và chấm PASS/FAIL).
