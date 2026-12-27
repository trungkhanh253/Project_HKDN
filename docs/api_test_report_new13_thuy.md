# Báo cáo Kiểm thử 13 API Mới (+ 3 API Auth Student) – Đỗ Thị Thanh Thùy

- **Phạm vi:** 13 API mới đầu tiên trong `HKDN_Danh_sach_API_moi.docx` (Mục 1 + Mục 2) kèm 3 API Auth mở rộng cho Student (Mục 6) — tổng **16 API** dưới tiền tố `/api/v1`
- **Mục tiêu:** Kiểm thử độc lập từng API trên Docker + PostgreSQL + Redis thật để phát hiện bug tiềm ẩn trước khi bàn giao sang Nhóm 6 (QA/Tester)
- **Nhánh Git:** `dev-thuy` (đã merge `origin/main`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_api_new13_student_sessions_thuy.py` (17 kịch bản kiểm thử)
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/new13_student_sessions_thuy.postman_collection.json` (5 thư mục / 27 request)

---

## 1. Danh sách 16 API kiểm thử độc lập

### A. Mục 6 – 3 API Auth mở rộng cho Student (`server/app/routes.py`)
| STT | Method | Endpoint | Nội dung kiểm thử chính |
|---|---|---|---|
| A1 | `POST` | `/api/v1/auth/login` | Đăng nhập Student hợp lệ (`email`/`username`), sai MK (`401`), thiếu/sai kiểu (`422`), JSON hỏng (`400`), SV đã xóa mềm (`401`), không lộ trường nhạy cảm |
| A2 | `POST` | `/api/v1/auth/refresh` | Làm mới token qua header Bearer & JSON body, truyền nhầm access token (`401`), thiếu token (`401`), từ chối sau khi logout (`401`) |
| A3 | `GET` | `/api/v1/auth/me` | Trả đúng hồ sơ `student` không lộ trường nhạy cảm, chặn thiếu/sai/refresh token (`401`), không ảnh hưởng luồng Admin |

### B. Mục 1 – 8 API Student Account & Self-service (`server/app/student_routes.py`)
| STT | Method | Endpoint | Nội dung kiểm thử chính |
|---|---|---|---|
| 1 | `GET` | `/api/v1/students/{student_id}/account` | Trạng thái `NONE` / `ACTIVE`, phân quyền chỉ `SUPER_ADMIN` (GV & SV trả `403`, không token `401`), SV không tồn tại / xóa mềm (`404`) |
| 2 | `POST` | `/api/v1/students/{student_id}/account` | Cấp tài khoản (`201`), validate mật khẩu 6–128 ký tự / email / dư field (`422`), JSON lỗi (`400`), trùng SV/email/Admin (`409 ACCOUNT_CONFLICT`), RBAC (`403`) |
| 3 | `POST` | `/api/v1/students/{student_id}/account/reset-password` | Đặt lại mật khẩu (`200`), **xác minh token access & refresh cũ lập tức bị vô hiệu `401`**, mật khẩu mới login được, SV chưa có tài khoản (`404`), RBAC (`403`) |
| 4 | `GET` | `/api/v1/student/me` | Trả đúng hồ sơ SV + `login_email` + `iris_status`, không lộ dữ liệu nhạy cảm, chặn Admin/GV (`403`), thiếu token (`401`) |
| 5 | `PATCH` | `/api/v1/student/me` | Sửa `email`/`phone` (`200`), xóa về `null`, chặn sửa trường cấm (`full_name`, `student_id`, `password`) / body rỗng / email lỗi / ký tự điều khiển (`422`), không đổi `login_email`, chặn Admin/GV (`403`) |
| 6 | `GET` | `/api/v1/student/me/courses` | Chỉ trả môn có `enrollment_status="Enrolled"` và chưa xóa mềm, ẩn môn `Not Enrolled` & môn chưa ghi danh, phân trang, chặn Admin/GV (`403`) |
| 7 | `GET` | `/api/v1/student/me/history` | Chỉ trả lịch sử của chính SV (không lộ dữ liệu SV khác), lọc theo `subject_id`, phân trang, chặn Admin/GV (`403`) |
| 8 | `GET` | `/api/v1/student/me/sessions` | Chỉ hiện buổi đã mở (`opened_at != null`) mà SV nằm trong frozen roster, ẩn buổi `DRAFT`, đối chiếu `summary` & `denominator`, validate chặt tham số phân trang & bộ lọc (`422`), chặn Admin/GV (`403`) |

### C. Mục 2 – 5 API Attendance Sessions (`server/app/session_routes.py`)
| STT | Method | Endpoint | Nội dung kiểm thử chính |
|---|---|---|---|
| 9 | `GET` | `/api/v1/subjects/{subject_id}/sessions` | Danh sách phân trang (`page`/`page_size`), chặn tham số sai (`422`), RBAC GV chỉ xem môn mình (`403` môn khác, `403` Student, `404` môn không tồn tại) |
| 10 | `POST` | `/api/v1/subjects/{subject_id}/sessions` | Tạo buổi `DRAFT` (`201`), idempotent retry y hệt (`200`), trùng `session_id` khác nội dung (`409 SESSION_CONFLICT`), validate UUID/title/UTC offset/khoảng `<= 24h`/dư field (`422`), RBAC (`403`) |
| 11 | `POST` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/state` | Vòng đời `DRAFT -> OPEN -> CLOSED -> OPEN`, chặn mở trước giờ (`409 SESSION_IN_FUTURE`), chặn mở ngoài học kỳ (`409 OUTSIDE_SEMESTER`), chặn `DRAFT -> CLOSED` (`422`), optimistic lock `expected_version` (`409 SESSION_CONFLICT`), idempotent retry giữ nguyên version, RBAC & chéo môn (`403`/`404`) |
| 12 | `GET` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/roster` | Rỗng khi `DRAFT`, chốt danh sách SV `Enrolled` tại lần mở đầu, **chứng minh thêm SV sau khi mở không thay đổi frozen roster**, RBAC & chéo môn (`403`/`404`) |
| 13 | `GET` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/results` | Khớp `summary.roster_count` và tổng `counts`, mặc định `UNRECORDED`, RBAC & chéo môn (`403`/`404`) |

---

## 2. Kết quả chạy thực tế trước/sau khi fix & 2 Bug thật đã khắc phục trước khi bàn giao Nhóm 6

- **Lần chạy đầu tiên (trên source nguyên trạng):** **15 PASSED / 2 FAILED** (`17.17s`).
  - **15/15 ca PASSED:** Toàn bộ 14 kịch bản kiểm thử độc lập 16 API (đăng nhập/refresh/me Student, cấp & reset mật khẩu vô hiệu token cũ, tự xem/sửa hồ sơ, danh sách môn `Enrolled`, lịch sử, danh sách buổi, tạo/mở/đóng/mở lại phiên, kiểm tra `SESSION_IN_FUTURE`/`OUTSIDE_SEMESTER`/optimistic lock, đóng băng `roster`, thống kê `results`) và ca kiểm tra `updated_at` của `PATCH /student/me` (trigger PostgreSQL tự cập nhật `updated_at`) đều **PASSED**.
  - **2/2 ca săn bug FAILED → xác nhận 2 bug thật trên source hiện hành (`BUG-INT-01` & `BUG-INT-03`).**
- **Sau khi fix trên nhánh `dev-thuy`:** **17/17 PASSED (100%, 0 FAILED, 0 SKIPPED)**.

| Mã bug | Mức độ | API & Vị trí code | Bằng chứng FAIL ban đầu | Cách đã fix trên `dev-thuy` |
|---|---|---|---|---|
| **`BUG-INT-01`** *(ĐÃ FIX)* | **High** | `POST /students/{id}/account` (`student_routes.py`) & `POST /auth/login` (`routes.py`) | Tạo tài khoản với email có chữ hoa (`SV.Case.xxx@Example.COM` → `201`), sau đó:<br>1. Đăng nhập bằng chữ thường (`sv.case.xxx@example.com`) bị từ chối **`401 INVALID_CREDENTIALS`** (mong đợi `200`).<br>2. Tạo tài khoản cho sinh viên thứ 2 bằng cùng email chữ thường vẫn được **`201 Created`** (vượt qua `409 ACCOUNT_CONFLICT`)! | 1. Trong `student_routes.py`: chuẩn hóa `email.strip().lower()` khi tạo tài khoản và dùng `sa.func.lower(...)` khi kiểm tra trùng trên bảng `admin` và `student_accounts`.<br>2. Trong `routes.py` (`auth_login`): so khớp `db.func.lower(StudentAccount.email) == identifier.lower()`. |
| **`BUG-INT-03`** *(ĐÃ FIX)* | **Minor** | `GET /student/me/courses` & `GET /student/me/history` (`student_routes.py`) | Gửi `limit=0&offset=-1` vào `/student/me/courses` và `limit=-5&offset=-1` vào `/student/me/history` bị âm thầm kẹp giá trị và trả **`200 OK`** thay vì **`422 VALIDATION_ERROR`**, không nhất quán với `GET /student/me/sessions` và `GET /subjects/{id}/sessions`. | Trong `student_routes.py` (`_page`): kiểm tra chặt `limit` (`1..100`) và `offset` (`>= 0`, số nguyên hợp lệ), trả chuẩn **`422 VALIDATION_ERROR`** khi sai đầu vào. |

---

## 3. Lệnh chạy kiểm chứng trên Docker (Windows PowerShell)

```powershell
cd D:\Project_HKDN-main\Project_HKDN-main
docker.exe restart hkdn_api
Start-Sleep -Seconds 5
docker.exe exec hkdn_api flask db upgrade
docker.exe exec hkdn_api flask db current
docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 hkdn_api python -m pytest tests/test_api_new13_student_sessions_thuy.py -v
```
