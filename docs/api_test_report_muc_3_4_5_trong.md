# Báo cáo Kiểm thử API – 13 API Mới Tích Hợp: Mục 3, Mục 4 & Mục 5 (Bùi Văn Trọng)

- **Phạm vi:** 13 API mới tích hợp chia theo 3 mục nghiệp vụ:
  - **Mục 3 (4 API – STT 1..4):** Quản lý phiên bản hồ sơ sinh viên & Đồng bộ điểm danh khuôn mặt ngoại tuyến (*Revision & Local Imports*)
  - **Mục 4 (5 API – STT 5..9):** Đơn xin phép điểm danh & Xin cập nhật khuôn mặt từ xa (*Remote Attendance Exceptions*)
  - **Mục 5 (4 API – STT 10..13):** Chính sách ngữ cảnh vị trí GPS & Wi-Fi phòng học cấp Môn học và cấp Buổi học (*Context Policy*)
- **Nhánh Git:** `dev-trong` (đã đối chiếu khớp 100% hợp đồng API với source Android Nhóm 2 `upgrade/iriaegis26t-main-sync-20261206`)
- **Bộ kiểm thử tự động (`pytest`):** `server/tests/test_trong_muc_3_4_5.py` (**23/23 cụm kịch bản PASSED**)
- **Bộ kiểm thử thủ công (Postman):** `docs/postman/VanTrong_13_API_Muc_3_4_5.postman_collection.json` (**36/36 requests PASSED** qua Newman CLI, kèm tệp mẫu tại `docs/postman/samples/`)

---

## 1. Danh sách 13 API thuộc phạm vi kiểm thử (Phân theo từng Mục)

### 1.1. Mục 3 – Revision và Local Imports (4 API)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 1 | `GET` | `/api/v1/sync/revision-capabilities` | Kiểm tra trạng thái sẵn sàng của 4 bảng cộng tác đa thiết bị (`enabled = true/false`), chặn truy cập không token hoặc sai vai trò (`401/403`) |
| 2 | `GET` | `/api/v1/subjects/{subject_id}/students/{student_id}/revision` | Xem mốc phiên bản `seq` và 3 trường hồ sơ cho phép (`full_name`, `email`, `phone`), chặn giảng viên môn khác (`403`), chặn SV ngoài lớp (`409 NOT_ENROLLED`) |
| 3 | `PUT` | `/api/v1/subjects/{subject_id}/students/{student_id}/revision` | Gộp hồ sơ SV có khóa phiên bản lạc quan (`expected_seq`), chống gửi trùng `event_id` (`200`), chặn máy cũ ghi đè (`409 VERSION_CONFLICT` kèm `current`), kiểm tra chặt cấu trúc gói tin & Họ tên/SĐT/Email (`400/422`) |
| 4 | `POST` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/local-imports` | Đẩy lô điểm danh khuôn mặt ngoại tuyến (`1–50` dòng) vào buổi học đang `OPEN`, tự chấm `ON_TIME`/`LATE` theo khung giờ Server, chống ghi đè kết quả cũ (`409`), gắn cứng nguồn chụp với đúng 1 SV/1 buổi, rollback trọn gói khi có 1 bản ghi lỗi |

### 1.2. Mục 4 – Remote Attendance Exceptions (5 API)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 5 | `GET` | `/api/v1/student/me/exceptions` | Sinh viên tra cứu danh sách đơn xin phép cá nhân theo `offset`, cô lập dữ liệu giữa các sinh viên, thu hồi token tức thì khi đổi mật khẩu (`401`), chặn bộ lọc lạ/offset sai (`422`) |
| 6 | `POST` | `/api/v1/student/me/exceptions` | Sinh viên nộp đơn `ATTENDANCE` / `FACE_UPDATE` kèm ảnh minh chứng Multipart (`100B–256KiB`, trần gói `280KB` -> `413`, `32–1024px`), chuẩn hóa ảnh về JPEG sạch + SHA-256, giới hạn tối đa 3 đơn chờ/buổi (`429`), chặn buổi đã đóng (`409`) |
| 7 | `GET` | `/api/v1/subjects/{subject_id}/exceptions` | Giảng viên phụ trách xem danh sách đơn của lớp (phân trang 20 đơn/lần), chặn sinh viên và giảng viên môn khác (`403`), kiểm tra biên `offset` (`422`) |
| 8 | `GET` | `/api/v1/subjects/{subject_id}/exceptions/{request_id}/evidence` | Giảng viên tải ảnh minh chứng JPEG (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`), tự phát hiện ảnh bị can thiệp sai mã băm SHA-256 (`409 EVIDENCE_CORRUPT`) |
| 9 | `POST` | `/api/v1/subjects/{subject_id}/exceptions/{request_id}/decision` | Giảng viên duyệt `APPROVED` (tự động ghi `SessionResult` kiểu `MANUAL` cho đơn `ATTENDANCE`, hoặc chỉ bật cờ `face_update_authorized` cho đơn `FACE_UPDATE`) hoặc `REJECTED`, chặn duyệt SV đã rút học phần (`409`), khóa cứng không cho duyệt lại lần 2 (`409`) |

### 1.3. Mục 5 – Context Policy: Chính sách Ngữ cảnh Điểm danh (4 API)

| STT | Method | Endpoint | Mục tiêu kiểm thử chính |
|---|---|---|---|
| 10 | `GET` | `/api/v1/subjects/{subject_id}/context-policy` | Xem cấu hình vị trí GPS / Wi-Fi chung của môn học (`configured: false, version: 0` khi mới tạo), quyền `SUPER_ADMIN` vs chặn giảng viên môn khác (`403`) |
| 11 | `PUT` | `/api/v1/subjects/{subject_id}/context-policy` | Lưu cấu hình đủ 5 chế độ (`OFF`, `GPS`, `WIFI`, `BOTH`, `ANY`) cấp môn học, tăng `version`, chặn lưu đè sai `expected_version` (`409 POLICY_CONFLICT`), kiểm tra biên tọa độ/BSSID/RSSI (`400/422`) |
| 12 | `GET` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/context-policy` | Xem cấu hình vị trí riêng của từng buổi học (độc lập với môn học để phục vụ kế thừa 2 tầng khi quét QR), chặn truy cập buổi học chéo môn (`404`) |
| 13 | `PUT` | `/api/v1/subjects/{subject_id}/sessions/{session_id}/context-policy` | Ghi đè cấu hình vị trí/Wi-Fi riêng cho buổi học đổi phòng mà không làm thay đổi cấu hình gốc của môn học, chuẩn hóa MAC Wi-Fi chữ thường, chặn MAC giả lập Android `02:00:00:00:00:00` & tọa độ ngoài ngưỡng (`422`) |

---

## 2. Ma trận Test Case (Sắp xếp theo từng Mục & theo thứ tự API 1 → 13)

### A. Mục 3 – Revision và Local Imports (9 cụm test – API 1 → API 4)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `M3-01` | `[API 1]` `GET /sync/revision-capabilities` | Không token (`401`), token SV (`401/403`), Giảng viên gọi khi đủ 4 bảng (`200 enabled=true`) & khi thiếu bảng (`200 enabled=false`) | Báo đúng trạng thái hạ tầng, không văng `500` | **PASS** |
| `M3-02` | `[API 2]` `GET .../students/{id}/revision` | GV phụ trách xem SV trong lớp (`200`), GV môn khác xem lén (`403`), SV không thuộc môn (`409 NOT_ENROLLED`) | Chỉ lộ 3 trường hồ sơ cơ bản, đúng phân quyền | **PASS** |
| `M3-03` | `[API 3]` `PUT .../students/{id}/revision` | Cập nhật đúng `expected_seq` (`200`, tăng `seq`), retry cùng `event_id` (`200`), tráo nội dung cùng `event_id` (`409 EVENT_CONFLICT`), máy thứ 2 gửi `expected_seq` cũ (`409 VERSION_CONFLICT` kèm `current`) | Chống ghi đè đa thiết bị & chống xử lý trùng | **PASS** |
| `M3-04` | `[API 3]` `PUT .../students/{id}/revision` | **[Kiểm chứng Bản vá 1]** Chèn trường cấm `has_iris`, Họ tên chứa số/ký tự lạ, SĐT rác `"---"` / `"123"`, Email sai chuẩn | Chặn toàn bộ với mã `422 VALIDATION_ERROR` | **PASS (Đã Fix)** |
| `M3-05` | `[API 3]` `PUT .../students/{id}/revision` | Body không phải JSON (`400`), thiếu/thừa trường, `event_id` không phải UUID, `expected_seq` âm/chuỗi, `fields` rỗng/sai kiểu, ký tự điều khiển, chuỗi >255, SĐT >50 ký tự (`422`), môn không tồn tại (`404`); xóa SĐT bằng `null` hợp lệ (`200`) | Chặn mọi gói tin sai cấu trúc trước khi chạm CSDL | **PASS** |
| `M3-06` | `[API 4]` `POST .../local-imports` | Nhập điểm danh khuôn mặt ngoại tuyến vào buổi `OPEN` (`201`, `method="FACE"`), retry cùng `event_id` (`200`), cố ghi đè kết quả đã tồn tại (`409 RESULT_CONFLICT`) | Ghi đủ bảng kết quả, sự kiện & biên nhận, không ghi đè trái phép | **PASS** |
| `M3-07` | `[API 4]` `POST .../local-imports` | Buổi nháp `DRAFT` (`409`), sai giảng viên giám sát (`403`), UUID viết hoa / giờ chụp tương lai (`422`), lô lẫn 1 SV ngoài danh sách lớp (`409` + Rollback cả lô) | Hủy sạch toàn bộ lô khi có 1 bản ghi không hợp lệ | **PASS** |
| `M3-08` | `[API 4]` `POST .../local-imports` | Lô rỗng, lô >50 bản ghi, bản ghi thiếu trường, mã SV không phải chuỗi, trùng 1 SV trong lô (`422`), nguồn chụp không phải khuôn mặt (`403`), sai `expected_session_version` (`409`), buổi học không tồn tại (`404`) | Kiểm tra chặt cấu trúc lô đồng bộ | **PASS** |
| `M3-09` | `[API 4]` `POST .../local-imports` | SV ghi danh muộn sau khi buổi đã mở (`409 NOT_IN_ROSTER`), giờ chụp trước lúc mở buổi (`409 SOURCE_OUTSIDE_SESSION`), gửi lại đúng bản ghi cũ trong lô mới (`201`, không ghi trùng), dùng lại mã lần chụp cho SV khác (`409 SOURCE_CONFLICT`) | Mỗi lần chụp khuôn mặt chỉ gắn cứng với đúng 1 SV / 1 buổi | **PASS** |

### B. Mục 4 – Remote Attendance Exceptions (9 cụm test – API 5 → API 9)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `M4-01` | `[API 5..9]` Toàn bộ 5 API Exceptions | Không token (`401`), GV gọi API cá nhân của SV (`403`), SV gọi 3 API quản lý/duyệt đơn của GV (`401/403`), GV môn khác xem đơn (`403`) | Cô lập chặt quyền 2 chiều Sinh viên <-> Giảng viên | **PASS** |
| `M4-02` | `[API 5 & 6]` `GET` & `POST /student/me/exceptions` | SV nộp đơn kèm ảnh PNG/JPEG (`201 PENDING`), retry cùng `request_id` (`200`), tráo lý do cùng `request_id` (`409 REQUEST_CONFLICT`), xem đơn cá nhân theo `offset` (`200`), truyền bộ lọc lạ/offset âm (`422`) | Nộp đơn chuẩn, không lộ đơn giữa các sinh viên | **PASS** |
| `M4-03` | `[API 5 & 6]` `GET` & `POST /student/me/exceptions` | Đổi mật khẩu tài khoản đăng nhập của Sinh viên rồi dùng lại token cũ gọi xem/nộp đơn | Thu hồi phiên cũ tức thì (`401 INVALID_TOKEN`) | **PASS** |
| `M4-04` | `[API 6]` `POST /student/me/exceptions` | SV ngoài lớp (`409`), lý do <10 ký tự / tệp giả mạo ảnh / ảnh <32px (`422`), nộp đơn thứ 4 khi đã có 3 đơn chờ (`429 TOO_MANY_PENDING`), nộp vào buổi đã `CLOSED` (`409`) | Đầy đủ chốt chặn chống tệp giả mạo và chống spam đơn | **PASS** |
| `M4-05` | `[API 5, 6, 7]` Biểu mẫu nộp đơn & Phân trang | Môn không tồn tại (`404`), loại đơn lạ, chèn trường mạo danh `student_id`, thiếu lý do/ảnh, mã đơn sai UUID, ảnh <100B, ảnh GIF, ảnh >1024px (`422`), gói tải lên >280KB (`413 UPLOAD_TOO_LARGE`), `offset=abc` ở cả 2 API danh sách (`422`) | Không có bất kỳ đơn rác nào lọt vào CSDL | **PASS** |
| `M4-06` | `[API 7 & 8]` `GET .../exceptions` & `.../evidence` | GV xem danh sách đơn (`200`), tải ảnh minh chứng JPEG kèm `no-store`/`nosniff` (`200`), chặn GV khác (`403`), đơn không tồn tại (`404`), phát hiện ảnh bị sửa sai mã băm SHA-256 (`409 EVIDENCE_CORRUPT`) | Bảo đảm tính toàn vẹn chữ ký ảnh minh chứng | **PASS** |
| `M4-07` | `[API 9]` `POST .../exceptions/{id}/decision` | Duyệt `APPROVED` đơn `ATTENDANCE` -> tự ghi điểm danh `MANUAL` (`201`), retry cùng `event_id` (`200`), cố duyệt lại lần 2 (`409 DECISION_CONFLICT`), từ chối `REJECTED` không ghi điểm danh (`201`) | Giao dịch nguyên tử giữa quyết định duyệt đơn và bảng điểm danh | **PASS** |
| `M4-08` | `[API 9]` `POST .../exceptions/{id}/decision` | Duyệt đơn `FACE_UPDATE` truyền thừa `status` (`422`), duyệt đúng `status=null` (`201`, bật `face_update_authorized=true`, không sinh điểm danh) | Tách bạch hoàn toàn quyền đổi ảnh mặt và kết quả điểm danh | **PASS** |
| `M4-09` | `[API 9]` `POST .../exceptions/{id}/decision` | Quyết định ngoài `APPROVED/REJECTED`, lời phê <10 ký tự, trạng thái `PRESENT`, mã thao tác sai, thiếu trường (`422`), sai `expected_result_version` / `expected_session_version` (`409`), GV khác (`403`), đơn không tồn tại (`404`), SV rút học phần rồi mới duyệt (`409 NOT_ENROLLED`) | Mọi lần lỗi đều hoàn tác sạch, không sinh quyết định | **PASS** |

### C. Mục 5 – Context Policy: Chính sách Ngữ cảnh Điểm danh (5 cụm test – API 10 → API 13)

| Mã ca | API | Kịch bản kiểm thử | Kết quả mong đợi | Trạng thái |
|---|---|---|---|---|
| `M5-01` | `[API 10 & 11]` `GET` & `PUT /subjects/{id}/context-policy` | Khởi tạo `configured=false, version=0` (`200`), lưu `GPS` -> nâng lên `BOTH` chuẩn hóa BSSID chữ thường (`version 1 -> 2`), gửi `expected_version` cũ (`409 POLICY_CONFLICT`), GV khác gọi (`403`) | Quản lý phiên bản chính sách cấp môn học chuẩn xác | **PASS** |
| `M5-02` | `[API 12 & 13]` `GET` & `PUT .../sessions/{id}/context-policy` | Buổi học mới độc lập với môn học (`configured=false`), ghi đè riêng chế độ `WIFI` cho buổi học (`200`) mà giữ nguyên `GPS` của môn học, sai `expected_version` (`409`), sai mã buổi (`404`) | Độc lập hoàn toàn cấu hình cấp buổi học và cấp môn học | **PASS** |
| `M5-03` | `[API 10..13]` Toàn bộ 4 API Context Policy | Lưu tuần tự đủ cả 5 chế độ hợp lệ (`OFF`, `GPS`, `WIFI`, `BOTH`, `ANY` -> `version 1..5`), `SUPER_ADMIN` xem được mọi môn, môn không tồn tại (`404`), gọi buổi học của môn khác qua môn mình (`404`) | Hỗ trợ đủ 5 chế độ, cô lập chặt buổi học chéo môn | **PASS** |
| `M5-04` | `[API 11 & 13]` `PUT .../context-policy` (Môn & Buổi) | **[Kiểm chứng Bản vá 2]** Chặn MAC giả lập `02:00:00:00:00:00`, MAC trùng, `min_rssi` ngoài `-100..-20`, bán kính `<10m`, và tọa độ `lat=999` / `radius_m=-50` ngay cả khi đang để chế độ `OFF`/`WIFI` | Từ chối toàn bộ cấu hình sai ngưỡng vật lý với mã `422` | **PASS (Đã Fix)** |
| `M5-05` | `[API 11 & 13]` `PUT .../context-policy` (Môn & Buổi) | Sai mã hợp đồng, thừa/thiếu trường, `WIFI`/`BOTH` rỗng BSSID, kinh độ 500, bán kính 5000m, tọa độ chuỗi, RSSI số thực, >32 BSSID, `policy` không phải object, `expected_version` âm/chuỗi/số thực/null (`422`), body không phải JSON (`400`), không token (`401`), GV khác (`403`) | Phủ 100% nhánh kiểm tra hợp đồng, không cấu hình lỗi nào được lưu | **PASS** |

---

## 3. Kết quả chạy thực tế & Các lỗi biên phát hiện đã khắc phục

- **Kết quả chạy `pytest` (`test_trong_muc_3_4_5.py`):** **`23 passed`** (`100% PASS` trên Flask App + 21 bảng SQLAlchemy, sắp xếp theo đúng thứ tự `Mục 3` $\rightarrow$ `Mục 4` $\rightarrow$ `Mục 5`).
- **Độ phủ mã nguồn (đo từng dòng bằng `trace`):** phủ **100%** toàn bộ các nhánh kiểm tra hợp đồng & mã lỗi HTTP của cả 13 API (`0` dòng bỏ sót trên `attendance_context.py` và `session_routes.py`; phủ toàn bộ mã phản hồi `200`, `201`, `400`, `401`, `403`, `404`, `409`, `413`, `422`, `429` trên `collaboration_routes.py`).
- **Kết quả chạy Postman qua Newman CLI (`VanTrong_13_API_Muc_3_4_5.postman_collection.json`):** **`36/36 requests, 36/36 assertions PASSED`** (`0 Failed`, chia sẵn 3 thư mục riêng cho Mục 3, Mục 4, Mục 5).
- **2 lỗi biên thực tế phát hiện khi đối chiếu với code Android Nhóm 2 và đã khắc phục:**

| Mã fix | Thuộc Mục / API | Mô tả vấn đề (đã tái hiện trước khi fix) | Cách đã khắc phục |
|---|---|---|---|
| **`FIX-M3-01`** *(Validation – Medium)* | **Mục 3 – API 3**<br>`PUT /api/v1/subjects/{subject_id}/students/{student_id}/revision` | Khi gộp hồ sơ sinh viên, biểu thức kiểm tra SĐT `r"[0-9+().\s-]{1,50}"` quá lỏng và chưa kiểm tra ký tự Họ tên, khiến nhập SĐT toàn dấu gạch `"---"`, SĐT 3 số `"123"` hoặc Họ tên chứa số `"Nguyen Van 123"` vẫn lưu `200 OK` (lệch với quy chuẩn `validators.py` của toàn Server và bản mẫu Nhóm 2). | Thay bộ lọc lỏng bằng các hàm kiểm tra chuẩn `validate_student_full_name`, `validate_student_phone`, `validate_student_email` từ `app.validators`, chỉ kiểm tra các trường thực sự được gửi lên (trả `422` khi sai quy chuẩn, tương thích 100% chuẩn SĐT 10 số của App Android Nhóm 2). |
| **`FIX-M5-01`** *(Validation – Medium)* | **Mục 5 – API 11 & API 13**<br>`PUT .../subjects/{id}/context-policy` & `PUT .../sessions/{id}/context-policy` | Khi chọn chế độ `OFF` hoặc `WIFI`, hàm `policy()` chỉ kiểm tra kiểu số hữu hạn mà không kiểm tra biên tọa độ địa lý, cho phép lưu vĩ độ `lat = 999` (ngoài `-90..90`) hoặc bán kính âm `radius_m = -50` xuống bảng `classroom_contexts`. | Kiểm tra chặt giới hạn `-90 <= lat <= 90`, `-180 <= lon <= 180` và `10 <= radius_m <= 2000` cho mọi trường tọa độ/bán kính khác `null` ở tất cả các chế độ (`422 VALIDATION_ERROR`). |

---

## 4. Hướng dẫn chạy kiểm chứng

### 4.1. Chạy `pytest`
```powershell
# Chạy trực tiếp trên máy hoặc trong container Docker:
python -m pytest server/tests/test_trong_muc_3_4_5.py -v
# Hoặc trên Docker:
docker compose exec api pytest tests/test_trong_muc_3_4_5.py -v
```

### 4.2. Chạy kiểm thử trên Postman / Newman CLI
1. Mở Postman -> **Import** file `docs/postman/VanTrong_13_API_Muc_3_4_5.postman_collection.json` (đã chia rõ 4 thư mục: `0. Bước chuẩn bị`, `1. Mục 3`, `2. Mục 4`, `3. Mục 5`).
2. Chuột phải vào Collection -> **Run collection** -> bấm **Run**.
3. Hoặc chạy tự động bằng Newman CLI từ thư mục gốc repo:
```powershell
npx newman run docs/postman/VanTrong_13_API_Muc_3_4_5.postman_collection.json --working-dir .
```
