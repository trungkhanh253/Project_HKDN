# Báo cáo Kiểm thử API – Cụm 5 (Phạm Trọng Linh)

- **Phạm vi:** 6 API Quản lý người nhận email, Gửi báo cáo điểm danh & Theo dõi tác vụ nền (STT 29–34)
- **Nhánh Git:** `dev-linh` (đã đồng bộ `origin/main`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_api_cluster5_email_jobs.py`
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/cluster5_email_jobs_linh.postman_collection.json`

---

## 1. Danh sách 6 API thuộc phạm vi kiểm thử

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 29 | `GET` | `/api/v1/subjects/{subject_id}/email-recipients` | Phân trang biên, RBAC Giảng viên vs Super Admin, ẩn email đã xóa mềm, không lộ trường nhạy cảm |
| 30 | `POST` | `/api/v1/subjects/{subject_id}/email-recipients` | Validate email/kiểu dữ liệu, chuẩn hóa lowercase, chặn trùng `409`, cùng email khác môn, khôi phục xóa mềm |
| 31 | `PUT` | `/api/v1/subjects/{subject_id}/email-recipients/{email_id}` | Sửa tên/email/`is_selected`, chống trùng `409`, chặn sửa chéo môn `404`, RBAC `403` |
| 32 | `DELETE` | `/api/v1/subjects/{subject_id}/email-recipients/{email_id}` | Xóa mềm `204`, xóa lần 2 `404`, chặn xóa chéo môn `404`, đồng bộ `deleted_at` qua `/sync/pull` |
| 33 | `POST` | `/api/v1/subjects/{subject_id}/send-report` | Kiểm tra người nhận `409`, lọc ngày `422`, gửi nhiều người nhận, môn rỗng, đối chiếu DB, SMTP/Worker/Redis |
| 34 | `GET` | `/api/v1/jobs/{job_id}` | Vòng đời `queued`/`started`/`finished`/`failed`, Job không tồn tại `404`, kiểm tra quyền truy cập Job của người khác |

---

## 2. Ma trận Test Case (Gồm 16 mục gợi ý + các ca mở rộng)

### A. Kiểm thử nghiệp vụ SMTP & Vòng đời tác vụ nền (Unit / Mock)

| Mã ca | Kịch bản kiểm thử | Kết quả mong đợi |
|---|---|---|
| `CL5-U01` | Gửi báo cáo SMTP thành công cho nhiều người nhận (`is_selected=True`) | Gọi `starttls`/`login`/`send_message`, `sent_count == 2`, `smtp_status == "sent"`, nội dung chứa đúng `total_enrollments` và `total_checkins` |
| `CL5-U02` | Gửi báo cáo khi môn chưa có dữ liệu điểm danh | `total_checkins == 0`, `sent_count == 1`, `smtp_status == "sent"` |
| `CL5-U03` | SMTP sai username / password (`SMTPAuthenticationError`) | Ném `RuntimeError("smtp_error: ...")` để RQ đánh dấu job `failed` |
| `CL5-U04` | SMTP timeout / mất kết nối (`TimeoutError`, `ConnectionRefusedError`) | Ném `RuntimeError("smtp_error: ...")` để RQ đánh dấu job `failed` |
| `CL5-U05` | Môn học không tồn tại trong tác vụ nền | Ném `ValueError` để RQ đánh dấu job `failed` |
| `CL5-U06` | Vòng đời trạng thái `GET /jobs/{job_id}`: `queued`, `started`, `finished`, `failed` | Trả đúng JSON: `finished` có `result` (`error=null`), `failed` có `error` (`result=null`), `queued`/`started` có cả hai `null` |

### B. Kiểm thử API HTTP trực tiếp trên Server Docker + PostgreSQL + Redis + Worker

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi |
|---|---|---|---|
| `CL5-A01` | `GET /email-recipients` | Không token / token sai (`401`), môn không tồn tại (`404`), GV xem môn người khác (`403`), GV xem môn mình & Super Admin xem mọi môn (`200`) | Đúng mã HTTP & phân quyền |
| `CL5-A02` | `GET /email-recipients` | Phân trang biên `limit=0`, `-1`, `501`, `abc`, `offset=-1` (`422`); phân trang 2 trang `limit=1` không trùng/mất; không lộ trường nhạy cảm | Đúng phân trang & bảo mật |
| `CL5-A03` | `POST /email-recipients` | Chuẩn hóa khoảng trắng + chữ hoa, trùng email không phân biệt hoa thường (`409`), thêm cùng email sang môn khác (`201`), xóa mềm rồi thêm lại để khôi phục (`201`) | Đúng nghiệp vụ & khôi phục sạch |
| `CL5-A04` | `POST /email-recipients` | Không token (`401`), GV thêm môn người khác (`403`), JSON hỏng (`400`), thiếu `email_address` / sai định dạng / `is_selected` sai kiểu (`422`) | Từ chối đúng mã lỗi |
| `CL5-A05` | `PUT /email-recipients/{id}` | Sửa hợp lệ (`200`), cố nhét `subject_id` khác không đổi môn, sửa trùng email khác (`409`), sai định dạng (`422`), `email_id` chéo môn (`404`), RBAC (`403`) | Đúng nghiệp vụ & chặn chéo môn |
| `CL5-A06` | `DELETE /email-recipients/{id}` | Xóa mềm (`204`), xóa lần 2 & `PUT` sau khi xóa (`404`), xóa chéo môn (`404`), RBAC (`403`), kiểm tra `/sync/pull` trả `deleted_at != null` | Xóa mềm đồng bộ chuẩn |
| `CL5-A07` | `POST /send-report` | Không token (`401`), môn không tồn tại (`404`), GV gửi môn người khác (`403`), không có người nhận được chọn (`409 NO_RECIPIENTS`), sai ngày / `date_from > date_to` (`422`), JSON lỗi (`400`) | Chặn đủ lỗi đầu vào |
| `CL5-A08` | `POST /send-report` | Gửi báo cáo cho **nhiều người nhận** (2 selected, 1 unselected) → `202` + `job_id` → poll `GET /jobs/{job_id}` đối chiếu `recipient_count=2`, `total_enrollments=1`, `total_checkins=2` khớp DB | Số liệu báo cáo khớp 100% PostgreSQL |
| `CL5-A09` | `POST /send-report` | Gửi báo cáo cho môn **không có dữ liệu điểm danh** (body rỗng) → `202` → job `finished` với `total_checkins=0` | Xử lý tốt trường hợp rỗng |
| `CL5-A10` | `GET /jobs/{job_id}` | Không token / token sai (`401`), `job_id` không tồn tại (`404 JOB_NOT_FOUND` định dạng JSON) | Đúng hợp đồng lỗi |

---

## 3. Báo cáo chi tiết: Lúc đầu FAIL chỗ nào, vì sao FAIL và đã FIX như thế nào

### 3.1. Tổng hợp kết quả trước & sau khi fix
- **Lần chạy đầu tiên (trên source nguyên trạng):** **20 PASSED / 5 FAILED** (tổng 25 test case trong `47.24s`).
  - 20/20 ca nghiệp vụ chuẩn, phân quyền CRUD người nhận, phân trang biên, chuẩn hóa email, khôi phục xóa mềm, đồng bộ xóa mềm `/sync/pull`, đối chiếu số liệu PostgreSQL: **PASSED**.
  - 5/5 ca kiểm thử lỗi (`test_bug_cl5_01` → `test_bug_cl5_05`): **FAILED**, chỉ ra **5 lỗi thật** trên server.
- **Lần chạy sau khi fix (trên nhánh `dev-linh`, đã cập nhật `docs/openapi.yml`):** **25/25 PASSED** (cộng thêm **5/5 PASSED** cho 5 API Exceptions mới → tổng **30/30 PASSED**).

### 3.2. Chi tiết từng lỗi (FAIL ban đầu → Nguyên nhân → Cách fix)

| Mã bug | Test case FAIL ban đầu | Nguyên nhân gốc rễ (Vì sao FAIL) | Cách đã fix trên `dev-linh` |
|---|---|---|---|
| **`BUG-CL5-01`** *(Bảo mật – High)* | `test_bug_cl5_01_lecturer_cannot_access_other_users_job_idor` — Giảng viên gọi `GET /api/v1/jobs/{job_id}` của Super Admin vẫn nhận `200 OK` và lộ danh sách email/số liệu môn người khác | Trong `server/app/routes.py`, `GET /jobs/{job_id}` chỉ gắn `@require_auth` (chỉ kiểm tra đã đăng nhập) mà không lưu thông tin chủ sở hữu job khi enqueue và không kiểm tra quyền truy cập theo vai trò (`SUPER_ADMIN` vs `ADMIN`). | 1. Khi `queue.enqueue(...)` ở `POST /subjects/{subject_id}/send-report` và `POST /import/csv`, lưu kèm `meta={"owner_admin_id", "subject_id", "job_type"}`.<br>2. Trong `GET /jobs/{job_id}`, nếu không phải `SUPER_ADMIN`, kiểm tra `owner_admin_id == current_admin.admin_id` hoặc môn `subject_id` thuộc quyền phụ trách của giảng viên; nếu không khớp trả **`403 FORBIDDEN`**. |
| **`BUG-CL5-02`** *(Nghiệp vụ – Major)* | `test_bug_cl5_02_smtp_auth_failure_should_fail_job_not_swallow_exception` — SMTP sai mật khẩu/timeout nhưng task không ném lỗi, RQ đánh dấu job `finished` | Trong `server/app/tasks.py` (`send_attendance_report_task`), khối `except Exception` nuốt lỗi SMTP vào chuỗi `smtp_status = "smtp_error: ..."` rồi `return` bình thường, khiến RQ hiểu nhầm là tác vụ chạy thành công (`finished`). | Ném `RuntimeError(f"smtp_error: {str(exc)}") from exc` khi gửi SMTP thất bại để RQ tự động đánh dấu Job là **`failed`** và lưu nguyên nhân vào trường `error`. Đồng bộ lại `test_u03`, `test_u04` kiểm tra `pytest.raises(RuntimeError)`. |
| **`BUG-CL5-03`** *(Nghiệp vụ – Medium)* | `test_bug_cl5_03_report_email_should_include_csv_attachment` — Email gửi đi có `0` file đính kèm | `send_attendance_report_task` trong `server/app/tasks.py` chỉ tạo nội dung văn bản thuần gồm 3 dòng thống kê tóm tắt (`total_enrollments`, `total_checkins`), chưa xuất danh sách điểm danh chi tiết thành file báo cáo đính kèm. | Sinh tệp CSV mã hóa **UTF-8 BOM** (`attendance_report_{subject_id}.csv`) gồm các cột `checkin_id, student_id, student_name, subject_id, checkin_date, checkin_time`, đính kèm qua `msg.add_attachment(..., maintype="text", subtype="csv")` và bổ sung `attachment_filename` trong kết quả job. |
| **`BUG-CL5-04`** *(Hạ tầng – Medium)* | `test_bug_cl5_04_redis_down_on_get_job_should_return_503_not_404` — Khi Redis mất kết nối, `GET /jobs/{job_id}` trả `404 JOB_FETCH_ERROR` | `get_job_status` bắt mọi ngoại lệ ngoài `NoSuchJobError` bằng `except Exception` và trả cứng HTTP `404`; đồng thời `POST /send-report` và `POST /import/csv` không bọc lỗi Redis nên văng `500`. | Đổi nhánh lỗi kết nối hàng đợi trên `GET /jobs/{job_id}` sang **`503 JOB_QUEUE_UNAVAILABLE`** (chỉ trả `404 JOB_NOT_FOUND` khi `NoSuchJobError`), đồng thời bọc `try/except` trả **`503 JOB_QUEUE_UNAVAILABLE`** cho `POST /send-report` và `POST /import/csv`. |
| **`BUG-CL5-05`** *(Crash – Critical)* | `test_bug_cl5_05_send_report_with_date_filter_should_not_crash_500` — Truyền `date_from`/`date_to` vào `POST /send-report` bị crash `500 INTERNAL_SERVER_ERROR` | `server/app/routes.py` gọi `date.fromisoformat(...)` để kiểm tra ngày nhưng ban đầu thiếu `date` trong dòng `from datetime import ...` (`NameError: name 'date' is not defined`). | Bổ sung `date` vào `from datetime import datetime, timezone, timedelta, date` (đã đồng bộ từ `main` và kiểm chứng trả `202` với ngày hợp lệ, `422` với ngày sai định dạng). |

### 3.3. Cập nhật tài liệu OpenAPI (`docs/openapi.yml`)
- Cập nhật `POST /subjects/{subject_id}/send-report`: `requestBody.required: false`, bổ sung mô tả đính kèm CSV, hành vi job `failed` khi SMTP lỗi và mã lỗi `503 JOB_QUEUE_UNAVAILABLE`.
- Cập nhật `GET /jobs/{job_id}`: bổ sung mô tả phân quyền RBAC (`403 FORBIDDEN`), chuẩn hóa `404 JOB_NOT_FOUND` và `503 JOB_QUEUE_UNAVAILABLE`.
- Bổ sung đầy đủ 4 schema & 5 endpoint **Remote Attendance Exceptions** (`/student/me/exceptions`, `/subjects/{subject_id}/exceptions`, `.../evidence`, `.../decision`) theo hợp đồng Nhóm 2.

---

## 4. Hướng dẫn chạy kiểm chứng (Docker + Postman + Test tắt Worker/Redis)

### 4.1. Chạy `pytest` trong Docker (Windows PowerShell – dùng `docker.exe`)
```powershell
cd D:\Project_HKDN-main\Project_HKDN-main
docker.exe compose up -d --build worker
docker.exe exec -e TEST_ADMIN_EMAIL=admin@hkdn.edu.vn -e TEST_ADMIN_PASSWORD=admin123 hkdn_api python -m pytest tests/test_api_cluster5_email_jobs.py -v
```
*(Kỳ vọng trên source nguyên trạng: toàn bộ **20 ca nghiệp vụ & vòng đời đều PASSED**, đúng **5 ca `test_bug_cl5_01..05` báo FAILED** đỏ làm bằng chứng cho 5 bug thật đã phát hiện ở mục 3.)*

### 4.2. Kiểm thử thủ công khi Worker / Redis tắt (bổ sung ảnh chụp bằng chứng)
```powershell
# 1. Test Worker tắt -> Job phải đứng ở trạng thái 'queued', bật lại Worker -> chuyển 'finished'
docker.exe stop hkdn_worker
# Gọi POST /api/v1/subjects/{subject_id}/send-report trên Postman -> lấy job_id -> gọi GET /api/v1/jobs/{job_id} thấy status="queued"
docker.exe start hkdn_worker
# Chờ 2-3 giây gọi lại GET /api/v1/jobs/{job_id} thấy status="finished"

# 2. Test Redis tắt -> ghi nhận lỗi thực tế (500 trên send-report, 404 nhầm trên GET /jobs/{id} -> bằng chứng BUG-CL5-04)
docker.exe stop hkdn_redis
# Gọi thử trên Postman rồi bật lại ngay:
docker.exe start hkdn_redis
```
