# Project_HKDN

Hệ thống điểm danh bằng dữ liệu khuôn mặt gồm **Android Client** (hỗ trợ chế độ làm việc độc lập / offline và đồng bộ hai chiều với server) và **Flask Backend** sử dụng cơ sở dữ liệu **PostgreSQL** tích hợp extension **pgvector**, kết nối **Face-service** (nhận diện & trích xuất vector 192 chiều) và **Liveness service**[cite: 18, 27].

Tài liệu này được biên soạn để các nhóm thành viên và các nhóm phối hợp (AI / Face-service / Liveness / Client / Backend) có thể tự cài đặt, cấu hình, chạy kiểm thử và tích hợp độc lập[cite: 18, 27].

---

## 1. Công nghệ sử dụng

* **Backend & API:** Python Flask, SQLAlchemy ORM, Flask-Migrate / Alembic, Flasgger (Swagger/OpenAPI UI), Pandas, Python-dotenv[cite: 27].
* **Xử lý bất đồng bộ:** Redis & RQ (Redis Queue) với Worker container riêng biệt (`process_csv_import`, `send_attendance_report_task`)[cite: 20, 27].
* **Server & Hiệu năng:** Gunicorn kết hợp Gevent worker[cite: 27].
* **Cơ sở dữ liệu & Vector:** PostgreSQL + extension `pgvector` (lưu trữ vector khuôn mặt 192 chiều `VECTOR(192)`)[cite: 27].
* **Hạ tầng triển khai:** Docker & Docker Compose (`postgres`, `redis`, `api`, `worker`)[cite: 21, 27].

---

## 2. Cấu trúc cơ sở dữ liệu (6 Bảng Schema)

Hệ thống quản lý đồng bộ 6 bảng cốt lõi (`docs/schema.md`) với các cột đồng bộ (`uuid`, `updated_at`, `deleted_at`) và `global_sync_seq` kèm trigger tự động tăng `seq` khi `INSERT` / `UPDATE`[cite: 27]:

1. **`admin`**: Tài khoản quản trị viên và giảng viên (phân quyền `SUPER_ADMIN` / `ADMIN`, phạm vi lớp học phần phụ trách)[cite: 19, 27].
2. **`students`**: Thông tin sinh viên, `checkin_password` (định dạng hash như `pbkdf2_sha256$...` hoặc `$checkin$...`) và `face_embedding` (`VECTOR(192)`)[cite: 4, 27].
3. **`subjects`**: Danh mục môn học / lớp học phần[cite: 27].
4. **`enrollments`**: Danh sách sinh viên ghi danh theo môn học[cite: 27].
5. **`checkin_history`**: Lịch sử điểm danh chi tiết (`student_id`, `subject_id`, `checkin_date`, `checkin_time`, `uuid`)[cite: 19, 27].
6. **`email_recipients`**: Danh sách người nhận báo cáo điểm danh qua email theo từng môn học[cite: 19, 27].

---

## 3. Cơ chế đồng bộ & Hợp đồng API cốt lõi

* **Push (`POST /api/v1/sync/push`):**
  * Hỗ trợ cả định dạng **Object gom theo bảng** (`{"students": [...], ...}`) và **Outbox List từ Android** (`{"device_id": ..., "changes": [...]}`)[cite: 4].
  * Áp dụng chiến lược **Last-Write-Wins (LWW)** dựa trên `updated_at` (bản ghi cũ hơn bị bỏ qua/ghi nhận vào `skipped`; cập nhật mới hơn ghi đè vector/thông tin)[cite: 4].
  * Tự động băm mật khẩu điểm danh thô (`checkin_password`) trước khi lưu và **giữ nguyên** các chuỗi đã có prefix hash (`pbkdf2_sha256$`, `$checkin$`, `pbkdf2:`) để không bị băm lại nhiều lần[cite: 4].
  * Kiểm tra chặt chẽ `face_embedding` (phải là mảng 192 số thực hữu hạn, không chứa `bool`/`NaN`/`Infinity`; sai chiều hoặc sai kiểu trả HTTP `422`)[cite: 4].
  * Chỉ bảng `students` mới mang `face_embedding` và hash `checkin_password`; các trường nhạy cảm như `password`, `reset_token`, `expire_at` không bị lộ qua sync/web API[cite: 4].
* **Pull (`GET` / `POST /api/v1/sync/pull`) & Trạng thái (`GET /api/v1/sync/status`):**
  * Kéo dữ liệu phân trang theo `after_seq` hoặc `since_seq` (chế độ phẳng `SyncChange` cho Android), trả kèm `next_seq` / `new_seq`, `latest_seq`, `has_more` và các bản ghi xóa mềm (`deleted_at != None`)[cite: 4, 27].
* **Điểm danh khuôn mặt (`POST /api/v1/attendance/face`):**
  * Nếu client không truyền `checkin_date` hoặc `checkin_time`, hệ thống tự động lấy theo múi giờ Việt Nam (`Asia/Ho_Chi_Minh`, UTC+7), tránh việc điểm danh trước 07:00 sáng giờ VN bị ghi lùi sang ngày hôm trước theo giờ UTC[cite: 18, 19].

---

## 4. Lưu ý quan trọng khi chạy chung các dịch vụ (Tránh trùng cổng `8000`)

* Dịch vụ **Face-service** và dịch vụ **Liveness** đều có thể mặc định lắng nghe ở cổng `8000` nếu chạy độc lập[cite: 18].
* Khi chạy chung trên cùng máy hoặc Docker host:
  1. Cho **Liveness** giữ cổng `8000` (hoặc cấu hình cổng riêng rõ ràng).
  2. Chạy **Face-service** ở cổng **`8001`**[cite: 18].
  3. Cấu hình biến môi trường trỏ tới cổng `8001` (ví dụ `FACE_SERVICE_BASE_URL=http://host.docker.internal:8001` hoặc địa chỉ IP/host phù hợp với môi trường mạng của bạn).

---

## 5. Cấu hình Email báo cáo điểm danh (SMTP)

Tác vụ nền `send_attendance_report_task` (`server/app/tasks.py`) tổng hợp dữ liệu điểm danh và gửi tới `email_recipients` đang bật `is_selected = True`[cite: 20].

* **Các biến bắt buộc để gửi mail thật:** `SMTP_USERNAME`, `SMTP_PASSWORD`, `MAIL_FROM` (cùng `SMTP_HOST`, `SMTP_PORT`)[cite: 18, 20].
* **Hành vi khi thiếu cấu hình hoặc SMTP lỗi:** Job RQ **không giả lập thành công** mà báo lỗi thật (`failed`) kèm thông báo nguyên nhân để client/người vận hành nhận biết ngay[cite: 18, 20].

### Cách dùng tài khoản SMTP test khi phát triển / demo
1. **Sandbox SMTP (khuyên dùng khi test/demo — không gửi ra hộp thư thật):**
   * Tạo inbox thử nghiệm tại Mailtrap (hoặc công cụ tương đương), lấy thông tin SMTP (`Host`, `Port` thường là `587`, `Username`, `Password`) và điền vào file `.env`:
     ```dotenv
     SMTP_HOST=sandbox.smtp.mailtrap.io
     SMTP_PORT=587
     SMTP_USERNAME=<mailtrap_username>
     SMTP_PASSWORD=<mailtrap_password>
     MAIL_FROM=no-reply@hkdn.edu.vn
     ```
2. **Brevo SMTP:**
   * Tạo SMTP key trên Brevo, điền `SMTP_USERNAME`, `SMTP_PASSWORD` và đặt `MAIL_FROM` là địa chỉ email đã xác thực sender trên Brevo[cite: 20].
3. Sau khi cập nhật `.env`, luôn rebuild lại `api` và `worker` để nạp cấu hình/code mới[cite: 17, 18]:
   ```bash
   docker compose up -d --build api worker

   6. Hướng dẫn cài đặt và chạy hệ thống
Bước 1: Tạo file .env từ .env.example
Bash
copy .env.example .env
Sau đó điền mật khẩu PostgreSQL, SECRET_KEY, cấu hình SMTP (nếu test gửi báo cáo) và địa chỉ FACE_SERVICE_BASE_URL (khuyến nghị cổng 8001 khi chạy cùng liveness)[cite: 18, 26].

Bước 2: Khởi chạy Docker Compose & khởi tạo DB
Bash
docker compose up --build -d
docker compose exec api flask --app "app:create_app()" db upgrade
docker compose exec api python seed_admin.py
Kiểm tra trạng thái các container và health check:

Bash
docker compose ps
7. Chạy kiểm thử & bộ giả lập nghiệm thu (Dành cho các nhóm tự kiểm chứng)
Khi chạy pytest từ máy host (Windows) trỏ tới API đang chạy:

PowerShell
$env:TEST_ADMIN_EMAIL = "admin@hkdn.edu.vn"
$env:TEST_ADMIN_PASSWORD = "admin123"
$env:TEST_BASE_URL = "http://localhost:5000"
$env:FACE_SERVICE_BASE_URL = "[http://host.docker.internal:8001](http://host.docker.internal:8001)"

.\.venv\Scripts\pytest.exe .\server\tests\test_face_vector_sync.py .\server\tests\test_task23_four_flows.py .\server\tests\test_sync_api.py -v
Chạy hai script giả lập đồng bộ vector và đa thiết bị để xuất file nghiệm thu CSV:

PowerShell
.\.venv\Scripts\python.exe .\server\face_sync_sim.py --base http://localhost:5000 --compose-dir . --out .\docs\checklist_vector.csv
.\.venv\Scripts\python.exe .\server\multi_device_sim.py --base http://localhost:5000 --de