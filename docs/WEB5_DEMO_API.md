# Nhóm 1 – Mục 4, 5 và 6 (Web nhóm 5/6)

## Mục 5. Nhật ký thao tác

GET `/api/v1/audit-events` – Bearer access token của SUPER_ADMIN.
Không có request body. HTTP 200, phân trang; mới nhất trước.

Bộ lọc tùy chọn: `actor_id`, `actor_type` (ADMIN/STUDENT/SYSTEM),
`action`, `target_type`, `target_id`, `result` (SUCCESS/FAILURE),
`date_from`, `date_to` (YYYY-MM-DD, ngày UTC, bao gồm ngày đầu/cuối),
`limit` (mặc định 100, tối đa 500), `offset` (mặc định 0).

Ví dụ:

```http
GET /api/v1/audit-events?actor_id=GV1&action=STUDENT_UPDATE&result=SUCCESS&limit=20&offset=0
Authorization: Bearer <access_token>
```

Response mẫu:

```json
{
  "items": [
    {
      "event_id": "f1e40d78-a857-4af6-bf4c-3ea192edb175",
      "request_id": "ddb1d578-f69c-4ffb-aa8b-67874490e3ec",
      "actor_type": "ADMIN",
      "actor_id": "GV1",
      "action": "STUDENT_UPDATE",
      "target_type": "STUDENT",
      "target_id": "sv001",
      "result": "SUCCESS",
      "occurred_at": "2026-12-28T08:00:00Z"
    }
  ],
  "total": 1,
  "count": 1,
  "limit": 20,
  "offset": 0
}
```

401 khi chưa xác thực; 403 với giảng viên/sinh viên; 422 nếu bộ lọc không hợp lệ.
Tận dụng toàn bộ sự kiện đã ghi trong `audit_events` của các module cũ.

Bổ sung nhật ký cho các thao tác legacy đã xác thực:
`STUDENT_CREATE/UPDATE/DELETE`, `SUBJECT_CREATE/UPDATE/DELETE`,
`ENROLLMENT_CREATE/DELETE`, `ATTENDANCE_RECORD`, `ATTENDANCE_FACE`,
`ATTENDANCE_IDENTIFY`, `CHECKIN_DELETE`, `ADMIN_CREATE`.
Cả thao tác thành công và thất bại có actor đã xác thực đều được ghi.
`target_id` của ghi danh có dạng `subject_id/student_id`; điểm danh thành công
dùng `checkin_id`, thất bại trước khi biết sinh viên dùng mã môn nếu có.
Không ghi mật khẩu/token/ảnh/vector/thông báo lỗi chi tiết. Không hồi tố
lịch sử chưa ghi. Nhật ký legacy dùng giao dịch riêng (best-effort), không
thay thế nhật ký đồng giao dịch của các API session, backup, tài khoản, v.v.

## Mục 6. Lọc sinh viên theo ảnh

GET `/api/v1/students?has_photo=true`: chỉ sinh viên có ảnh.
GET `/api/v1/students?has_photo=false`: chỉ sinh viên chưa có ảnh.
Không truyền `has_photo`: giữ nguyên hành vi trước đó. Kết hợp được với
`q`, `class_name`, `limit`, `offset`, `sort`. HTTP 422 với giá trị khác
true/false. Không thay đổi phạm vi dữ liệu được phép truy cập.

Response rút gọn của GET /students:

```json
{
  "items": [
    {"student_id": "sv001", "full_name": "Sinh viên A", "has_photo": true}
  ],
  "total": 1,
  "count": 1,
  "limit": 100,
  "offset": 0
}
```

Các trường cũ (bao gồm alias `students`) giữ nguyên. `has_photo` chỉ dựa
vào `photo_path` không null/rỗng/toàn khoảng trắng; không xác nhận file có
thật hay sinh viên đã đăng ký vector khuôn mặt.

## Mục 4. Nạp dữ liệu demo

Script `server/scripts/seed_web_demo.py`:
- 12 môn DEMO-M01..DEMO-M12, 120 sinh viên DEMO-SV001..DEMO-SV120.
- 360 ghi danh, mỗi môn 30 người, mỗi sinh viên học 3 môn.
- 3 buổi hoàn thành gần nhất của mỗi môn, tính theo lịch học và múi giờ Việt Nam.
- 962 bản ghi có mặt trong checkin_history, 118 lượt vắng được tính từ 1080 cơ hội.
- Tạo cả lịch mobile_class_slots và mobile_join_dates để báo cáo Web hiện hành
  tính đúng. Không tạo dữ liệu giả ở SessionResult (luồng session riêng).
- Không tạo ảnh/embedding hoặc tài khoản sinh viên giả. Tài khoản ADMIN,
  SUPER_ADMIN, nhật ký audit và sequence được giữ nguyên.
- Gán tất cả 12 môn cho giảng viên được chọn qua `--instructor-id`.
  Nếu bỏ qua, chọn ADMIN đang hoạt động đầu tiên theo ID, nếu không có thì
  SUPER_ADMIN. In ra ID trước khi thực hiện.

**Chỉ thay thế DB demo đã được cả nhóm xác nhận.** Tốt nhất dùng DB demo tách
riêng. Khi dùng `--replace-existing`, script xóa dữ liệu sinh viên/môn cũ, ghi
danh, điểm danh, tài khoản sinh viên và dữ liệu phụ thuộc (session, lịch,
QR, collaboration, người nhận báo cáo của môn). Không xóa ảnh trên đĩa.
Không TRUNCATE CASCADE, không reset identity/global_sync_seq. Nếu có bảng
phụ thuộc mới ngoài danh sách, PostgreSQL từ chối và rollback. Sau khi reset
cần làm mới dữ liệu local/sync Android và bỏ outbox cũ để tránh đẩy lại dữ
liệu trước demo.

### Test

```powershell
docker compose exec api python -m pytest -v tests/test_web5_audit_photo.py
```

Test dùng SQLite riêng, không ghi dữ liệu vào DB demo.
Kiểm cả bộ lọc, permission, audit và summary của 12 môn.

Test PostgreSQL riêng (không dùng DB demo): nếu môi trường Docker hỗ trợ
pgserver, cài dependency test trong container rồi chạy:

```powershell
docker compose exec api pip install -r requirements-tests-local.txt
docker compose exec api python -m pytest -v tests_local/test_web5_demo_audit_photo.py
```

Kiểm tra Postman bằng access token cấp đúng:
- `GET /api/v1/subjects` (12 môn, mỗi môn student_count=30).
- `GET /api/v1/subjects/DEMO-M01/attendance-summary` (3 buổi, 30 sinh viên).
- `GET /api/v1/students?has_photo=false` (120 SV trước khi đăng ký ảnh).
- `GET /api/v1/audit-events?action=DEMO_DATA_SEED` (sự kiện nạp dữ liệu).
