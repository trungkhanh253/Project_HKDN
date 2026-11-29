# Phase 0 — Android: tài khoản, phân quyền và vòng đời dữ liệu

Ngày kiểm tra: 2026-11-27. Chỉ đọc mã nguồn hiện tại; không sửa source, không chạy test/build hoặc mở database, không commit/push. Báo cáo phản ánh cả thay đổi có sẵn trong working tree; chưa xác nhận bằng chạy ứng dụng. Các đường dẫn bên dưới tính từ gốc repository.

## Kết luận chính

- Đã có phân quyền ADMIN/SUPER_ADMIN và ownership theo giảng viên được phân công; chưa có tài khoản hay phiên đăng nhập STUDENT. Không thể thêm self-service an toàn chỉ bằng một màn hình mới.
- Room và SQLiteOpenHelper cùng dùng `attendance.db`, schema hiện tại **24**. Không tạo database sinh viên riêng để mở rộng tính năng.
- Hủy ghi danh hiện xóa luôn lịch sử điểm danh của môn; xóa sinh viên toàn cục xóa toàn bộ lịch sử. Đây là hành vi hiện hữu được lập trình rõ, cần chốt chính sách lưu giữ trước khi thay đổi.
- Vector 192 chiều đang lưu là **khuôn mặt**. `has_iris` là cờ; luồng đăng nhập Iris hiện bị comment, không chứng minh đã có xác thực mống mắt hoạt động.

## Bằng chứng kiến trúc và quyền hiện có

| Phân loại | Bằng chứng | Nhận định |
|---|---|---|
| Đã có | `app/src/main/java/com/iritech/irissample/AccessPolicy.java:54` | Mọi action từ chối role ngoài ADMIN/SUPER_ADMIN; SUPER_ADMIN được mọi action. ADMIN được profile, danh sách môn, tạo môn, xem sinh viên toàn cục, demo; xem/sửa môn, xem/sửa/import/hủy ghi danh sinh viên và điểm danh phải thuộc môn của mình. ADMIN không có quản lý admin, backup, xóa sinh viên toàn cục, gửi email. |
| Đã có | `app/src/main/java/com/iritech/irissample/AccessPolicy.java:79`; `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:1024` | Role đọc lại từ DB theo email; ownership là `instructor_id`, không phải `created_by`. Không tin role truyền trong intent hay `signIn(email,role,id)` vì overload chỉ giữ email (`AccessPolicy.java:24`). |
| Đã có | `app/src/main/java/com/iritech/irissample/AccessPolicy.java:89` | ADMIN chỉ sửa sinh viên đã ghi danh môn được phân công; cho phép tạo ID chưa tồn tại. |
| Đã có | `app/src/main/java/com/iritech/irissample/AccessPolicy.java:19`; `app/src/main/java/com/iritech/irissample/AccessPolicy.java:35` | Session local lưu email và thời điểm, TTL 12 giờ. Không có principal student trong session. |
| Đã có | `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:651`; `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:658` | Đăng nhập local chỉ bảng admin, xác minh password hash và nâng hash cũ. |
| Đã có | `app/src/main/java/com/iritech/irissample/auth/AuthRepository.java:81`; `app/src/main/java/com/iritech/irissample/LoginActivity.java:861` | Luồng server yêu cầu response chứa admin và role ADMIN/SUPER_ADMIN. |
| Đã có | `app/src/main/java/com/iritech/irissample/database/face/FaceDatabase.java:14`; `app/src/main/java/com/iritech/irissample/database/face/FaceDatabase.java:29` | Room chỉ quản lý entity students + face_embeddings, bootstrap các bảng nghiệp vụ bằng DatabaseHelper trước khi Room validate; cùng file attendance.db, TRUNCATE journal, bật foreign keys. |
| Đã có | `app/src/main/java/com/iritech/irissample/database/StudentSchema.java:7`; `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:244` | Version 24; hỗ trợ nâng từ 20..23 lên 24; từ chối thấp hơn 20; migration có foreign_key_check và cập nhật Room identity hash. Không có destructive fallback trong FaceDatabase. |
| Đã có | `app/src/main/java/com/iritech/irissample/database/StudentDao.java:12`; `app/src/main/java/com/iritech/irissample/database/StudentRepository.java:54` | INSERT/UPDATE thay vì REPLACE parent; save student + enrollment nằm trong transaction, giữ uuid/embedding cũ nếu không có ảnh mới. |
| Đã có | `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:292`; `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:343` | UUID, updated_at, trigger outbox, tombstone DELETE, suppression cho remote apply. |
| Đã có | `app/src/main/java/com/iritech/irissample/ServerSessionCoordinator.java:45`; `app/src/main/java/com/iritech/irissample/sync/worker/SyncWorkScheduler.java:78` | Đổi tài khoản/scope có drain outbox trước khi xóa cache; chưa gửi hết thì ngăn chuyển. Logout server cũng drain trước khi clear token (`ServerSessionCoordinator.java:98`). |

## Các điểm thiếu, lỗi và quyết định cần chốt

### A1 — Cao — Thiếu: student login và self-service

`StudentEntity.java:11` chỉ có hồ sơ, checkin_password, embedding, uuid, updated_at; không có liên kết tài khoản, trạng thái tài khoản, vai trò, phiên hay reset credential. `DatabaseHelper.java:1099` xác minh checkin password bằng student_id phục vụ điểm danh; `CheckinAuthentication.java:11` chỉ trả tên. `AccessPolicy.java:55` từ chối STUDENT; test `app/src/test/java/com/iritech/irissample/AccessPolicyTest.java:7` còn khẳng định hành vi này.

Đề xuất sau duyệt: principal rõ loại tài khoản và ID ổn định, student session và API `/me` tương ứng; chỉ cho xem/sửa dữ liệu thuộc student_id của principal. Không tái sử dụng password điểm danh làm password đăng nhập nếu chưa có quyết định sản phẩm và kế hoạch chuyển đổi. Phải thống nhất server trước vì response Android hiện chỉ hiểu admin.

### A2 — Cao — Cần xác nhận: lưu giữ khi hủy ghi danh/xóa

`DatabaseHelper.java:1146` xóa toàn bộ checkin_history rồi enrollment rồi student trong transaction. `DatabaseHelper.java:1169` xóa history của cặp student/subject rồi xóa enrollment. `StudentListActivity.java:902` chỉ nói sinh viên còn ở các môn khác, không nói rõ history môn hiện tại bị xóa. Đồng bộ remote student/subject DELETE cũng xóa các bảng con (`sync/data/SQLiteSyncRepository.java:598`).

Nếu yêu cầu lưu lịch sử sau hủy ghi danh, đây là khoảng cách chức năng mức cao: dùng trạng thái inactive/withdrawn + thời điểm, giữ enrollment và history; query điểm danh mới phải lọc enrollment đang hiệu lực. Nếu yêu cầu xóa vĩnh viễn, giữ quyền SUPER_ADMIN và mô tả mất lịch sử rõ ràng. Cần phân biệt withdraw, archive, deactivate account và erase biometric. Thay đổi retention phải đồng bộ Android/server; sửa Android riêng không đủ.

### A3 — Trung bình — Lỗi: cache khuôn mặt admin còn lại sau đổi account/scope và remote delete

`DatabaseHelper.java:436` clearServerCache xóa sáu bảng nghiệp vụ, outbox/deferred nhưng **không xóa face_embeddings**. `FaceRepository.java:58` vẫn lấy mọi embedding admin theo user_type, không JOIN admin hiện hữu. `SQLiteSyncRepository.java:591` remote DELETE không dọn embedding admin; trái lại local deleteAdmin có dọn (`DatabaseHelper.java:757`). Kết quả có thể còn mẫu admin đã ngoài scope/đã xóa, tham gia duplicate matching và backup tiếp theo. Chưa chứng minh được đăng nhập trái quyền vì login còn kiểm tra admin tồn tại.

Đề xuất: dọn mẫu admin trong cùng transaction khi xóa/cache reset, nhất quán giữa local và remote; cleanup orphan có kiểm soát, xác minh không xóa mẫu đang cần cho chế độ local. Cần kiểm tra cả file ảnh orphan.

### A4 — Trung bình — Cần cải thiện: sửa hồ sơ sinh viên là sửa dữ liệu dùng chung

`AccessPolicy.java:89` cho ADMIN sửa sinh viên có enrollment trong môn mình; `StudentRepository.java:62` cập nhật hàng students dùng chung. Thay tên/email/phone/password/ảnh của sinh viên đó ảnh hưởng mọi môn. Đây là hành vi hiện có, chưa tự nó chứng minh vi phạm yêu cầu. Cần chốt giảng viên có quyền sửa hồ sơ toàn cục hay chỉ membership/attendance của môn; self-service sẽ cần tách field được phép sửa và field do trường quản lý.

### A5 — Trung bình — Cần cải thiện: invariant vòng đời admin chỉ nằm ở UI

`AdminDetailActivity.java:470` và `AdminListActivity.java:367` recheck quyền và chỉ xóa role ADMIN, nên đường UI được bảo vệ. Tuy nhiên `DatabaseHelper.java:747` deleteAdmin không kiểm tra actor, target role hay last-super-admin; `insertSuperAdmin` (`:676`) không tự đảm bảo singleton. Hiện bootstrap dựa vào `isSuperAdminExists` (`RegisterAdminActivity.java:127`, recheck `:187`). Không khẳng định có đường khai thác trực tiếp từ bên ngoài; cần đặt invariant tại service/repository để caller mới không vô tình bỏ qua.

Xóa admin hiện giữ môn, đưa instructor về NULL và status UNASSIGNED (`DatabaseHelper.java:751`), created_by được FK SET NULL (`:165`). Không thấy deactivation/transfer ownership/audit log trong schema admin (`:137`). Cần quyết định chuyển giao môn trước khóa tài khoản, phân biệt disable và hard delete, chính sách nhiều SUPER_ADMIN và khôi phục chủ sở hữu cuối.

### A6 — Trung bình — Lỗi: dọn ảnh trước transaction và không nhất quán giữa các màn hình

`AdminDetailActivity.java:477` và `StudentListActivity.java:884` xóa ảnh trước khi delete DB trả thành công; DB thất bại có thể để hồ sơ tồn tại nhưng ảnh mất. `StudentManagementActivity.java:344` chỉ xóa DB, không gọi dọn ảnh; `AdminListActivity.java:370` tương tự. Local student embedding trong hàng students nên bị xóa cùng hàng; ảnh filesystem không có transaction chung.

Đề xuất một thao tác xóa dùng chung: commit DB rồi dọn file không còn tham chiếu, hoặc staging + rollback; dùng cùng đường cho mọi UI và remote deletion. Không xóa ảnh nếu chỉ hủy ghi danh một môn.

### A7 — Cao — Cần xác minh: backup/restore và đồng bộ đồng thời

Đã có mã hóa AES/GCM, PBKDF2, salt/IV ngẫu nhiên (`EncryptionHelper.java:42`, `:67`); archive DB + avatars; restore staging, integrity_check, giới hạn schema 20..24 (`BackupRestoreHelper.java:203`), Room validation, rollback DB/ảnh (`:224`, `:248`), cleanup temp. Backup/restore UI chỉ SUPER_ADMIN (`BackupRestoreActivity.java:69`, `:299`), backup xác minh password admin (`:185`).

Rủi ro cần test có kiểm soát: performRestore chạy thread riêng (`BackupRestoreActivity.java:307`) và helper thay file DB (`BackupRestoreHelper.java:214`) nhưng không thấy acquire cùng lock `SyncWorkScheduler.class`, pause worker hoặc chặn tác vụ ghi student. Trong khi sync chạy dưới `SyncWorkScheduler.syncWithScope` synchronized (`:103`), restore không dùng khóa đó. Đóng Room/DatabaseHelper singleton không đủ chứng minh mọi repository/worker đã ngừng. Đây là đánh giá tĩnh, chưa tái hiện corruption.

### A8 — Cao — Cần chốt: restore là phục hồi local hay nhập lại vào server

`BackupRestoreHelper.java:245` gọi resetSyncAfterRestore; `DatabaseHelper.java:429` đặt cursor 0, xóa deferred rồi enqueue toàn bộ dữ liệu để đẩy lên server. File backup không chứa manifest server/account/scope được kiểm tra trong luồng restore đã đọc; AndroidSyncPrefs và phiên đăng nhập hiện tại không nằm trong DB backup. Cần quyết định restore sang server khác/account khác có được phép không, stale record có được hồi sinh không, và khi nào phải đăng nhập lại. Không khẳng định server sẽ chấp nhận dữ liệu trái quyền; cần audit server tương ứng.

## Khuôn mặt và Iris

- `database/face/FaceEmbeddingConverter.java:13`: 192 float / 768 bytes; sinh viên lưu students.embedding, admin lưu face_embeddings (`FaceRepository.java:58`). `SQLiteSyncRepository.java:498` ánh xạ BLOB thành face_embedding JSON và `:853` kiểm tra kích thước.
- `DatabaseHelper.java:58`: `has_iris` là cờ trạng thái admin. `LoginActivity.java:456` chỉ kiểm tra có admin cờ Iris, lời gọi CaptureActivity/ACTION_IDENTIFY bị comment (`:464`). Không dùng vector face làm bằng chứng đã triển khai Iris. Muốn bật Iris cần audit SDK/template storage/license/hardware và kế hoạch riêng.

## Đề xuất pha và file cần thay đổi (chưa thực hiện)

| Pha | Công việc sau phê duyệt | File/phạm vi dự kiến |
|---|---|---|
| 1 | Chốt ma trận quyền, student principal, field tự sửa, retention/withdraw, account disable, singleton/multiple super admin, restore/server policy | Hợp đồng Android/server và đặc tả; chưa migration trước khi chốt |
| 2 | Thống nhất transaction, xóa/cache cleanup, tài khoản và authorization tại service/repository; quiesce sync khi backup/restore | AccessPolicy.java, DatabaseHelper.java, ServerSessionCoordinator.java, BackupRestoreHelper.java, BackupRestoreActivity.java, AdminDetailActivity.java, AdminListActivity.java, StudentListActivity.java, StudentManagementActivity.java, sync/data/SQLiteSyncRepository.java, sync/worker/SyncWorkScheduler.java |
| 3 | Student login và self-service với server principal; session phân loại role/ID; API chỉ trả dữ liệu own | auth/AuthApi.java, AuthRepository.java, LoginResponse.java, MeResponse.java, AuthTokenStore.java, LoginActivity.java, AccessPolicy.java; thêm UI/repository riêng theo phạm vi đã duyệt |
| 4 | Retention/account status, migration và sync protocol tương ứng | database/StudentSchema.java, StudentEntity.java, StudentDao.java, StudentRepository.java, database/face/FaceDatabase.java, DatabaseHelper.java, app/schemas/...; server schema/endpoint/sync adapter tương ứng |

Nếu cần schema mới, dự kiến **24 → 25** chỉ sau chốt model: thêm student account link/status hoặc bảng identity riêng (không mặc định dùng email làm key); enrollment active/withdrawn/ended_at; admin account status nếu được chọn. Không cần đổi schema để sửa cleanup hoặc khóa restore. Giữ dữ liệu lịch sử, UUID, outbox/deferred và foreign keys; cập nhật Room export/identity đồng bộ, không hardcode hash cũ cho schema mới. Không tự chuyển checkin_password thành login_password; không tự chuyển template Iris từ face vector.

## Kế hoạch xác minh sau phê duyệt

Chưa chạy bất cứ test nào trong Phase 0. Test có DB phải chạy trên fixture/in-memory hoặc emulator riêng, không database thật.

1. Mở rộng AccessPolicyTest/AccessPolicyRobolectricTest: ma trận role, unknown/disabled, đổi role khi callback chờ, giả ID/intent, student chỉ đọc/sửa own; giảng viên không sửa môn người khác.
2. Migration: fixture 20,21,22,23,24 → version mới; counts/foreign_key_check, giữ UUID/password/face/history/outbox, Room validation; nâng thất bại rollback và từ chối schema không hỗ trợ. `DatabaseV21SyncTest.java:72` đã có nền test giữ dữ liệu từ v20, không chứng minh các case mới đã pass.
3. Retention: withdraw giữ history nếu policy chọn; điểm danh mới bị chặn; reenroll không làm mất lịch sử; xóa global xử lý đúng mọi child/ảnh/vector; tách erase biometric khỏi account.
4. Admin lifecycle: chặn xóa SUPER_ADMIN cuối tại service; disable/reassign không mất môn; remote delete/cache/scope switch loại mẫu orphan; hai màn admin có cùng cleanup semantics.
5. Backup/restore: existing CheckinBackupRestoreRobolectricTest có raw/ZIP, sai password và cleanup (`:43`, `:51`, `:57`); bổ sung tamper/truncated/schema quá mới/thiếu bảng, fault injection rollback, restore khi sync và ghi ảnh đang chạy, cross-device/account/server và stale tombstone.
6. Sync: create/update/delete account và withdrawn enrollment, pull order/deferred FK, pending conflict, scope đổi khi outbox pending, restore không tự hồi sinh dữ liệu đã xóa; vector 192 float hữu hạn, credential không xuất plaintext.

Giới hạn: chưa audit đầy đủ backend trong báo cáo con này, chưa kiểm tra thiết bị/Iris SDK, không đọc dữ liệu người dùng hoặc secrets. Findings A7/A8 là rủi ro luồng cần xác minh, không được mô tả là lỗi tái hiện hoặc khai thác đã chứng minh.
