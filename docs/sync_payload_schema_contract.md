<<<<<<< HEAD
# HỢP ĐỒNG PAYLOAD ĐỒNG BỘ (SYNC PUSH / PULL)
*Người phụ trách: Phạm Trọng Linh (Thành viên 6 - Module Đồng bộ)*
*Phối hợp: Nguyễn Thành Đạt (TV7 - Cầu nối Android Nhóm 2)*

---

## 1. Mục tiêu
Thống nhất chuẩn cấu trúc dữ liệu JSON (Payload Schema) hai chiều giữa Máy trạm Android (Nhóm 2) và Server PostgreSQL (Nhóm 1). Đảm bảo đồng bộ thông suốt cho: hồ sơ sinh viên, vector 192 (MobileFaceNet), ảnh chân dung thật, lịch sử điểm danh offline, và cơ chế tự động sinh vector 512 (ArcFace) trên server.
=======
# HỢP ĐỒNG PAYLOAD ĐỒNG BỘ (SYNC PUSH / PULL – MBF 512D & AVATAR)

* **Người phụ trách:** Phạm Trọng Linh (TV6 – Module Đồng bộ Server)
* **Phối hợp:** Nguyễn Thành Đạt (TV7 – Cầu nối Android Nhóm 2), Đỗ Thị Thanh Thủy (TV2 – FaceServiceClient), Lâm Nhật Huy (TV3 – Đăng ký & chống trùng), Lê Trung Khánh (TV1 – Schema DB)
* **Phiên bản:** v2.0 – Cập nhật nguồn vector tin cậy MBF + Model Identity (`face_embedding_512_model`)
* **Ngày cập nhật:** 06/12/2026

---

## 1. Mục tiêu & Rà soát nguồn vector tin cậy (Task 16)

Thống nhất quy tắc đồng bộ hai chiều giữa Android (Nhóm 2) và Server PostgreSQL (Nhóm 1) trong giai đoạn nâng cấp model **MBF (`w600k_mbf` – 512 chiều)**:

### 1.1. Bảng phân định nguồn tin cậy (Source of Truth)

| Trường dữ liệu bảng `students` | Nguồn tin cậy | Client được đẩy lên (Push)? | Server trả về khi Pull? | Ghi chú |
|---|---|---|---|---|
| `face_embedding` (`VECTOR(192)`) | Android MobileFaceNet / Face Service (`include_192=true`) | **Có** (validate đúng 192 float) | **Có** | Phục vụ điểm danh offline trên Android |
| `photo_base64` | Ảnh chân dung từ thiết bị / server | **Có** (ảnh offline cần đồng bộ) | **Có** (JPEG chuẩn hóa $\le$ 256KB, max 1024px) | Đồng bộ avatar 2 chiều giữa máy A và máy B |
| `photo_sha256` (`VARCHAR(64)`) | **Server tự tính** trên ảnh chuẩn hóa | **KHÔNG tin** từ client | **Có** | Kiểm tra toàn vẹn avatar & chống trùng ảnh |
| `face_embedding_512` (`VECTOR(512)`) | **CHỈ Server tự sinh** qua `FaceServiceClient(model="mbf")` | **CẤM / Bỏ qua hoàn toàn** | **KHÔNG trả** *(loại bỏ tại `_to_safe_dict`)* | Tuyệt đối không tin 512D từ client |
| `face_embedding_512_model` (`VARCHAR(16)`) | **CHỈ Server tự gán** (`"mbf"`, `"r50"`, hoặc `NULL`) | **CẤM / Bỏ qua hoàn toàn** | **KHÔNG trả** *(giữ nguyên contract pull cũ)* | Chỉ mở trên Pull sau khi TV7 chốt contract Android MBF mới |

### 1.2. Các điểm loại bỏ 512D và nhận ảnh offline trong `server/app/repositories/sync_repository.py`
1. **Điểm chặn 512D đầu vào (`SyncRepository._apply_fields`):**
   * Bỏ qua hoàn toàn `face_embedding_512`, `face_embedding_512_model` và `photo_sha256` nếu client cố tình gửi lên trong payload Push.
2. **Điểm nhận ảnh offline & sinh MBF (`SyncRepository._process_student_offline_photo`):**
   * Tiếp nhận ảnh qua `photo_base64` (hỗ trợ alias `image_base64`, `avatar_base64` hoặc `data:image/...;base64,...`).
   * Chuẩn hóa ảnh qua `StudentPhotoService.normalize_avatar()` (JPEG $\le$ 256KB, cạnh dài $\le$ 1024px) và tính `photo_sha256`.
   * Gọi luồng chống trùng chung:
     1. Chống trùng ảnh SHA-256 toàn hệ thống (loại trừ chính `student_id`) qua `StudentRegistrationService._ensure_photo_not_duplicate()` $\rightarrow$ trùng thì chặn (`FACE_ALREADY_REGISTERED`), không lưu ảnh.
     2. Gọi `FaceServiceClient.extract_embeddings(..., model="mbf", include_192=True)` sinh vector MBF 512D + 192D và xác nhận `model == "mbf"`.
     3. Chống trùng khuôn mặt **cùng model `"mbf"`** (không so khớp chéo với `"r50"`, loại trừ chính `student_id`) theo ngưỡng `StudentRegistrationService.face_duplicate_threshold()` (`0.40`).
   * **Idempotency & Retry:** Nếu `photo_sha256` trùng đúng ảnh hiện có của chính sinh viên đó và đã có `face_embedding_512` với `face_embedding_512_model == "mbf"` $\rightarrow$ bỏ qua bước lưu lại file & gọi lại Face Service.
   * **Bảo toàn dữ liệu cũ (không ghi đè sai):** Nếu ảnh hỏng hoặc Face Service lỗi/timeout/không có mặt/trả sai model $\rightarrow$ **giữ nguyên cặp `(face_embedding_512, face_embedding_512_model)` cũ trong DB** (ví dụ vector `r50` cũ không bao giờ bị ghi đè rác hay gắn nhầm nhãn `"mbf"`).
3. **Điểm loại bỏ 512D đầu ra (`SyncRepository._to_safe_dict`):**
   * Loại bỏ cả `face_embedding_512` và `face_embedding_512_model` ở bảng `students` cũng như mọi bảng khác trước khi trả về `/api/v1/sync/pull`.
   * Giữ nguyên payload Pull hiện tại (`face_embedding`, `checkin_password` dạng hash, `photo_path`, `photo_base64`, `photo_sha256`) cho tới khi TV7 chốt contract Android mới.
>>>>>>> origin/dtk

---

## 2. Thứ tự ưu tiên bảng khi Đồng bộ (Chống vi phạm Khóa ngoại FK)
<<<<<<< HEAD
Để khắc phục triệt để lỗi `FOREIGN KEY constraint failed` trên SQLite của Android, dữ liệu đồng bộ hai chiều tuân thủ nghiêm ngặt thứ tự từ bảng cha sang bảng con:
=======
>>>>>>> origin/dtk

```text
1. admin (Tài khoản giảng viên / quản trị)
   └── 2. subjects (Môn học)
       └── 3. students (Sinh viên)
           ├── 4. enrollments (Ghi danh sinh viên vào môn)
           ├── 5. checkin_history (Lịch sử điểm danh)
           └── 6. email_recipients (Danh sách nhận báo cáo)
```

---

## 3. Quy chuẩn Payload PUSH (`POST /api/v1/sync/push`)
<<<<<<< HEAD
Client (Android) đẩy thay đổi cục bộ lên Server.

### 3.1. Dữ liệu bảng `students`:
=======

### 3.1. Bảng `students` (hỗ trợ cả Android Outbox List và Batch Object)
>>>>>>> origin/dtk
```json
{
  "uuid": "550e8400-e29b-41d4-a716-446655440000",
  "table_name": "students",
<<<<<<< HEAD
  "operation": "INSERT",
=======
  "operation": "UPSERT",
>>>>>>> origin/dtk
  "payload": {
    "student_id": "SVT301",
    "full_name": "Nguyễn Văn A",
    "email": "svt301@hkdn.edu.vn",
    "phone": "0912345678",
<<<<<<< HEAD
    "photo_path": "https://storage.hkdn.edu.vn/photos/svt301.jpg",
    "photo_base64": "iVBORw0KGgoAAAANSUhEUgAA...",
=======
    "photo_base64": "/9j/4AAQSkZJRgABAQAAAQABAAD/...",
>>>>>>> origin/dtk
    "checkin_password": "pbkdf2_sha256$260000$salt$hash...",
    "face_embedding": [0.012, -0.045, "... đủ 192 số float ..."]
  },
  "updated_at": 1732800000000
}
```

<<<<<<< HEAD
* **Quy tắc xử lý trên Server:**
  1. `face_embedding`: Kiểm tra đúng 192 số float.
  2. `checkin_password`: Nếu là chuỗi hash (`pbkdf2_sha256$` hoặc `$checkin$`) thì giữ nguyên; nếu là mật khẩu thô thì băm chuẩn an toàn.
  3. **Tự động sinh `face_embedding_512`:** Nếu có `photo_base64` hoặc ảnh hợp lệ, Server tự động gọi `FaceServiceClient` để sinh vector 512 chiều lưu vào Database. Nếu ảnh lỗi/không có mặt, bỏ qua không ghi đè vector 512 sai.

### 3.2. Dữ liệu bảng `checkin_history` (Điểm danh offline đẩy lên):
```json
{
  "uuid": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "table_name": "checkin_history",
  "operation": "INSERT",
  "payload": {
    "student_id": "SVT301",
    "subject_id": "MH090",
    "checkin_time": "08:15:00",
    "checkin_date": "2026-11-28"
  },
  "updated_at": 1732800000000
}
```
=======
### 3.2. Xử lý xung đột & Quyền truy cập
* **LWW (Last-Write-Wins):** Nếu `incoming_updated_at < existing.updated_at` $\rightarrow$ bỏ qua ghi đè (`skipped`), giữ nguyên bản ghi mới hơn trên Server (kể cả ảnh, vector 512 và model mới hơn).
* **Phân quyền (RBAC):** Giữ nguyên cơ chế `SyncRepository._authorize_push_changes` / `filter_accessible` — tài khoản giảng viên chỉ được đồng bộ dữ liệu thuộc môn học mình phụ trách.
>>>>>>> origin/dtk

---

## 4. Quy chuẩn Payload PULL (`GET /api/v1/sync/pull`)
<<<<<<< HEAD
Client (Android) kéo dữ liệu mới từ Server về.

### Payload trả về cho Client:
```json
{
  "new_seq": 105,
  "has_more": false,
  "changes": [
    {
      "uuid": "550e8400-e29b-41d4-a716-446655440000",
      "table_name": "students",
      "operation": "UPSERT",
      "payload": {
        "student_id": "SVT301",
        "full_name": "Nguyễn Văn A",
        "email": "svt301@hkdn.edu.vn",
        "phone": "0912345678",
        "photo_path": "https://storage.hkdn.edu.vn/photos/svt301.jpg",
        "checkin_password": "pbkdf2_sha256$260000$salt$hash...",
        "face_embedding": [0.012, -0.045, "... 192 số float ..."]
      },
      "updated_at": 1732800000000,
      "seq": 105
    }
  ]
}
```

* **Quy tắc an toàn & tối ưu băng thông khi Pull:**
  1. **KHÔNG trả `face_embedding_512` về cho Android:** Android chỉ sử dụng MobileFaceNet (192 số). Lọc bỏ vector 512 giúp tiết kiệm hơn 2KB mỗi bản ghi sinh viên, giảm nghẽn mạng trên thiết bị di động.
  2. **KHÔNG trả mật khẩu Admin:** Tuyệt đối chỉ trả `checkin_password` của riêng bảng `students`.
=======

* **Chính sách khóa contract Pull:** Không thêm `face_embedding_512` hay `face_embedding_512_model` vào payload Pull cho đến khi TV7 chốt contract chính thức với Nhóm 2.
* Payload `students` trả về gồm: `student_id`, `full_name`, `email`, `phone`, `photo_path`, `photo_base64`, `photo_sha256`, `checkin_password` (chỉ dạng hash hợp lệ), `face_embedding` (192 chiều), `uuid`, `updated_at`, `deleted_at`, `seq`.

---

## 5. Blocker & Phối hợp liên nhóm (Task 18)

* **Blocker hiện tại:** App Android phiên bản MBF 512D mới từ Nhóm 3 -> Nhóm 2 hiện **chưa bàn giao** (theo thông báo Nhóm 3 ngày 05/12/2026: *"phần app thì bên tui đang làm và sắp tới sẽ bàn giao cho nhóm 2"*).
* **Phương án nghiệm thu hiện tại (đúng ghi chú Task 18):**
  * Kiểm thử đầy đủ ở tầng API & Repository (`server/tests/test_sync_v2_tasks.py` và `server/test_sync_tasks.py`): ảnh offline, chống trùng ảnh/mặt cùng model `mbf`, không tin 512/model từ client, bảo toàn vector `r50` cũ, retry/idempotency, LWW conflict, và kiểm tra phân quyền truy cập.
  * Khi TV7 nhận app MBF chính thức từ Nhóm 2, sẽ phối hợp chạy lại bài test end-to-end 2 máy A -> Server -> B.
>>>>>>> origin/dtk
