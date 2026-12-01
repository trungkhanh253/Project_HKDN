# TV5 — Kiểm tra đăng nhập Server

Ngày: 23/11/2026. Phạm vi: đăng nhập Admin/Super Admin qua API và cache tài khoản sau xác thực.

## 1. Branch, commit và trạng thái Git

- Branch `main`; HEAD `425c4d98cfbb481c10e4e48cba1fa7c93aa6110a` (Merge pull request #27).
- Khi bắt đầu giai đoạn này: `PasswordResetHelper.java` đã sửa chưa commit; `TV5_ACCOUNT_PASSWORD_REVIEW.md` và `AccountPasswordSyncRobolectricTest.java` là file mới chưa commit từ giai đoạn 1. Giữ nguyên cả ba.
- Đã đọc báo cáo cũ và đọc lại source. Không dùng kết quả test cũ làm kết quả giai đoạn này.
- Không checkout/reset/rebase/merge; không commit/push; không xóa database hoặc dữ liệu thiết bị người dùng.

## 2. API contract đã xác nhận

- Máy B đăng nhập qua API Server. `/sync/pull` **không trả `admin.password`, kể cả hash**; không triển khai Pull password.
- Endpoint hiện có: POST `/api/v1/auth/login` với email/password; GET `/api/v1/auth/me` với Bearer access token; POST `/api/v1/auth/refresh` với refresh_token. Không thêm endpoint/trường JSON mới.
- Login trả access_token, refresh_token và admin; `/me` trả admin, có admin_id/email/full_name/role và các thông tin profile hiện có.
- Cache lấy danh tính/quyền từ `/me`; yêu cầu admin_id giữa login và me trùng nhau. Chỉ nhận role ADMIN hoặc SUPER_ADMIN; không suy ra quyền từ input hoặc giá trị mặc định của SQLite.
- POST `/api/v1/sync/push` tiếp tục nhận hash tài khoản qua changes; password_changed là metadata local. Không gửi reset_token.
- Credential/biometric sinh viên đã thống nhất thuộc phạm vi riêng. Không sửa students.checkin_password, vector hoặc luồng nhận diện.
- Các câu hỏi Pull password trong báo cáo giai đoạn 1 đã được yêu cầu mới giải quyết: không còn chờ mở blacklist. Báo cáo giai đoạn 1 được giữ làm lịch sử, không phải contract hiện hành.

## 3. Luồng Server Mode thực tế sau sửa

Các đường dẫn Java dưới đây tính từ `app/src/main/java/com/iritech/irissample/`.

1. `LoginActivity.attemptServerLogin` (`LoginActivity.java:743`) gọi AuthRepository qua Retrofit. Server Mode không fallback sang SQLite khi lỗi mạng hoặc sai mật khẩu. Standalone giữ hành vi hiện có.
2. `auth/AuthRepository.java` giữ access/refresh token của lần đăng nhập trong `AuthTokenStore.Memory`. Chưa ghi token, account ID, AccessPolicy session hay bật auto-sync vào cấu hình đang dùng.
3. Gọi `/me` với token tạm. `TokenAuthenticator` dùng cùng kho token tạm để refresh nếu access hết hạn; retry tối đa một lần như cơ chế cũ. Refresh lỗi không xóa token phiên đã lưu trước đó.
4. LoginActivity kiểm tra Activity/lần đăng nhập còn hiệu lực, các trường định danh bắt buộc, role hợp lệ và admin_id nhất quán. `/me` lỗi hoặc dữ liệu sai thì dừng, xóa input và token tạm, không tạo phiên mới.
5. `ServerLoginCache.save` (`ServerLoginCache.java:13`) chặn đổi account ID, legacy cache có cursor nhưng không rõ account, scope đã invalid và dữ liệu nghiệp vụ không rõ chủ sở hữu. Chặn admin còn Outbox PENDING/FAILED. Không gọi clearServerCache hoặc reset cursor.
6. Trong `DatabaseHelper.applyRemote`, ghi đúng tài khoản theo admin_id; dùng hash PBKDF2 của mật khẩu vừa được Server xác thực; cập nhật role từ `/me`. INSERT dùng insertOrThrow và kiểm tra UPDATE, không bỏ qua conflict. Transaction rollback khi ghi lỗi; suppression ngăn sinh Outbox.
7. Sau cache thành công, `AndroidSyncPrefs.saveServerLogin` (`:150`) ghi token/account ID/auto-sync bằng một SharedPreferences edit. Nếu commit báo thất bại, thử phục hồi giá trị trước đó và không vào màn hình chính.
8. Chỉ sau các bước trên mới tạo AccessPolicy session và điều hướng MainActivity. Lịch sync chạy sau xác thực; lỗi lập lịch không biến thành lỗi xác thực hoặc ghi exception nhạy cảm vào log.

Không thêm offline login, revoke, trường credential_version hoặc cơ chế refresh mới trên Server.

## 4. Lỗi phát hiện

| Lỗi đã xác nhận từ source/test | Xử lý |
| --- | --- |
| Token/account ID được lưu trước `/me`; `/me` thất bại vẫn để token mới trong prefs | Dùng token tạm, chỉ công bố phiên sau xác thực/cache |
| Login gọi clearServerCache trước `/me`, kể cả đăng nhập lại cùng tài khoản có cursor | Loại đường xóa cache khỏi login; giữ cursor/dữ liệu; chặn đổi phạm vi cần phối hợp |
| `CONFLICT_IGNORE` insert cache không kiểm tra kết quả nhưng vẫn vào Main | insertOrThrow + kiểm tra UPDATE trong transaction; không tạo phiên nếu cache lỗi |
| `/me` trả admin_id khác hoặc role không hợp lệ vẫn được dùng | Kiểm tra identity và role trước cache/điều hướng |
| Error body hoặc exception message có thể xuất hiện trong lỗi trên UI | Thông báo cố định, không hiển thị raw response/exception |
| Callback đến sau khi Activity bị đóng có thể tiếp tục xử lý | Chốt theo số lần đăng nhập và lifecycle; discard token tạm |
| Cache có thể ghi đè admin đang chờ Push | Chặn PENDING/FAILED của tài khoản liên quan |
| Refresh JSON hỏng có thể ném RuntimeException | Từ chối phản hồi hỏng; không đổi token và không log nội dung |

Không phát hiện đường cache lấy password hash từ Server để hash lại: cache vẫn hash input plaintext đã xác thực. Test kiểm tra hash mới verify được, không chỉ kiểm tra prefix.

## 5. File đã sửa và lý do

- `LoginActivity.java`: thứ tự xác thực/cache/phiên, kiểm role/identity/lifecycle, lỗi an toàn, bỏ xóa cache; thêm seam truyền repository và lập lịch để test không gọi dịch vụ bên ngoài.
- `auth/AuthRepository.java`: token tạm, header `/me` đúng token của lần login, lỗi cố định, cho truyền AuthApi trong test.
- `auth/AuthTokenStore.java` (mới): kho token bộ nhớ và adapter tới prefs cho authenticator hiện có.
- `auth/TokenAuthenticator.java`: truyền kho token/client, giữ default persisted cho các caller cũ, từ chối JSON/token refresh hỏng. Không đổi endpoint, request shape, revoke policy hoặc giới hạn retry.
- `ServerLoginCache.java` (mới): kiểm tra phạm vi/Outbox và ghi cache transaction có suppression, không xóa dữ liệu.
- `sync/data/AndroidSyncPrefs.java`: thêm thao tác công bố phiên trong một edit; không đổi schema/key cũ hoặc ISyncPrefs.
- `ServerLoginRobolectricTest.java`, `auth/TokenAuthenticatorRobolectricTest.java` (mới): 20 test login/cache/UI và 9 test refresh.
- `backend/server/tests/test_tv5_server_login.py` (mới): 2 unit test compatibility/serialization và 2 trường hợp integration PostgreSQL theo role, dùng API routes thật khi có database test riêng.
- Báo cáo này. Không sửa production backend, SQLiteSyncRepository, SyncManager, SyncWorkScheduler, DatabaseHelper, PasswordHash hoặc AccessPolicy trong giai đoạn 2.

Phần giao thoa TV1/TV6 đã đề xuất trong kế hoạch và người dùng chọn chặn trường hợp cần xóa cache. Bản sửa chỉ chặn ở login, không thiết kế lại đồng bộ/phân vùng dữ liệu.

## 6. Test trước/sau sửa

- Baseline sau khi cấu hình test harness đúng: **5 tests, 5 failures**. Chỉ thêm seam truyền API/lập lịch; chưa đổi hành vi login. Các lỗi là tạo session từ identity sai/cache conflict; phản chiếu nội dung nhạy cảm giả qua lỗi mạng/HTTP; token mới ghi vào prefs khi `/me` thất bại.
- Hai lượt chuẩn bị harness trước baseline cuối gặp callback chạy sai thread và WorkManager chưa init trong Robolectric. Đã cấu hình callback executor main thread và override phần lập lịch trong test; không coi các lỗi harness đó là lỗi production.
- Sau sửa: 5 test tái hiện đều PASS; tiếp tục mở rộng bộ login/refresh. Không bỏ/ignore test; không đổi kỳ vọng để chấp nhận hành vi sai.
- `PasswordResetHelper` và 10 test giai đoạn 1 vẫn giữ nguyên.

## 7. Tổng unit test PASS/FAIL

Lượt kiểm tra đầy đủ giai đoạn 2: **266 tests PASS, 0 failures, 0 errors, 0 skipped**, tổng hợp từ XML Gradle mới tạo. Trong đó:

| Bộ test | Số test | Kết quả |
| --- | --- | --- |
| ServerLoginRobolectricTest (mới) | 20 | PASS |
| TokenAuthenticatorRobolectricTest (mới) | 9 | PASS |
| AccountPasswordSyncRobolectricTest (giai đoạn 1) | 10 | PASS |
| Các unit test còn lại | 227 | PASS |

Đây là unit/Robolectric/mock; không tính là PASS integration Server. Tổng 237 của giai đoạn 1 chỉ là mốc lịch sử, không được thay cho kết quả mới.

## 8. Build/lint và lệnh kiểm tra

Lệnh Android:

```powershell
$env:JAVA_HOME='D:\App\Android\jbr'
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug :app:lintDebug --stacktrace
git diff --check
```

Lượt đầy đủ đã hoàn tất exit 0, `BUILD SUCCESSFUL in 2m 27s`: testDebugUnitTest PASS, assembleDebug PASS, lintDebug PASS về exit code. Lint báo **0 errors, 656 warnings**; không kết luận mọi warning đều có sẵn vì không chạy lint trên checkout HEAD riêng. APK: `app/build/outputs/apk/debug/app-debug.apk`.

Sau chỉnh câu thông báo lỗi người dùng, đã chạy lại cùng lệnh trên source cuối: **exit 0, BUILD SUCCESSFUL in 2m 17s**, vẫn 266 tests PASS, build/lint thành công; lint 0 errors, 656 warnings.

`git diff --check` PASS, exit 0. Không tắt lint, không sửa baseline CI, không thêm continue-on-error. Chưa chạy GitHub Actions, không tuyên bố GitHub CI/CD PASS.

## 9. Các trường hợp kiểm thử bằng mock/unit

- Retrofit/OkHttp interceptor giả lập JSON HTTP và timeout; callback chạy main thread. Test bấm nút Login và kiểm tra điều hướng/session/database/prefs, không chỉ gọi hàm cache trực tiếp.
- ADMIN, SUPER_ADMIN: giữ role `/me`, kiểm quyền ADMIN_MANAGE qua AccessPolicy và role truyền vào MainActivity; không tự nâng quyền ADMIN.
- Sai mật khẩu, email không tồn tại, role lạ, thiếu ID, identity không khớp, JSON hỏng, timeout, `/me` lỗi HTTP/401: không tạo session/cache sai hoặc thay token cũ.
- Cache mới lưu PBKDF2 verify được; không plaintext/double-hash; không Outbox. Login lại với mật khẩu Server mới cập nhật cache; password cũ bị transport giả lập từ chối, không thay hash cache.
- PENDING/FAILED admin, cache khác account hoặc scope không rõ: bị chặn; giữ dữ liệu. Login lại cùng account giữ cursor và dữ liệu sinh viên.
- Phản hồi sau Activity destroy không tạo cache/session. Dữ liệu nhạy cảm giả trong exception/HTTP error không lên UI; kiểm tra Logcat cho marker ở đường timeout.
- Refresh: request đúng endpoint/body; token mới dùng cho retry; 401 lần hai không refresh tiếp; login 401 không refresh; thiếu refresh token; refresh 401; JSON hỏng; thiếu access token; timeout; tái dùng token đã được request khác refresh.
- Refresh unit test gọi authenticator với response 401 giả và transport refresh giả. Đây không phải test HTTP Server sống hoặc end-to-end Android–backend.
- Các test Push/hash/reset/Outbox giai đoạn 1 tiếp tục thuộc lượt unit test đầy đủ; không sửa credential TV4.

## 10. Các trường hợp kiểm thử Server thật/integration local

**Chưa có PASS integration local hoặc Server thật.** Không gọi endpoint deploy với credential người dùng.

Test backend mới dùng Flask test_client + PostgreSQL test thật khi TEST_DATABASE_URL được cung cấp: bootstrap Super Admin test → Push payload dạng Android → login và `/me` đúng role → đổi password qua Push → password cũ 401/mới 200 → Pull không chứa password/reset_token. Redis rate limiting được mock trong fixture, không mock kết quả xác thực/database. Payload hash được tạo theo định dạng Android, không phải export từ thiết bị Android.

Fixture chỉ chấp nhận database có tên chứa `test`, tạo ID/email giả ngẫu nhiên và cleanup đúng các hàng test tạo; không chạy migration/drop/reset database.

Đã thử chạy pytest cho `test_tv5_server_login.py`, `test_checkin_sync_hash.py`, `test_password_reset_flow.py`: **exit 1, 3 collection errors**, do Windows Application Control chặn SQLAlchemy `_util_cy` DLL. Đây là lỗi môi trường trước lúc test chạy, không phải assertion FAIL của production. Syntax file test mới đã kiểm tra bằng compile: PASS, không đồng nghĩa pytest PASS.

Python ban đầu thiếu pytest/Flask/SQLAlchemy. Đã tạo môi trường riêng dưới app/build; executable virtualenv bị Windows Application Control chặn. Dùng interpreter Python 3.12 có sẵn và dependency riêng dưới `app/build/tv5-backend-deps` chạy được pytest nhưng vẫn gặp chặn DLL như trên. Không thay đổi chính sách Windows hoặc dependency production để né lỗi.

## 11. Phần chưa kiểm thử được

- Docker CLI không kết nối được docker_engine; chưa có daemon hoạt động trong lần kiểm tra. Không khởi tạo hoặc reset database dịch vụ.
- ADB không liệt kê thiết bị/emulator. Chưa chạy APK trên hai máy thực.
- Backend tests chưa qua bước collection, nên không kết luận compatibility hash/route integration bằng Python runtime dù đã đối chiếu source. Chưa chạy migration/schema trên test PostgreSQL.
- Chưa kiểm chứng timeout/refresh với API deploy, TLS, khóa tài khoản trên Server hoặc thu hồi JWT sau đổi mật khẩu.
- Không có bảo đảm mọi log trong toàn bộ sync đều sạch credential; test log ở đây giới hạn đường login lỗi đã nêu.

## 12. Hướng dẫn kiểm thử A → Server → B

1. Dùng Server test được xác nhận, PostgreSQL test đã migrate/seed đúng hướng dẫn backend; không dùng dữ liệu cá nhân. Ghi nhận build/URL test và giữ credential trong môi trường test, không dán vào log/báo cáo.
2. Máy A đăng nhập Super Admin, tạo tài khoản ADMIN giả. Xác nhận password local là hash bằng kiểm tra verify, Outbox ghi INSERT, Push được ACK và không có reset_token/plaintext trong payload sync. Không xuất hash/token ra log.
3. Máy B dùng cài đặt test sạch hoặc cache cùng account đã xác định; bật Server Mode, nhập email/mật khẩu tài khoản vừa Push. Xác nhận login + `/me` thành công, đúng role, vào Main, quyền quản lý Admin bị từ chối với ADMIN; cache hash verify được và không tạo Outbox.
4. Lặp lại với tài khoản SUPER_ADMIN test; xác nhận quyền tương ứng và không có nâng quyền từ input/local fallback.
5. Thử sai mật khẩu/email lạ và ngắt mạng; xác nhận không tạo phiên, không đổi cache/token cũ hoặc xóa dữ liệu. Kiểm `/me` thất bại bằng test proxy chỉ trong môi trường test.
6. Trên A đổi password và Push đến khi Server ACK. Trên B login mới: password cũ bị từ chối, password mới thành công; không yêu cầu Pull admin.password.
7. Dùng token test hết hạn để xác nhận refresh/retry hữu hạn; refresh bị từ chối không cho vào Main. Kiểm Logcat không chứa password/hash/token.
8. B có dữ liệu account khác/không rõ scope hoặc admin đang chờ Push: login phải bị chặn và dữ liệu giữ nguyên. Cần TV1/TV6 cung cấp quy trình đổi phạm vi không mất dữ liệu; không dùng xóa cache để vượt kiểm tra.
9. Sau khi môi trường cho phép, chạy pytest backend liên quan với TEST_DATABASE_URL test riêng; lưu số PASS/FAIL/SKIP và bằng chứng Server thật tách khỏi mock. Các bước này hiện là hướng dẫn, chưa phải kết quả PASS.

## 13. Rủi ro và điều kiện bàn giao

- Token vẫn lưu trong SharedPreferences MODE_PRIVATE, chưa mã hóa ở tầng ứng dụng. Không tự thay đổi cơ chế lưu/backup/revoke trong TV5.
- SQLite cache và SharedPreferences không chung transaction. Nếu prefs commit thất bại, không tạo phiên mới; cache tài khoản đã xác thực có thể đã cập nhật. Thử rollback prefs không bảo đảm phục hồi bền vững khi thiết bị lỗi I/O. Chưa kiểm thử crash/power-loss giữa hai kho lưu.
- Check sync đang chạy là guard hiện có, không phải khóa chung với worker; tranh chấp khởi động worker ngay sau guard chưa được chứng minh loại bỏ hoàn toàn.
- **Ngoài login vẫn còn logic TV1/TV6**: `SyncWorkScheduler.applyScopeSignature` có thể gọi clearServerCache khi scope Server thay đổi và không còn pending/failed (`SyncWorkScheduler.java:89–95`). Không sửa phần này. Việc login giữ dữ liệu không chứng minh toàn bộ đồng bộ sẽ không xóa cache; cần phối hợp trước bàn giao end-to-end có thay đổi scope.
- Việc chặn đổi account/legacy scope là lựa chọn bảo toàn dữ liệu đã được người dùng chốt; có thể làm một số cài đặt cũ chưa login được cho tới khi có quy trình chuyển scope an toàn.
- Không thêm revoke khi đổi/reset password; khả năng token cũ còn hợp lệ phụ thuộc contract hiện hành.
- **Chưa đủ điều kiện bàn giao end-to-end vô điều kiện** khi backend integration/Server thật chưa chạy và rủi ro scope worker chưa được TV1/TV6 xử lý. Kết quả Android/mock cuối sẽ được ghi riêng ở mục 7–8; không đánh đồng với PASS Server thật.
