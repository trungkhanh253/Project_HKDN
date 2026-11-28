# HỢP ĐỒNG PAYLOAD ĐỒNG BỘ (SYNC PUSH / PULL)
*Người phụ trách: Phạm Trọng Linh (Thành viên 6 - Module Đồng bộ)*
*Phối hợp: Nguyễn Thành Đạt (TV7 - Cầu nối Android Nhóm 2)*

---

## 1. Mục tiêu
Thống nhất chuẩn cấu trúc dữ liệu JSON (Payload Schema) hai chiều giữa Máy trạm Android (Nhóm 2) và Server PostgreSQL (Nhóm 1). Đảm bảo đồng bộ thông suốt cho: hồ sơ sinh viên, vector 192 (MobileFaceNet), ảnh chân dung thật, lịch sử điểm danh offline, và cơ chế tự động sinh vector 512 (ArcFace) trên server.

---

## 2. Thứ tự ưu tiên bảng khi Đồng bộ (Chống vi phạm Khóa ngoại FK)
Để khắc phục triệt để lỗi `FOREIGN KEY constraint failed` trên SQLite của Android, dữ liệu đồng bộ hai chiều tuân thủ nghiêm ngặt thứ tự từ bảng cha sang bảng con:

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
Client (Android) đẩy thay đổi cục bộ lên Server.

### 3.1. Dữ liệu bảng `students`:
```json
{
  "uuid": "550e8400-e29b-41d4-a716-446655440000",
  "table_name": "students",
  "operation": "INSERT",
  "payload": {
    "student_id": "SVT301",
    "full_name": "Nguyễn Văn A",
    "email": "svt301@hkdn.edu.vn",
    "phone": "0912345678",
    "photo_path": "https://storage.hkdn.edu.vn/photos/svt301.jpg",
    "photo_base64": "iVBORw0KGgoAAAANSUhEUgAA...",
    "checkin_password": "pbkdf2_sha256$260000$salt$hash...",
    "face_embedding": [0.012, -0.045, "... đủ 192 số float ..."]
  },
  "updated_at": 1732800000000
}
```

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

---

## 4. Quy chuẩn Payload PULL (`GET /api/v1/sync/pull`)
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
