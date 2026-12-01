# MOD4 bugfix report

Ngày kiểm chứng: 2026-11-15 (Asia/Saigon).

## Trạng thái và điểm xuất phát

- Nhánh `main`, HEAD ban đầu `c47ae563175aea4eea5c6cb721206ce33c74004d`; working tree ban đầu sạch.
- Đã sửa source và bổ sung tests. Không commit/push/reset/clean/checkout; không xóa DB hoặc dữ liệu người dùng.
- Cả 5 bug: **code-fixed / automated-tests-pass trong phạm vi mô tả bên dưới**. **QA trên emulator/device: NOT RUN**, chưa được đánh dấu QA PASS.

## Mapping bug → nguyên nhân → sửa → kiểm chứng

| Bug | Root cause trên nhánh này | File/hàm và thay đổi chính | Test tái hiện / xác nhận |
| --- | --- | --- | --- |
| MOD04-FUNCT-020 | AddStudentActivity.saveStudent và dialog quản lý không kiểm tra email; repository lưu trực tiếp. Parser có regex riêng. | StudentValidation dùng chung cho form, dialog, parser, StudentRepository; optional, trim ngoài, setError/focus trước commit ảnh/DB/enrollment. | StudentValidationTest, StudentFormValidationRobolectricTest, CheckinPersistenceRobolectricTest: email sai bị từ chối, không insert. |
| MOD04-FUNCT-021 | Regex phone chỉ có ở CSV, các đường nhập khác không áp dụng. | Giữ chính sách optional và `^0[0-9]{9}$`, nhận 0912345678; áp dụng cùng validator ở persistence. | Validation/form/persistence tests; sửa fixture phone 123/456 của test duplicate cũ thành số hợp lệ, thêm test riêng reject số ngắn/chữ/ký tự sai. |
| MOD04-FUNCT-057 | Parser ĐÃ hỗ trợ quoted comma/escaped quote/BOM/header reorder; nhưng bỏ lý do lỗi, chưa chấp nhận whitespace trước opening quote; hai import chỉ báo số lượng khác nhau. | StudentCsvParser giữ state machine, thêm physical lineNumbers/errors; StudentImport dùng chung partial import, tách added/existing/failed, báo dòng và lý do an toàn qua dialog. | StudentCsvParserTest kiểm tra chính xác SV300/SV301, escaped quote, whitespace, BOM, CRLF, malformed quote, sai số cột, duplicate và valid xen kẽ. ImportCsvActivityRobolectricTest kiểm tra cả hai entry points. |
| MOD04-FUNCT-064 | StudentRepository.save lưu plaintext; verifyCheckinPassword SQL equality; hai form nạp credential cũ lên input; check-in xác thực trên UI thread. | CheckinCredential PBKDF2; explicit saveWithPassword/saveStudentWithPassword cho input mới; blank edit giữ cũ; legacy compare-and-set; async worker có lifecycle/permission checks; list chỉ giữ boolean hasPassword. | CheckinCredentialTest, CheckinPersistenceRobolectricTest, CheckinAuthenticationRobolectricTest, CheckinBackupRestoreRobolectricTest. |
| MOD04-FUNCT-065 | Label trong activity_add_student.xml chưa có sao theo chế độ tạo/sửa. | Label resources + red ForegroundColorSpan, labelFor, màu light/night; password chỉ required lúc tạo. Dialog quản lý có hint đánh dấu tương ứng. | StudentFormValidationRobolectricTest kiểm tra span màu và chế độ required; form validator kiểm tra password optional khi edit. Visual QA chưa chạy. |

## Credential, DB, backup và sync

- Không đổi schema: vẫn v24, cột `students.checkin_password` TEXT, Room identity và migration hiện có giữ nguyên. Không thêm destructive migration.
- Format mới: `$checkin$1$600000$<salt hex>$<hash hex>`; salt ngẫu nhiên 16 byte, PBKDF2-HMAC-SHA256 600.000 iterations, output 32 byte. Không dùng SHA-256 đơn hoặc reversible encryption để lưu credential mới.
- Dùng HmacSHA256 với PBKDF2 một block theo RFC 8018 để tương thích minSdk 23; không phụ thuộc provider PBKDF2WithHmacSHA256 chỉ có ở API mới. Vector chuẩn và đối chiếu JDK provider đã PASS. Cần đo latency trên thiết bị API 23–25 thực tế; chưa có dữ liệu benchmark device.
- Parser hash yêu cầu version/format/kích thước hợp lệ, iterations trong 600.000–1.200.000; malformed/unsupported fail closed. Namespace bắt đầu `$` được dành cho encoded credential, không fallback plaintext. Dữ liệu legacy theo UI mật khẩu số cũ (ví dụ 123456) vẫn được hỗ trợ; legacy đặc biệt bắt đầu `$` sẽ fail closed và cần đặt lại qua form.
- Xác thực truy vấn theo student ID, so sánh trong Java, không SQL equality để xác thực. Plaintext legacy chỉ nâng cấp sau password đúng bằng UPDATE compare-and-set. Nếu reset chen ngang, đọc và xác thực lại; test trigger interleaving xác nhận reset không bị ghi đè và password cũ không được chấp nhận.
- Các API input mới luôn hash cả chuỗi trông như hash. API resave entity giữ credential khi không đổi; entity encoded cũ sau reset bị từ chối thay vì double-hash. Edit để trống giữ credential hiện hành trong transaction.
- KDF của save chạy trên worker của các caller, trước write transaction. Hai check-in dùng worker ứng dụng, chặn submit lặp, callback chỉ vào Activity còn hoạt động và kiểm tra lại quyền trước tiếp tục; StudentList còn kiểm tra selection/subject ban đầu.
- Giữ registration lock, Room transaction, UUID, timestamps/triggers hiện có, photo/embedding và enrollment. Không thay đổi nhận diện mặt hoặc chính sách giờ điểm danh.
- Edit không nạp password/hash; input không lưu state và tắt autofill. Model danh sách quản lý chỉ giữ `hasPassword`, không giữ credential string.
- Sync đã loại `checkin_password` khỏi payload đi/đến trên nhánh này; giữ nguyên contract đó. Các regression sync/outbox tests nằm trong suite PASS. Không thêm đồng bộ password.
- Backup ứng dụng vẫn mã hóa AES-GCM `.enc`, hỗ trợ ZIP và raw DB cũ. Tests mã hóa payload rồi restore raw legacy/ZIP hash, xác nhận credential giữ nguyên qua restore và legacy được nâng cấp lúc đăng nhập; sai password restore bị từ chối. Đây không phải test end-to-end nút Backup và xử lý ảnh/face model.
- Dọn ZIP/DB giải mã tạm trong private cache bằng finally. Android Auto Backup/cloud/device transfer loại domain database để DB legacy chứa plaintext không đi vào backup hệ thống; backup `.enc` chủ động vẫn hoạt động theo flow hiện có.

## Kết quả thực chạy

JDK dùng cho lệnh: `C:\Users\USER\.jdks\jbr-17.0.14`. Không sửa cấu hình build/dependency để làm xanh tests.

| Kiểm chứng | Kết quả cuối |
| --- | --- |
| `:app:testDebugUnitTest` | **PASS — 181 tests, 0 failed/errors, 0 skipped** |
| `:app:assembleDebug` | **PASS** |
| `:app:lintDebug` | **PASS — 0 errors, 629 warnings** |
| `git diff --check` | **PASS**, exit 0; Git có thông báo LF sẽ chuyển CRLF, không có whitespace error |
| `adb devices` | Không có device/emulator kết nối |
| `emulator -list-avds` | Không có AVD được cấu hình |
| `:app:connectedDebugAndroidTest` | **NOT RUN**, không có emulator/device |
| Manual Android QA | **NOT RUN** |

- APK thực tế: `app/build/outputs/apk/debug/app-debug.apk`, 71.537.078 bytes.
- Logs cuối: `mod4-unit-test.log`, `mod4-assemble.log`, `mod4-lint.log`, `mod4-diff-check.log` tại workspace (build/log artifacts, không cần commit).
- Unit report: `app/build/reports/tests/testDebugUnitTest/index.html`; XML `app/build/test-results/testDebugUnitTest/`.
- Lint: `app/build/reports/lint-results-debug.html`, `.xml`, `.txt`. Warnings gồm HardcodedText 276, SetTextI18n 127, UnusedResources 58, Autofill 30, ContentDescription 25, ButtonStyle 25, DefaultLocale 24, Overdraw 19 và các loại khác. Chưa chạy baseline cùng HEAD gốc nên không khẳng định tất cả warnings đã có trước. Không suppress warnings hoặc đổi lint policy.
- Compiler có cảnh báo deprecated API; build vẫn thành công. Không có lỗi môi trường còn chặn build. Lần đầu sandbox chặn download Gradle (`SocketException: Permission denied`); đã chạy lại với quyền truy cập cần thiết và sử dụng distribution 9.1.0 cấu hình sẵn. Lỗi BOM của các file Java mới và test cần drain main-looper sau click dialog đã được sửa trước kết quả cuối.

### Phạm vi regression và giới hạn quan trọng

- Suite PASS bao gồm role/admin auth, import permissions, navigation, sync/API/outbox, face reference/embedding/similarity, attendance time và persistence. Test mới xác nhận metadata edit không mất photo/embedding/UUID, async callback không chạy khi Activity destroyed, và stale credential không ghi đè password mới.
- Instrumented migration/enrollment/face-device tests hiện có chưa chạy; không coi unit suite là bằng chứng PASS cho toàn bộ migration hoặc native face pipeline.
- Khi thử inflate toàn bộ StudentManagementActivity bằng Robolectric, Material 1.0.0 tham chiếu `androidx.appcompat.graphics.drawable.DrawableWrapper`, nhưng lớp này không có trong AppCompat 1.7.1 đang cấu hình. Đây là dependency hiện hữu, chưa sửa trong MOD4 và chưa xác minh trên device. Test management import vì vậy gọi **entry point thật `importFromCsv` trên Activity đã attach nhưng không inflate layout**, inject DB/identity; vẫn parse/persist/report thật. Không coi test này là full-screen UI PASS. Cần retest riêng khả năng mở màn hình quản lý và xử lý dependency compatibility nếu tái hiện trên device.
- UI tests mới kiểm tra validator/error và span nhãn, không thay thế retest trực quan add/edit, dark mode, TalkBack hoặc back/rotation khi đang xác thực.
- Quoted newline không hỗ trợ; mỗi dòng vật lý sai có lỗi riêng, không ghép nhiều dòng và không nuốt dòng hợp lệ sau đó.
- Mật khẩu legacy chưa đăng nhập vẫn ở plaintext trong DB riêng ứng dụng cho tới lần xác thực đúng; backup chủ động được mã hóa và DB bị loại khỏi backup hệ thống. Không chủ động rewrite hàng loạt DB/backup cũ.

## Retest Android Emulator/device

Không uninstall/clear data/reset DB của người dùng. Dùng emulator/DB QA riêng; cài APK với `-r` để giữ dữ liệu.

```powershell
$env:JAVA_HOME = 'C:\Users\USER\.jdks\jbr-17.0.14'
$mod4Sdk = 'C:\Users\USER\AppData\Local\Android\Sdk'
# Nếu chưa có AVD, cài image bằng SDK Manager hoặc command-line tools hiện có:
& "$mod4Sdk\cmdline-tools\latest\bin\sdkmanager.bat" 'system-images;android-34;google_apis;x86_64'
& "$mod4Sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd -n MOD4_API34 -k 'system-images;android-34;google_apis;x86_64'
& "$mod4Sdk\emulator\emulator.exe" -avd MOD4_API34
# Sau khi emulator boot, chạy ở terminal khác:
& "$mod4Sdk\platform-tools\adb.exe" devices
& "$mod4Sdk\platform-tools\adb.exe" install -r .\app\build\outputs\apk\debug\app-debug.apk
.\gradlew.bat :app:connectedDebugAndroidTest
```

1. Super Admin mở add/edit qua hai giao diện: emailkhonghople, test@, a@b, email có space giữa và phone abc123xyz/số ngắn phải setError/focus, không tạo DB row/ảnh commit/enrollment. Contact trống được chấp nhận; email trim ngoài và 0912345678 lưu đúng.
2. Xác nhận sao đỏ ở ID/tên/password khi tạo; khi sửa password không sao, ô trống, hint giữ password cũ. Kiểm tra light/dark và TalkBack; email/phone không sao.
3. CSV qua cả hai đường: hai mẫu SV300/SV301 của yêu cầu, BOM/reorder/CRLF/whitespace, lỗi xen kẽ và duplicate; số thêm/đã tồn tại/lỗi và dòng lỗi phải khớp, tên giữ đúng comma/quote, không ghi đè ID cũ.
4. Tạo password mới, kiểm tra DB Inspector có hash; cùng password hai sinh viên phải salt khác. Edit blank giữ hash; change password khiến password cũ sai/password mới đúng; kiểm tra cả hai đường check-in và điều kiện face/enrollment/role hiện có.
5. Trên bản sao DB QA có credential legacy 123456: sai password không đổi row; đúng password nâng cấp một lần, không mất ảnh/embedding/UUID/enrollment/lịch sử. Credential format hỏng phải bị từ chối.
6. Trong lúc KDF chạy: Back/rotate/sign-out/đổi selection hoặc đổi quyền; không mở face capture bằng callback cũ hoặc ghi attendance trái quyền. Đo độ trễ trên API 23–25 và API 34+.
7. Backup/restore `.enc` mới và backup raw/ZIP cũ; sai password/corrupt backup không làm mất DB hiện hành; ảnh/embedding/enrollment/quyền còn nguyên. Kiểm tra cache không giữ payload giải mã và sync không mang credential.
8. Ghi riêng từng mục QA PASS/FAIL sau thực thi; hiện toàn bộ danh sách này vẫn **NOT RUN**.
