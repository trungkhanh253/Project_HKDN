# Hợp đồng Đồng bộ Vector Khuôn mặt (Hướng A) — `Project_HKDN`

Tài liệu đặc tả hợp đồng đồng bộ vector khuôn mặt 192 chiều (`face_embedding`) và mật khẩu điểm danh dự phòng dạng hash (`checkin_password`) giữa Server (Flask + PostgreSQL) và ứng dụng Android (luồng Máy A → Server → Máy B), khớp với `docs/openapi.yml` và mã nguồn của hệ thống.

---

## 1. Quy tắc chung & Phạm vi áp dụng

* **Hướng triển khai:** Đồng bộ hai chiều vector khuôn mặt 192 chiều (`face_embedding`) và mật khẩu điểm danh dạng hash (`checkin_password`) qua `/sync/*` cho luồng Máy A → Server → Máy B.
* **Không đồng bộ ảnh:** Hệ thống chỉ đồng bộ vector 192 số, **không** đồng bộ ảnh qua cơ chế `/sync/*`.
* **Giữ nguyên luồng điểm danh 1:1:** Giữ nguyên luồng điểm danh 1:1 hiện có trên hệ thống.
* **Bảng áp dụng vector:** Vector khuôn mặt chỉ áp dụng cho bảng `students`. Các bảng khác (`admin`, `subjects`, `enrollments`, `checkin_history`, `email_recipients`) không trả và không đồng bộ vector khuôn mặt.

---

## 2. Quy cách dữ liệu (`students`) & Xử lý trên Server

* **`face_embedding`:**
  * Là mảng gồm đúng **192 số thực** (`float32`) hoặc `null` trên bản ghi `students` (hỗ trợ cả payload dạng `outbox` và payload gộp theo bảng).
  * Khi đẩy lên (`POST /sync/push`) nếu sai số chiều (không đủ hoặc vượt quá 192 phần tử), Server từ chối và trả mã lỗi `422`.
  * Khi kéo về (`GET /sync/pull` qua `_to_safe_dict` trong `server/app/repositories/sync_repository.py`), bản ghi trong `changes.students` trả kèm `face_embedding` (mảng 192 số thực hoặc `null`) cho các sinh viên thuộc phạm vi quyền truy cập của người gọi.
* **`checkin_password`:**
  * Chỉ truyền và trả ở **dạng hash** (ví dụ `pbkdf2_sha256$...`, `$checkin$...` hoặc chuỗi hash đồng bộ theo quy ước hệ thống) hoặc `null`.
  * **Mật khẩu thô (plain-text)** không bao giờ được trả ra qua API.
  * Khi đẩy lên (`POST /sync/push`): nếu giá trị đã là dạng hash thì Server lưu nguyên vẹn; chỉ băm khi nhận mật khẩu thô, và giữ nguyên định dạng `$checkin$...` (không băm lại).
  * Bản ghi `students` khi kéo về máy B cần có đủ `checkin_password` (dạng hash) để máy B có thể xác thực bước nhập mật khẩu dự phòng.
* **Dữ liệu nhạy cảm & API Web:**
  * Không trả `password`, `reset_token` hoặc dữ liệu nhạy cảm của các bảng khác.
  * Các API dành cho Web (`/students`, `/checkins`, v.v.) **không** trả `face_embedding` hay `checkin_password`.
  * Không ghi `face_embedding` hoặc hash mật khẩu vào log hệ thống.

---

## 3. Xác thực, Phân quyền & Xử lý xung đột

* **Xác thực `Bearer`:** Toàn bộ các endpoint `/sync/*` (`/sync/push`, `/sync/pull`, `/sync/status`) đều yêu cầu header `Authorization: Bearer <access_token>`.
* **Phân quyền (`filter_accessible`):** Giảng viên (`ADMIN`) chỉ nhận và thao tác trên dữ liệu/sinh viên thuộc phạm vi môn học mà mình phụ trách; truy cập ngoài phạm vi bị chặn/lọc theo quyền.
* **Đăng ký lại khuôn mặt & Xung đột (`updated_at`):**
  * Bản ghi được nhận diện ưu tiên theo `uuid` (kèm khóa tự nhiên/nghiệp vụ như `student_id`).
  * Khi đăng ký lại khuôn mặt, vector mới ghi đè vector cũ theo `uuid` nếu `updated_at` mới hơn.
  * Bản ghi có `updated_at` cũ hơn bản ghi hiện có sẽ bị bỏ qua (`skipped`).
  * **Phía Android (`outbox`):** Khi gọi `/sync/pull`, Client Android **không được ghi đè** các bản ghi đang nằm trong hàng đợi chờ đẩy lên (`outbox`) tại máy B.
* **Hiệu năng pull vector:** Khi kéo số lượng lớn bản ghi kèm vector (ví dụ 500 bản ghi), cần chú ý kích thước payload và thời gian phản hồi, sử dụng phân trang (`after_seq`, `limit`) phù hợp.

---

## 4. Checklist bàn giao & kiểm chứng

1. Server chạy ổn định với địa chỉ IP/cổng (hoặc HTTPS tunnel khi test ngoài LAN) đã gửi cho Nhóm 2.
2. Chạy kiểm thử đồng bộ vector và bảo mật đạt (`pass`):
   ```bash
   docker compose exec api python -m pytest tests/test_face_vector_sync.py tests/test_security.py -q