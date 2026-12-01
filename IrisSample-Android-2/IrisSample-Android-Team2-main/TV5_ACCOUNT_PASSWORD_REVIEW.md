# TV5 — Rà soát đồng bộ mật khẩu tài khoản

Ngày rà soát: 23/11/2026. Phạm vi: credential tài khoản `admin`, không sửa credential điểm danh sinh viên.

## 1. Source và trạng thái Git

- Nhánh `main`, HEAD `425c4d98cfbb481c10e4e48cba1fa7c93aa6110a`.
- `git status --short` ban đầu rỗng, không có thay đổi chưa commit cần bảo toàn.
- Lịch sử liên quan: `9f18dd9` (Thuytien4325, preserve check-in password hashes) sửa `CheckinCredential`, `SQLiteSyncRepository`, test trigger và backend; `1a4023f` sửa quyền ADMIN/đồng bộ sau login; `6a604fb` tích hợp sửa bảo mật/đồng bộ; `2b237c4` sửa email admin; `be18c2c` sửa phân công giảng viên trong DatabaseHelper. Đây là thông tin Git, không suy đoán danh tính TV từ tên tác giả.
- Không checkout/reset/rebase/merge, không commit/push; không thao tác database người dùng.
- Không tìm thấy `AGENTS.md` trong cây repo qua `rg --files -g AGENTS.md`.

## 2. Database và credential

Các vị trí Android dưới đây tính từ `app/src/main/java/com/iritech/irissample/`.

| Dữ liệu | Nơi lưu và sử dụng |
| --- | --- |
| Tài khoản | SQLite `attendance.db`, bảng `admin`; `DatabaseHelper.java:137`, schema ban đầu và migration v22 (`:459`) |
| Định danh/quyền | `admin_id` PK, `email` UNIQUE NOT NULL, `role` NOT NULL mặc định ADMIN; các role dùng trong quyền là ADMIN và SUPER_ADMIN |
| Credential | `password TEXT` nullable; API ghi local bình thường lưu hash; tài khoản mới chỉ Pull có thể NULL |
| Reset | `reset_token TEXT`, `expire_at INTEGER`; token local lưu nguyên chuỗi, không hash |
| Metadata | `uuid`, `updated_at`; `sync_outbox.password_changed`; `sync_state.is_suppressed`; `sync_deferred` |
| Thông tin khác | full_name, date_of_birth, phone, gender, photo_path, description, admin_code, is_first_login, has_iris |

Không có Admin Entity/DAO Room riêng. `database/face/FaceDatabase.java:14` chỉ khai báo StudentEntity và FaceEmbeddingEntity. `database/face/FaceRepository.java:159` vẫn ghi bảng admin bằng SQL trong transaction Room; đây là đường ghi profile thực tế cần tính đến.

`students.checkin_password` là credential khác; không thay đổi phần này.

## 3. Tạo, đổi, xác thực và reset mật khẩu

- `RegisterAdminActivity.java:275,279` gọi `insertSuperAdmin`/`insertAdmin`; `DatabaseHelper.java:676,705` gọi `hashPassword` (`:613`) → `PasswordHash.create`.
- `PasswordHash.java:17` tạo PBKDF2-HMAC-SHA256, 210.000 vòng, salt ngẫu nhiên 16 byte, digest 32 byte. Định dạng: `pbkdf2_sha256$<iterations>$<salt Base64>$<digest Base64>`. API <26 dùng vòng HMAC tương đương; API >=26 dùng SecretKeyFactory. Không đổi thuật toán.
- `PasswordHash.verify` (`:28`) kiểm tra cấu trúc PBKDF2, số vòng 100.000–1.000.000, độ dài salt/digest và so sánh MessageDigest.isEqual. Hỗ trợ SHA-256 hex 64 ký tự cũ. Hàm dùng chung có fallback plaintext, nhưng `DatabaseHelper.verifyAdminPassword` (`:658`) có chốt `isHash` nên **tài khoản admin plaintext bị từ chối**.
- `authenticateUser` (`DatabaseHelper.java:651`) xác thực rồi đọc tài khoản theo email. SHA-256 cũ đúng sẽ được nâng cấp sang PBKDF2 trong `verifyAdminPassword`, tạo Outbox do password thay đổi.
- `ProfileActivity.java:599` gọi `FaceRepository.updateAdmin`; `FaceRepository.java:199,236` hash mật khẩu mới. `DatabaseHelper.updateAdmin` (`:804`) cũng hash nếu tham số password không rỗng; null/rỗng nghĩa là giữ mật khẩu cũ.
- Những API nhận mật khẩu người dùng luôn tạo hash mới, kể cả chuỗi người dùng nhập trông giống hash. Không nên thêm cơ chế tự coi input form là hash đáng tin. Đường chuyển dữ liệu hash đồng bộ là sanitizer, không phải API form.
- `PasswordResetHelper.createPasswordResetToken` (`:27`) dùng SecureRandom 32 byte, Base64 URL-safe không padding, hiệu lực 120 giây; `createPasswordResetTokenForIris` dùng 30 phút. Kiểm tra theo email + token + thời hạn. Reset thành công hash mật khẩu mới và xóa token/expire_at (`resetPassword`, `:102`). Token chỉ thuộc database local.
- Server Mode có đường riêng: `ResetPasswordActivity.java:193` POST `auth/password-reset/confirm` với mật khẩu mới; khi thành công hash input để cập nhật cache local qua `applyRemote` (`:212`), không phát Outbox. Đây là API auth, không phải payload sync Push.

## 4. Push tài khoản hiện tại

Luồng: ghi SQLite/Room → trigger → sync_outbox → `SQLiteSyncRepository.getPendingChanges` → `SyncManager` → `SyncPushRequest` → Retrofit `api/v1/sync/push`.

- `DatabaseHelper.createAdminSyncTriggers` (`:546`): INSERT đặt password_changed=1; UPDATE so sánh `NEW.password IS NOT OLD.password`; DELETE không kèm credential. Trigger chỉ chạy khi không suppressed. Outbox trigger không snapshot payload, nên repository thường đọc trạng thái hiện tại theo UUID.
- `SQLiteSyncRepository.java:34` đưa admin vào SYNC_TABLES; `getPendingChanges` (`:67`) đọc payload đã lưu nếu có, hoặc `loadPayload` (`:430`) SELECT các cột hiện tại.
- `sanitizePushPayload` (`:785`) chỉ giữ password của admin khi operation INSERT hoặc password_changed. PBKDF2/SHA-256 đã nhận dạng được giữ nguyên; plaintext không rỗng ở dữ liệu cũ được hash trước gửi. Không double-hash hash đã có ở đường này. UPDATE profile loại password.
- Tạo mới gửi các cột đọc được của admin (gồm admin_id, email, password hash, full_name, thông tin profile, role, admin_code, expire_at, is_first_login, has_iris, uuid, updated_at), trừ reset_token và các trường embedding bị lọc. Không có whitelist payload admin riêng chỉ gồm vài trường tối thiểu.
- `reset_token` luôn bị remove. `expire_at` vẫn có thể được gửi. password_changed là metadata local quyết định inclusion, không phải trường payload bắt buộc gửi Server.
- `SyncPushRequest` bọc device_id, client_timestamp và changes; `SyncApiService.java:18` định nghĩa endpoint thật có tiền tố `api/v1/`.
- Nguy cơ còn lại: nhiều Outbox cùng hàng có thể đọc cùng hash mới nhất và gửi trùng; payload snapshot cũ nếu đã tồn tại có thể khác dữ liệu mới. Retry cần Server idempotency/ordering theo change_id và quy tắc version; chưa kiểm thử Server sống.
- `PasswordHash.isHash` chỉ nhận dạng prefix PBKDF2/hex, không validate đầy đủ PBKDF2. Dữ liệu hash hỏng nhập trực tiếp SQLite có thể qua sanitizer; không đồng nghĩa đường tạo tài khoản bình thường sinh hash hỏng.

## 5. Pull và xung đột hiện tại

- `SyncApiService.java:21`: GET `api/v1/sync/pull?format=flat`, query after_seq và limit.
- `SQLiteSyncRepository.applyPulledChanges` (`:277`) dùng transaction, kiểm tra seq, suppress trigger và cập nhật last_seq trong cùng transaction.
- `upsertRemoteChange` (`:532`) chỉ nhận bảng thuộc SYNC_TABLES và tên cột có thật qua PRAGMA. Đây là whitelist bảng + schema, kết hợp blacklist cột; không phải whitelist role/profile theo API contract.
- `isRestrictedColumn` (`:752`) chặn password, reset_token, checkin_password, face_embedding, embedding. Ngoại lệ credential điểm danh đã được TV4 cài riêng; không sửa.
- **admin.password và reset_token đều bị bỏ qua tại vòng lặp `upsertRemoteChange` (`:621`).** Server trả hash cũng không lưu, không hash lại. Với hàng có sẵn: giữ nguyên password local. Với hàng admin mới: password NULL, không thể đăng nhập local bằng credential Server chỉ qua Pull.
- Các cột admin còn lại có trong schema được cập nhật, kể cả role, email, admin_id, expire_at và thông tin profile. uuid và updated_at lấy từ SyncChange, không lấy từ payload. full_name/email bắt buộc với insert theo constraint DB.
- `hasLocalPendingChange` (`:760`) xét PENDING và FAILED theo bảng + UUID hoặc natural key admin_id; có local change thì lưu nguyên change JSON vào sync_deferred, hoãn cả hàng. Sau hết pending/failed, lần Pull kế tiếp replay deferred. Bản ghi FAILED hết retry vẫn giữ bảo vệ/hoãn.
- **Không có so sánh updated_at local với remote trong upsert để chống ghi đè bản remote cũ.** Sau ACK, deferred profile có thể đè profile local; password vẫn không bị đè vì blacklist. DELETE remote có thể xóa tài khoản sau hết chặn pending; đây là xung đột chung ngoài phạm vi sửa TV5.
- Trigger suppression ngăn Pull phát Outbox và loop. `DatabaseHelper.applyRemote` (`:370`) cung cấp transaction/suppression cho cache login/reset Server.
- Không tìm thấy hàm `validatePushPayload()` trong source hiện tại; xử lý thực tế nằm ở sanitizer, model/request và applyPulledChanges. Không giả định có hàm này.
- sync_deferred lưu nguyên payload trước khi lọc. Nếu Server tương lai trả credential, dữ liệu ấy có thể tồn tại trong bảng deferred dù password không vào admin; cần quyết định contract trước.

## 6. Đăng nhập máy B và trạng thái tài khoản

- `LoginActivity.java:170`: chọn nhánh theo AndroidSyncPrefs.isServerMode. Standalone đọc SQLite bằng authenticateUser; cần email, password hash hợp lệ, role và thông tin tài khoản (admin_id/full_name; photo/vector ảnh hưởng bước xác thực bổ sung). Có ảnh/vector thì qua bước face/fallback hiện có.
- Server Mode: `attemptServerLogin` (`:732`) → `auth/AuthRepository.java:71` → POST `api/v1/auth/login`; sau đó GET `/api/v1/auth/me`. JWT/refresh token được lưu trong prefs. Sau xác thực Server, `LoginActivity.java:859–876` lưu tài khoản hiện tại vào SQLite và tạo hash từ mật khẩu vừa nhập qua applyRemote. Luồng này có thể tạo cache credential trên B mà **không cần Pull password**.
- Role lấy từ local row (Standalone) hoặc `/me` (Server), AccessPolicy đọc role trong database để kiểm quyền và từ chối role lạ. Không đổi cơ chế quyền.
- Schema admin local không có cột khóa/vô hiệu hóa và local verify không kiểm trạng thái này. Không thể khẳng định tài khoản khóa trên Server bị từ chối khi dùng cache offline. Server Mode phụ thuộc API trả lỗi và chính sách JWT của Server.
- `AccessPolicy.java:17–52` lưu phiên theo email, TTL 12 giờ. Đổi/reset password không tự gọi clearSession/signOut trong các đường được rà soát. Điều hướng về Login sau reset không chứng minh mọi phiên/JWT/thiết bị khác đã bị thu hồi.

## 7. Điều đã có và giới hạn bằng chứng

Đã có: tạo/đổi/reset lưu hash ở các đường ghi chuẩn; verify đúng/sai và hash SHA-256 cũ; salt ngẫu nhiên; trigger Outbox khi đổi credential; Push hash không double-hash, loại token; Pull chặn credential, bảo vệ local pending/failed, suppress loop; Server login tạo cache tài khoản hiện tại.

Backend **trong repo**, không phải bằng chứng Server đang deploy: `backend/server/app/models.py:68–89` Admin.to_dict mặc định include_password=False và không serialize reset_token; `backend/server/app/repositories/sync_repository.py:147` Pull dùng row.to_dict() cho admin. Push (`:522`) chấp nhận hash nhận dạng qua `_hash_password_if_needed` (`:44`), admin mới thiếu password bị từ chối. Chưa gọi API thật, chưa kiểm chứng A → Server → B.

Log: `SyncApiFactory.java:94–102` đặt HTTP logging NONE, redact Authorization; AuthRepository không cài body logger. Tuy nhiên `SQLiteSyncRepository.java:113` log exception parse payload, `RetrofitSyncApi.java:51,68` ghép thông điệp JSON exception, `SyncManager.java:257,339,368` ghi thông báo lỗi Server/exception. Các đường lỗi chưa có bằng chứng bảo đảm không chứa credential do Server phản chiếu hoặc JSON parser đưa vào message. Không tuyên bố “mọi log đều an toàn”; không in credential thực tế trong rà soát.

## 8. Phát hiện và thay đổi

1. Chặn Pull password khiến tài khoản mới qua Pull không có credential local: hành vi hiện tại, **BLOCKED — Chờ Nhóm 1 xác nhận**, không tự mở blacklist.
2. **Đã sửa:** reset token có cửa sổ TOCTOU: kiểm tra token/thời hạn riêng rồi UPDATE chỉ theo email trong `PasswordResetHelper.resetPassword`. Token bị tiêu thụ/thu hồi giữa hai bước vẫn có thể đổi mật khẩu. Test `resetRejectsTokenRevokedAfterValidation` mô phỏng việc thu hồi sau đọc, không dùng sleep hay race ngẫu nhiên, đã FAIL trên production cũ. Bản sửa tại `PasswordResetHelper.java:122–129` thêm điều kiện token và expire_at >= thời gian hiện tại vào cùng UPDATE đổi password/xóa token. Hai yêu cầu dùng cùng token không thể cùng ghi thành công; token hết hạn trong lúc hash cũng không được dùng để ghi.
3. Không có cơ chế local khóa tài khoản/thu hồi phiên theo phiên bản credential; đây là giới hạn đã xác nhận từ code, cần yêu cầu sản phẩm/Server, không tự thay đổi auth.

Các file thay đổi:

- `app/src/main/java/com/iritech/irissample/PasswordResetHelper.java`: sửa điều kiện UPDATE reset nêu trên; sửa comment hash cũ ghi nhầm SHA-256 hex. Không đổi tạo token hoặc thuật toán hash.
- `app/src/test/java/com/iritech/irissample/AccountPasswordSyncRobolectricTest.java`: 10 regression tests; chỉ dùng credential giả, không đưa hash/token vào thông báo assertion. Test setup/teardown xóa database trong sandbox Robolectric, không phải database thiết bị người dùng.
- `TV5_ACCOUNT_PASSWORD_REVIEW.md`: báo cáo rà soát này.

## 9. Kiểm thử và build

Lần gọi ban đầu không có JAVA_HOME/java trong PATH. Đã tìm JDK tại `D:\App\Android\jbr` và đặt JAVA_HOME riêng cho tiến trình chạy Gradle, không sửa cấu hình hệ thống/project. Lần thử sandbox bị chặn mạng khi tải Gradle; lần chạy với quyền phù hợp đã khởi động được build.

Lượt trước sửa production: 236 tests, 1 failure, 0 error; riêng lớp TV5 khi đó có 9 tests, 1 failure tại `resetRejectsTokenRevokedAfterValidation` (assertFalse, dòng 179 ở phiên bản test trước khi thêm test salt hai tài khoản). Đây là lỗi production đã tồn tại, được test mới phát hiện; không phải sửa test để che lỗi. Lệnh kết thúc exit 1, không kết luận assemble/lint PASS ở lượt đó. Sau đó bổ sung test salt hai tài khoản và sửa production.

**Kết quả cuối:** chạy `gradlew.bat :app:testDebugUnitTest :app:assembleDebug :app:lintDebug` với JAVA_HOME nêu trên, exit 0, `BUILD SUCCESSFUL in 2m 36s`.

| Kiểm tra | Kết quả thực tế |
| --- | --- |
| testDebugUnitTest | PASS: XML tổng 237 tests, 0 failures, 0 errors, 0 skipped |
| AccountPasswordSyncRobolectricTest | PASS: cả 10 tests, không skip |
| assembleDebug | PASS; APK `app/build/outputs/apk/debug/app-debug.apk` |
| lintDebug | PASS về exit code; báo cáo **0 errors, 668 warnings**; không tắt kiểm tra hoặc sửa baseline |
| git diff --check | PASS, exit 0 |

Các test cũ, gồm test credential điểm danh và trigger sync, nằm trong lượt unit test đầy đủ. Lint còn nhiều warnings; chưa chạy so sánh lint trên HEAD nguyên bản trong checkout riêng nên không khẳng định mọi warning đều có sẵn hoặc phát sinh từ thay đổi này. Những báo cáo build cũ tồn tại trước lượt chạy không được dùng làm bằng chứng PASS cuối.

10 test TV5 bao phủ:

| Test | Hành vi |
| --- | --- |
| creationUsesSaltedHashAndPushPreservesIt | Tạo admin lưu PBKDF2; đúng/sai; Push giữ nguyên hash, loại reset_token |
| twoAccountsWithSamePasswordUseDifferentSalts | Admin và Super Admin dùng cùng mật khẩu có hash khác nhau, vẫn verify được |
| changePasswordCreatesOutboxAndProfileUpdateOmitsPassword | Đổi mật khẩu vô hiệu mật khẩu cũ; Outbox mang hash mới; profile-only không gửi password |
| resetConsumesTokenAndNeverPushesToken | Reset thành công, xóa token, chặn replay tuần tự, Push hash không token |
| pullIgnoresCredentialsAndDoesNotCreateOutbox | Pull cập nhật profile nhưng giữ password local, bỏ reset_token và không sinh Outbox |
| pullDefersRowWithPendingLocalChange | Hoãn hàng pending; replay sau ACK vẫn giữ password local |
| newPulledAccountHasNoLocalCredential | Chốt hành vi hiện tại: account mới Pull có NULL password, local login thất bại |
| legacySha256IsVerifiedAndUpgraded | SHA-256 cũ đúng được nâng cấp PBKDF2 và tạo Outbox |
| adminAuthenticationRejectsLegacyPlaintext | Chốt guard admin từ chối dữ liệu plaintext cũ |
| resetRejectsTokenRevokedAfterValidation | Token bị thu hồi sau validation không được phép cập nhật password |

Không có test end-to-end hai thiết bị/Server thật hoặc kiểm thử đảm bảo mọi đường lỗi log đều không lộ credential. Các kết luận tương ứng trong báo cáo là đọc source/giới hạn, không phải PASS runtime.

Không tuyên bố CI/CD PASS: chưa chạy GitHub Actions trong lần rà soát này.

## 10. BLOCKED — Chờ Nhóm 1 xác nhận

1. Mục tiêu B là Server login trước rồi cache credential, hay bắt buộc offline login tài khoản chỉ nhận từ Pull? Ai được phép nhận hash của tài khoản nào?
2. `/api/v1/sync/pull` trên bản deploy có trả admin.password không? Missing/null/empty nghĩa gì? Nếu có, định dạng/thuật toán/số vòng/salt/encoding nào được hỗ trợ? Repo backend hiện mặc định không trả.
3. `/sync/push` nhận PBKDF2 210.000 vòng và SHA-256 cũ nguyên dạng hay có biến đổi? UPDATE thiếu password phải giữ credential; null/rỗng xử lý ra sao?
4. Version/conflict rule khi hai máy cùng đổi mật khẩu; idempotency của change_id/retry, thứ tự timestamp/seq, và cách xử lý deferred sau ACK là gì?
5. Chính sách thu hồi JWT/refresh token/phiên offline và khóa tài khoản sau đổi/reset password là gì? Có credential_version/is_active không?
6. reset_token/expire_at phải chỉ local hay API auth quản lý? Cần loại cả expire_at khỏi sync không? Server có bảo đảm không phản chiếu credential trong error message?

Chưa thay đổi blacklist/whitelist password, thuật toán hash, login/role, schema hoặc dữ liệu sinh viên/điểm danh/embedding/điều phối sync. TV5 end-to-end chưa thể kết luận hoàn tất khi contract và kiểm thử Server thật còn thiếu.
