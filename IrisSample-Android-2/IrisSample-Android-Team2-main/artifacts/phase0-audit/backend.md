# Phase 0 — Backend (chỉ đọc)

Ngày: 2026-11-27. Phạm vi: Flask routes/auth/models/repositories, RQ import, ảnh/vector, migrations và kiểm thử backend. Không gọi API, không kết nối DB/Redis/SMTP, không chạy seed/migration/test ghi dữ liệu; không sửa source. Các nhận định bảo mật dưới đây là bằng chứng source, chưa xác nhận khai thác trên môi trường chạy.

## Hiện trạng

- **EXISTING**: Flask + SQLAlchemy/PostgreSQL + pgvector 192 chiều; 6 bảng có UUID, soft delete, global seq; Alembic có migration initial, unique admin_code, hash mật khẩu điểm danh, ảnh BYTEA (`app/models.py:20`, `migrations/versions/20261125_student_photo.py:1`).
- **EXISTING**: access token 1 giờ, refresh 7 ngày, HMAC HS256; PBKDF2 salt ngẫu nhiên, so sánh constant time; nâng hash SHA256 cũ khi đăng nhập (`app/auth.py:11`, `:31`, `:119`; `app/routes.py:311`). Không thấy mật khẩu/reset token được serialize mặc định (`app/models.py:69`).
- **EXISTING**: endpoint dữ liệu bắt buộc token access và tra lại tài khoản chưa xóa ở DB; quyền dùng role hiện tại trong DB, không chỉ tin claim (`app/routes.py:235`). Query pull phân vùng theo môn được phân công (`app/repositories/sync_repository.py:75`).
- **EXISTING**: import CSV chạy qua RQ; job chỉ chủ sở hữu/Super Admin đọc; email report giới hạn Super Admin (`app/routes.py:532`, `:624`, `:112`). Chưa có API export/download báo cáo riêng; email nhận CSV/HTML do client tạo.
- **EXISTING**: push hỗ trợ list Android và object gom bảng; list có SAVEPOINT từng thay đổi, object commit cả batch; LWW dùng updated_at do client gửi (`app/repositories/sync_repository.py:243`, `:390`).
- **EXISTING**: student list không trả hash/vector/ảnh; pull sync trả cả ba cho phạm vi được cấp. JPEG tối đa 256 KB/1024 px + SHA256; vector kiểm tra 192 số hữu hạn, không toàn 0 (`app/student_photos.py:36`; `app/repositories/sync_repository.py:57`, `:153`).

## Ma trận quyền server thực tế

Các quyền dưới đây mô tả nhánh code dự định thực thi, trước lỗi B01. Không có danh tính STUDENT phía server.

| Thao tác | Chưa đăng nhập / sinh viên | ADMIN (giáo viên) | SUPER_ADMIN |
|---|---|---|---|
| Health, OpenAPI/Swagger | Công khai | Có | Có |
| Login/reset | Có nếu có tài khoản Admin | Chính mình | Chính mình |
| /auth/me | Không | Chính mình | Chính mình |
| GET /admins, sync admin pull | Không | Chính mình | Tất cả |
| Sync tạo/sửa/xóa admin | Không | Sửa hồ sơ mình, kể cả password/reset fields; cấm delete/đổi role | Tất cả, chưa có bảo vệ Super Admin cuối cùng |
| Môn học | Không | Đọc/sửa/xóa môn phụ trách; tạo môn tự gán mình | Tất cả |
| Sinh viên | Không | Đọc/sửa sinh viên có enrollment còn hiệu lực trong môn mình; tạo kèm enrollment | Tất cả |
| Xóa sinh viên toàn hệ thống | Không | Được nếu không còn enrollment ngoài các môn của mình | Tất cả |
| Enrollment/checkin/email recipient | Không | Theo subject thuộc mình; checkin chưa xác minh student thuộc môn | Tất cả |
| CSV import | Không | Chỉ student, từng dòng phải thuộc môn mình lúc enqueue | Student/subject/admin |
| Job status | Không | Job của mình | Tất cả |
| Email report | Không | Cấm | Có |
| Account notification | Không | profile_updated gửi về email mình | Các sự kiện tới recipient client cung cấp |
| Student self access | Không tồn tại | — | — |

Nguồn: `app/routes.py:245`, `:481`, `:496`, `:516`, `:566`, `:657`, `:702`, `:770`; `app/repositories/sync_repository.py:75`. Role bất kỳ khác chuỗi SUPER_ADMIN hiện rơi vào nhánh giáo viên, chưa có allowlist từ chối.

## Phát hiện ưu tiên

### B01 — HIGH / BUG: normalize table_name khác nhau có thể bỏ qua kiểm tra quyền ghi

`app/routes.py:660`, `:681`, `:220` dùng lower() nhưng không strip(); repository dùng strip().lower() ở `app/repositories/sync_repository.py:281` rồi map alias ở `:294`. Vì vậy tên bảng outbox có khoảng trắng không đi vào kiểm tra quyền admin/subject/related rows, nhưng vẫn được repository nhận và ghi. Điểm ghi admin còn cho phép role/password/reset fields (`:533`, `:537`). Tiền điều kiện: một tài khoản Admin hợp lệ gửi outbox; ảnh hưởng dự kiến: ghi ngoài phạm vi, kể cả trường tài khoản. Chưa gửi payload hoặc xác nhận bằng API. Sửa: normalize/validate một lần thành canonical change trước authorization; repository cũng nhận actor và kiểm tra quyền trên chính bản ghi thực tế được tìm thấy, không chỉ route. Thêm regression matrix khoảng trắng, case, alias, cả object/list.

### B02 — HIGH nếu chính sách cấm / NEED CONFIRMATION: ghi danh có thể tự mở rộng phạm vi sinh viên

`app/routes.py:709` coi mọi student_id trong enrollment mới của môn mình là pending được phép sửa, và `:741` chỉ kiểm subject cho enrollment. Không yêu cầu sinh viên mới, tồn tại trong phạm vi trước đó, hay phê duyệt của người có quyền quản lý toàn hệ thống. `app/repositories/sync_repository.py:155` nhúng hồ sơ, hash điểm danh, vector và ảnh của sinh viên vào enrollment pull. Giáo viên biết mã sinh viên ngoài phạm vi có thể yêu cầu ghi danh vào môn mình và được server mở rộng quyền đọc/sửa. Test `tests/test_role_access.py:237` hiện chủ động kiểm tra tính năng thêm sinh viên cũ, nên cần xác nhận đây có phải quyền nghiệp vụ được chấp thuận hay phải thêm luồng yêu cầu ghi danh. Không coi việc kiểm subject hiện có là bằng chứng giới hạn quyền với student_id.

### B03 — HIGH có điều kiện / IMPROVE: Redis queue được publish toàn host, chưa có xác thực

`backend/docker-compose.yml:20` dùng redis:alpine; `:23` publish 6379:6379, không password/ACL ở cấu hình compose; RQ producer `app/routes.py:580`, worker `worker.py:5` dùng Redis mặc định. Nếu mạng/firewall cho truy cập cổng host, bên không được cấp quyền có thể can thiệp queue, rate limit và job data; RQ mặc định cần Redis đáng tin cậy. Chưa kiểm tra firewall, exposure thực tế hoặc serializer runtime. Đề xuất bỏ publish nếu chỉ dùng trong compose, cấu hình ACL/network isolation và kiểm tra cấu hình queue. Không thử kết nối.

### B04 — MEDIUM / BUG: reset/đổi mật khẩu không thu hồi phiên cũ

Reset confirm chỉ ghi password, xóa reset token (`app/routes.py:409`); refresh chỉ xác minh token và tài khoản còn tồn tại (`:432`, `:436`). Không có token version/revocation/session table trong `app/models.py:45`. Refresh token đã có trước reset vẫn có thể cấp access tới hết 7 ngày; access cũ còn tối đa 1 giờ. Cần auth_version/password_changed_at hoặc session/revocation, refresh rotation; không dùng đổi SECRET_KEY toàn hệ thống làm giải pháp theo tài khoản.

### B05 — MEDIUM / BUG: quyền xóa sinh viên lệch tài liệu

`app/routes.py:735` chỉ cấm delete nếu sinh viên còn enrollment ngoài assigned subjects. Giáo viên có thể xóa toàn bộ student khi không có enrollment ngoài phạm vi; `PERMISSIONS.md:22` quy định chỉ Super Admin xóa sinh viên khỏi hệ thống. Cần chặn DELETE Student với mọi giáo viên, dùng xóa enrollment để gỡ khỏi môn. Đồng thời tài liệu ghi “workspace không có API/backend” (`PERMISSIONS.md:3`) và cấm email report (`:25`) trái server đang cho Super Admin gửi (`app/routes.py:112`). Cần duyệt một ma trận chuẩn chung.

### B06 — MEDIUM / MISSING: chính sách tài khoản chưa được cưỡng chế đầy đủ

Role là chuỗi tự do (`app/models.py:61`), sync gán role/reset_token/expire_at/is_first_login từ client (`app/repositories/sync_repository.py:537`), CSV admin cũng gán role tự do (`app/tasks.py:205`). `require_sync_access` không kiểm allowlist role (`app/routes.py:245`); không có guard Super Admin cuối cùng hoặc bắt đổi mật khẩu lần đầu tại API. Password tạo qua sync/import không có độ dài tối thiểu (`app/repositories/sync_repository.py:46`; `app/tasks.py:172`), reset chỉ yêu cầu 6 ký tự (`app/routes.py:402`). Đề xuất role allowlist, DTO riêng profile/admin/security, bỏ reset fields khỏi sync, chính sách last Super Admin có transaction lock, chính sách password và first login thống nhất.

### B07 — MEDIUM / BUG: checkin thiếu ràng buộc nghiệp vụ/idempotency

Sync kiểm subject nhưng không kiểm student_id có enrollment hợp lệ (`app/routes.py:741`; `app/repositories/sync_repository.py:610`). DB có hai FK rời, ngày/giờ là string nullable và không unique business key (`app/models.py:200`). Vì vậy bản ghi cho sinh viên không thuộc môn, ngày/giờ tùy ý, và hai UUID cho cùng lượt điểm danh đều có thể được lưu theo source. Chưa có session/buổi học, method, actor/device, trạng thái late/absent hoặc audit correction. Cần duyệt định nghĩa “trùng điểm danh” (môn/ngày hay session) trước migration unique/FK composite; không tự thêm unique theo ngày vì có thể có nhiều buổi.

### B08 — MEDIUM / BUG: import không cô lập lỗi từng dòng, quyền worker có thể lỗi thời

`app/tasks.py:106` flush và `:223` catch Exception nhưng không SAVEPOINT/rollback từng dòng; một lỗi SQL làm session failed và commit cuối `:227` có thể hỏng cả job dù báo cáo thiết kế có skipped/errors từng dòng. Counter imported tăng trước commit. Route kiểm quyền trước enqueue (`app/routes.py:566`), worker không nhận actor/quyền (`:582`; `app/tasks.py:27`), nên đổi instructor sau enqueue không được kiểm lại. Student_id tồn tại luôn bị skip (`app/tasks.py:81`), trái chính sách import sinh viên cũ chỉ thêm enrollment tại `PERMISSIONS.md:7`; subject không tồn tại lại tạo student mà không enrollment (`:110`). Cần parser dùng chung, preview/validation, transaction từng dòng hoặc atomic job rõ ràng, kiểm lại quyền khi worker ghi và định nghĩa upsert/enrollment.

### B09 — MEDIUM / IMPROVE: thiếu giới hạn tổng payload và lộ chi tiết lỗi

Import đọc toàn bộ file trước giới hạn (`app/routes.py:550`); không thấy MAX_CONTENT_LENGTH trong `app/__init__.py:54`; sync không giới hạn số changes. Giới hạn riêng ảnh không giới hạn tổng batch. Pull tối đa 500 rows có thể mang nhiều ảnh và N+1 lookup student (`app/repositories/sync_repository.py:130`, `:156`). Job status trả exc_info nguyên (`app/routes.py:639`), push trả db_error/raw errors (`:759`; `app/repositories/sync_repository.py:365`). Cần giới hạn request/rows/bytes, paging/transport ảnh riêng khi cần, error code + correlation ID; giữ traceback ở log nội bộ, không trả nguyên dữ liệu lỗi DB cho client.

### B10 — MEDIUM / MISSING: chưa có audit log nghiệp vụ đáng tin cậy

Không thấy model/ghi audit cho login thất bại, đổi mật khẩu/role, import, chỉnh/xóa checkin hoặc export; `app/models.py:45` đến `:260` chỉ có 6 bảng, route ghi trực tiếp qua repository. Email notification do client gọi riêng (`app/routes.py:162`), không gắn transaction nên không phải bằng chứng thay đổi đã commit. Cần append-only audit events với actor, action, target, result, request ID, thời điểm server; redaction password/token/vector/ảnh; outbox email sau commit và truy vết job. Không lưu toàn bộ payload nhạy cảm vào audit.

### B11 — MEDIUM / NEED CONFIRMATION: thu hồi quyền sync, thời gian LWW và sinh trắc

- Student scope chỉ dựa enrollment chưa xóa (`app/repositories/sync_repository.py:89`); sau gỡ enrollment cuối, student/tombstone không còn xuất hiện trong pull. Scope signature chỉ hash danh sách môn (`app/routes.py:826`), không thay đổi khi gỡ sinh viên khỏi môn. Cần đối chiếu Android đã xóa cache student/hash/vector/ảnh khi nhận enrollment tombstone hay chưa; server hiện chỉ ngăn đọc tiếp, chưa có contract thu hồi cache đầy đủ.
- LWW tin timestamp client và không giới hạn future skew (`app/repositories/sync_repository.py:305`, `:427`); clock thiết bị sai có thể làm bản ghi “mới hơn” lâu dài. Cần conflict/version contract và timestamp server riêng; kiểm cả hai định dạng push.
- Face/hash/photo được phân phối đầy đủ cho thiết bị giáo viên (`app/repositories/sync_repository.py:154`); cần quyết định consent, retention, quyền xóa, thiết bị tin cậy và cleanup backup/cache. Đây là quyết định sản phẩm/dữ liệu chưa xác minh cấu hình mã hóa hạ tầng. Admin có face_embedding (`app/models.py:67`) nhưng Admin.to_dict không serialize vector (`:69`): cần xác nhận có yêu cầu đồng bộ khuôn mặt giáo viên hay chỉ sinh viên.

### B12 — MISSING / NEED CONFIRMATION: Student self access

Login tìm trong Admin (`app/routes.py:291`); Student chỉ có checkin_password và không có role/session/user mapping (`app/models.py:138`). `PERMISSIONS.md:27` đã ghi nhận chưa có STUDENT. Muốn sinh viên tự xem dữ liệu phải bổ sung danh tính liên kết student_id, lifecycle/activation/reset, scope chỉ mình và endpoint/profile/checkin history riêng; không biến checkin_password hiện tại thành mật khẩu login trực tiếp hoặc cấp chung sync giáo viên.

## Đề xuất phạm vi sau khi duyệt

1. **Ưu tiên 1 — Quyền và tài khoản:** `app/routes.py`, `app/repositories/sync_repository.py`, module policy/DTO dùng chung mới, `app/auth.py`, `app/models.py`, `PERMISSIONS.md`, OpenAPI. Sửa B01 trước; chuẩn hóa actor/canonical change rồi authorization, fail closed role. Các guard và validation không cần migration. Nếu duyệt thu hồi phiên/last admin policy: migration auth_version/session store và role constraint sau thống kê dữ liệu hiện hữu.
2. **Ưu tiên 2 — Đồng bộ và dữ liệu:** routes/repository/models + Android contract; scope epoch/revocation event, version/conflict handling, pagination ảnh, cleanup sinh trắc. Migration additive có thể gồm server timestamps, scope events/outbox; giữ tương thích client cũ trong giai đoạn chuyển tiếp. Không tự purge/tái hash/vector migration trong Phase 0.
3. **Ưu tiên 3 — Checkin/import/export/audit:** tách services import/checkin/report, chuẩn hóa parser; thêm session model và unique phù hợp sau duyệt nghiệp vụ; audit table + notification outbox; endpoint export có filter, scope và audit nếu cần. Quản lý admin bằng service riêng thay vì cho phép cập nhật security fields qua generic sync.
4. **Student:** phase/schema riêng sau xác nhận; migration user/account mapping + role/session; không triển khai mặc định trong đợt sửa quyền hiện tại.
5. **Triển khai:** compose production riêng, Redis private, bỏ --reload (`backend/docker-compose.yml:35`), bảo vệ proxy/TLS theo hạ tầng thực tế. main.py chạy debug=True khi gọi trực tiếp (`backend/server/main.py:6`); Dockerfile dùng gunicorn nên không kết luận container hiện chạy Flask debugger.

## Kế hoạch kiểm chứng sau duyệt (chưa chạy)

- DB/Redis/SMTP stub hoặc môi trường test cách ly có kiểm tra cứng tên database; không chạy integration hiện tại lên DB thật. Nhiều fixture gọi API commit độc lập, rollback của fixture db không rollback được request server (`tests/conftest.py:58`; `tests/test_role_access.py:203`).
- Ma trận 401/403 và scope cho anonymous/ADMIN/SUPER_ADMIN/unknown/deleted; cả list/object, aliases/case/whitespace, UPDATE/DELETE, UUID/natural key, batch mixed quyền. B01 cần regression trước thay đổi.
- Account: giữ Super Admin cuối dưới concurrent requests; password policy, lần đầu login, thay role/xóa user/reset password thu hồi refresh/access; reset mã sai/hết hạn/dùng lại/rate limiter unavailable; xác nhận không lộ secrets trong response/log.
- Sync: hai thiết bị, retry/idempotency, equal/future timestamps, partial success và counters đúng, batch cha-con/delete, quyền đổi giữa enqueue/commit, assignment/revocation cache và student tombstone, re-enrollment trả lại photo/vector.
- Checkin: enrollment/status/session, timezone, trùng từ hai UUID/thiết bị, sửa/xóa có audit; import malformed/oversize/duplicate/FK lỗi giữa file, ghi danh sinh viên cũ và job isolation/ownership.
- Report/export: filter và dữ liệu nằm trong scope, không serialize hash/vector/ảnh/mật khẩu/reset code, escaping CSV formula nếu mở bằng spreadsheet, notification khớp thay đổi đã commit.
- Migration: sao lưu và dry run trên bản sao, backfill additive theo batch, kiểm tra dữ liệu trùng trước unique, downgrade/rollback plan; không chạy upgrade/down/reset trên dữ liệu hiện tại.

## Kiểm chứng đã thực hiện và giới hạn

Đã đọc source và test assertions; Python ast.parse thành công cho 42 file .py của backend/server (không import app, không tạo pycache). Không chạy pytest vì nhiều test thực hiện POST/commit; không tuyên bố test suite pass. Không biết migration nào đã áp dụng, cấu hình TLS/firewall/secret thực tế, row counts/data quality, thư viện runtime hoặc behavior Android ngoài contract tham chiếu. Không truy cập hoặc in giá trị bí mật.
