# Bàn giao Android Nhóm 2 – tích hợp server R50

Bản vá tích hợp 15 API mới và bật lại `GET /api/v1/attendance/qr/capabilities` trên source Project_HKDN(5), giữ API cũ (điểm danh theo ngày, nhận diện 1:N và session gốc). Không cần migration. Redis và Face-service R50 phải hoạt động.

## Thay đổi hợp đồng so với api-moi.patch

Tất cả đường dẫn dùng tiền tố /api/v1 và Bearer token.

| Method | Endpoint | Request |
| --- | --- | --- |
| GET | /attendance/qr/capabilities | Không body |
| POST | /attendance/qr/sessions | JSON {"subject_id":"03"} |
| GET | /attendance/qr/sessions/{id} | Không body |
| POST | /attendance/qr/sessions/{id}/close | Không body |
| POST | /student/me/qr-scan | JSON {"code":"..."} |
| POST | /student/me/qr-checkin | multipart/form-data: ticket (Text), image (File JPEG/PNG, tối đa 5 MiB) |
| GET | /student/me/face | Không body |
| POST | /student/me/face-request | multipart/form-data: photo (File JPEG, tối đa 5 MiB) |
| GET | /subjects/{subject_id}/face-requests | Không body |
| GET | /subjects/{subject_id}/face-requests/{request_id}/photo | Không body |
| POST | /subjects/{subject_id}/face-requests/decision | JSON {"approve":["request-id"],"reject":[]} |
| GET | /subjects/{subject_id}/student-accounts | Không body |
| POST | /subjects/{subject_id}/student-accounts | JSON {} hoặc {"student_ids":["sv001"]} |
| PATCH | /students/{student_id}/account | JSON {"status":"DISABLED"} hoặc ACTIVE |
| POST | /student/me/change-password | JSON {"old_password":"...","new_password":"..."} |
| GET | /student/me/attendance-summary | Không body |

Chi tiết response và phân quyền: docs/openapi.yml. Cấp tài khoản hàng loạt chỉ SUPER_ADMIN, tối đa 200 sinh viên/request; mật khẩu tạm chỉ xuất hiện trong response lần tạo.

### Điểm danh QR (Android cần cập nhật)

Capabilities có `enabled: true`, `protocol: IRIAEGIS_QR_V1`, `verification_contract: SERVER_R50_PHOTO_V1`, `face_model: r50`, `checkin_content_type: multipart/form-data`. Cập nhật kiểm tra capability phía app nếu đang so sánh chuỗi verification_contract cũ.

Giảng viên mở QR vào cửa sổ lịch của môn (15 phút đầu hoặc 15 phút sau khi kết thúc; tối đa 30 phút/phiên trong cửa sổ), mã đổi 15 giây. Sinh viên quét mã để nhận ticket hiệu lực tối đa 120 giây. Ví dụ response:

```json
{"subject_id":"03","subject_name":"Tiếng Anh","ticket":"...","ticket_seconds":120,"already_checked_in":false}
```

Gửi ticket và ảnh thực tế trong multipart/form-data, không gửi JSON chỉ chứa vector. Server tự trích xuất R50, so khớp 1:1 với tài khoản trong token. Không cho phép mã sinh viên tự chọn. 201 khi tạo, 200 khi đã điểm danh:

```json
{"status":"created","subject_id":"03","subject_name":"Tiếng Anh","checkin_date":"2026-12-30","checkin_time":"09:05:00"}
```

Không khớp: 422 FACE_NOT_MATCHED, error.details.attempts_left; tối đa 5 lần/phiên. Không có khuôn mặt: FACE_NOT_DETECTED; chất lượng không đạt: FACE_QUALITY_FAILED với details.reason; Face-service lỗi: 503 FACE_SERVICE_ERROR. Khi phiên đóng hoặc ticket hết hạn: 410. JSON chỉ có vector trả 422 INVALID_FACE. Ảnh tĩnh không đảm bảo chống mọi kiểu giả mạo: vẫn cần kiểm tra liveness phía Android và Face-service nếu có. Luồng QR mới không sử dụng header mock xác thực ảnh của API cũ.

### Đăng ký và duyệt

GET /student/me/face trả {"registered":true,"needs_update":false,"pending":false} khi đã có R50. Hồ sơ MBF/legacy cần cập nhật R50. POST face-request nhận ảnh JPEG; trường face_embedding_512 và face_embedding_512_model của app cũ có thể gửi nhưng bị bỏ qua. Server kiểm tra ảnh trước khi lưu yêu cầu Redis 24 giờ, duyệt tối đa 200 yêu cầu/lần. Phản hồi submit: 202 {"pending":true}. Sau duyệt, dùng lại StudentRegistrationService để tạo R50 và 192D từ ảnh đã duyệt. Không thay ảnh R50 đang hợp lệ. Không lưu vector client.

### Chuyên cần

Cả Web và Android giữ công thức mới nhất của nhóm: total_sessions chỉ tính các buổi học theo lịch đã kết thúc; ngày học hôm nay có lượt điểm danh vẫn được tính có mặt ngay. Điểm danh thành công tính có mặt ngay; chỉ tính vắng sau khi hết giờ buổi học. Buổi đang diễn ra chưa điểm danh chưa nằm trong present_count/absent_count. Tỷ lệ = present_count / (present_count + absent_count); Web trả 0, Android trả null khi chưa có kết quả. Không thêm trạng thái đi muộn/có phép. QR ghi checkin_history như API điểm danh tự động, không tạo session_results. Chống trùng cùng sinh viên/môn/ngày ở các API REST ghi điểm danh bằng khóa ghi danh; không thay giao thức sync offline.

Bản bảo toàn Web: khôi phục nguyên văn `server/app/checkins.py` từ source trước bản vá. Thống kê Android dùng lịch học gốc của Web và hàm đếm riêng trong `services/group2_attendance_service.py`; QR dùng parser riêng. Web vẫn từ chối lịch học qua nửa đêm như source gốc, thống kê Android trả null cho lịch đó, còn luồng QR giữ hỗ trợ qua đêm theo hợp đồng Nhóm 2. Không thay đổi các API Web. Giữ cơ chế khóa chống trùng REST dùng chung đã được chấp thuận; chưa thay đổi đồng bộ offline hay tạo ràng buộc/migration mới.

## Kiểm thử và triển khai

Chạy từ thư mục gốc repo:
```powershell
git apply --check --ignore-space-change --whitespace=nowarn HKDN-group2-r50-v2.patch
git apply --ignore-space-change --whitespace=nowarn HKDN-group2-r50-v2.patch
docker compose build api worker
docker compose up -d api worker
docker compose exec api python -m pytest -q tests/test_group2_r50_integration.py tests/test_attendance_summary.py tests/test_attendance_face_identify.py tests/test_face_service_client.py tests/test_face_matching_512.py tests/test_qr_attendance.py -m "not api"
```

PostgreSQL tạm và Redis giả lập (không dùng database demo):
```powershell
docker compose exec api python -m pip install -r requirements-tests-local.txt
docker compose exec api python -m pytest -v tests_local
```

Môi trường xây bản vá chặn socket PostgreSQL cục bộ; cần chạy lại tests_local trên Docker trước khi đưa lên server chính. Test SQLite không xác nhận khóa PostgreSQL, sync trigger hay chất lượng nhận diện thực tế. Giữ DISABLE_MOCK_FACE_HEADER=true trên production để tránh mock API cũ. Token sinh viên đã cấp trước tích hợp mất hiệu lực một lần và cần đăng nhập lại.
