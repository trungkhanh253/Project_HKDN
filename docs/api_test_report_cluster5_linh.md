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
| `CL5-U03` | SMTP sai username / password (`SMTPAuthenticationError`) | `sent_count == 0`, ghi nhận `smtp_error:` |
| `CL5-U04` | SMTP timeout / mất kết nối (`TimeoutError`, `ConnectionRefusedError`) | `sent_count == 0`, ghi nhận `smtp_error:` |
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

## 3. Kết quả chạy thực tế `pytest` & 5 lỗi thật phát hiện trên source hiện tại

- **Kết quả chạy thực tế trên Docker (`hkdn_api` + `hkdn_worker` + `hkdn_postgres` + `hkdn_redis`):** **20 PASSED / 5 FAILED** (tổng 25 test case trong `47.24s`).
  - Toàn bộ **20/20 ca** nghiệp vụ, phân quyền, phân trang biên, chuẩn hóa, khôi phục xóa mềm, đồng bộ xóa mềm `/sync/pull`, đối chiếu số liệu PostgreSQL thật, SMTP & vòng đời Job: **PASSED**.
  - Đúng **5/5 ca** phát hiện lỗi (`test_bug_cl5_01..05`): **FAILED** → xác nhận **5 bug thật** trên source hiện tại:

| Mã bug | Vị trí trong source | Mô tả vấn đề (đã tái hiện thực tế) | Đề xuất cách fix |
|---|---|---|---|
| **`BUG-CL5-01`** *(Bảo mật – High)* | `server/app/routes.py` (`GET /jobs/{job_id}`) | **Lỗ hổng phân quyền (IDOR):** Chỉ có `@require_auth`, không lưu chủ sở hữu job (`owner_admin_id` / `subject_id`) vào `job.meta` và không kiểm tra quyền. Giảng viên truy cập được `GET /jobs/{job_id}` của Super Admin hoặc Giảng viên khác (`200 OK` thay vì `403`/`404`). | Lưu `owner_admin_id` và `subject_id` vào `job.meta` khi `queue.enqueue(...)`; trong `GET /jobs/{job_id}` kiểm tra nếu không phải `SUPER_ADMIN` và khác chủ sở hữu thì trả `403 FORBIDDEN`. |
| **`BUG-CL5-02`** *(Nghiệp vụ – Major)* | `server/app/tasks.py` (`send_attendance_report_task`) | Khi SMTP sai username/password hoặc timeout, code bắt `except Exception` và nuốt lỗi (`smtp_status = "smtp_error: ..."`) rồi return bình thường → RQ đánh dấu Job là **`finished`** thay vì **`failed`**. Ngoài ra, khi chưa cấu hình SMTP (`simulated_no_smtp_config`), code vẫn gán `sent_count = len(recipient_emails)` (báo gửi thành công giả). | Ném exception ra ngoài khi SMTP lỗi để RQ chuyển Job sang trạng thái `failed` và ghi `error`; trả `sent_count = 0` nếu chưa gửi email thật. |
| **`BUG-CL5-03`** *(Nghiệp vụ – Medium)* | `server/app/tasks.py` (`send_attendance_report_task`) | Nội dung email báo cáo hiện chỉ là 3 dòng text tóm tắt (`total_enrollments`, `total_checkins`), **chưa đính kèm file báo cáo CSV** chi tiết từng sinh viên. | Sinh nội dung CSV danh sách điểm danh chi tiết và đính kèm qua `msg.add_attachment(..., maintype="text", subtype="csv", filename=...)`. |
| **`BUG-CL5-04`** *(Hạ tầng – Medium)* | `server/app/routes.py` (`GET /jobs/{job_id}` & `POST /send-report`) | Khi Redis ngừng hoạt động (`ConnectionError`), `GET /jobs/{job_id}` bắt `except Exception` rồi trả nhầm **`404 JOB_FETCH_ERROR`** thay vì `503 Service Unavailable`; còn `POST /send-report` không bọc `try/except` quanh `queue.enqueue` nên văng `500`. | Bắt riêng `redis.exceptions.RedisError` / `ConnectionError` để trả `503 SERVICE_UNAVAILABLE` trên cả 2 endpoint. |
| **`BUG-CL5-05`** *(Crash – Critical)* | `server/app/routes.py` (dòng 42 & `POST /send-report`) | Gọi `POST /subjects/{subject_id}/send-report` có truyền `date_from` hoặc `date_to` (dù hợp lệ hay sai định dạng) đều bị crash **`500 INTERNAL_SERVER_ERROR`** (`NameError: name 'date' is not defined`) vì `routes.py` quên `from datetime import date` nhưng bên dưới gọi `date.fromisoformat(...)`. | Thêm `date` vào dòng import `from datetime import date, datetime, timezone, timedelta` trong `server/app/routes.py`. |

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
