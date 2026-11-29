# MOD4 — Chuẩn hóa họ tên sinh viên

Ngày kiểm chứng: 2026-11-15 (Asia/Saigon).

## 1. Kết quả bàn giao

- Đã sửa source cho thêm/sửa thủ công, dialog quản lý, CSV và biên lưu repository.
- **Focused tests: PASS — 31 tests, 0 failed/errors, 0 skipped.**
- **Toàn bộ unit/Robolectric suite: PASS — 196 tests, 0 failed/errors, 0 skipped.**
- **assembleDebug, assembleDebugAndroidTest, lintDebug và git diff --check: PASS.** Lint: **0 errors, 629 warnings**.
- **Instrumentation: NOT RUN/BLOCKED.** ADB liệt kê `emulator-5554` là `device`, nhưng probe shell không trả lời trong 10 giây; cài app bằng `adb install -r` không hoàn tất trong 45 giây. Không có kết quả device test hoặc manual QA PASS.
- Nhánh `main`, HEAD `c47ae563175aea4eea5c6cb721206ce33c74004d`. Working tree đầu việc đã có các thay đổi MOD4 chưa commit từ bước trước; đã giữ các thay đổi đó, không reset/checkout/clean/commit/push.

## 2. Root cause và khảo sát đường đi dữ liệu

Trước sửa, hai form chỉ gọi `trim()` đối với tên. `StudentFormValidation` và `StudentValidation` chỉ kiểm tra tên trống sau trim, nên tên chỉ gồm `,;` vẫn hợp lệ. Repository chưa chuẩn hóa `input.fullName` trước insert/update.

Parser hiện tại **đã hỗ trợ quoted comma và escaped quote** bằng state machine; không có lỗi cần sửa bằng cách split hoặc thay toàn bộ dòng CSV. Thiếu bước chuẩn hóa riêng giá trị `full_name` sau khi tách cột. Vì vậy tên chứa comma/semicolon vẫn được lưu nguyên, dù cột CSV đã được xác định đúng.

Đã đối chiếu:

- AddStudentActivity thêm/sửa → FaceRepository.saveStudentWithPassword → StudentRepository.saveWithPassword/saveInternal → Room StudentDao.
- StudentManagementActivity dialog → insertStudent/updateStudent → saveStudentMetadata → FaceRepository → cùng repository.
- ImportCsvActivity và importFromCsv của StudentManagementActivity → StudentCsvParser → StudentImport.save → FaceRepository → cùng repository.
- StudentEntity chỉ khai báo dữ liệu/schema và constructor; không có normalization. Sync/restore cập nhật dữ liệu theo cơ chế riêng; không mở rộng normalization sang các đường đó.
- Hai entry points import sinh viên cùng dùng parser nói trên. Import admin/teacher và dữ liệu không phải sinh viên không thuộc thay đổi này.

### Luồng thủ công trước/sau

Trước: đọc tên rồi trim → validation → tạo entity → lưu tên còn dấu phân cách.

Sau: validation dùng tên đã chuẩn hóa → báo lỗi/focus nếu kết quả rỗng → cập nhật ô tên khi form hợp lệ → caller đọc tên **sau validation** → tạo entity → repository chuẩn hóa/validate lại → transaction insert/update. Việc lấy tên sau validation tránh sử dụng biến đã chụp trước khi ô tên được cập nhật.

Validation thất bại không bắt đầu worker lưu, commit ảnh hoặc ghi DB/enrollment; dialog không tự đóng.

### Luồng CSV trước/sau

Trước: đọc dòng → state machine tách fields → kiểm tra số cột → header mapping → validation → partial import → lưu nguyên tên có dấu phân cách.

Sau: giữ nguyên các bước cấu trúc CSV → lấy đúng field `full_name` → chuẩn hóa field đó → validation → partial import → repository chuẩn hóa idempotent và lưu. Không thay dấu trên toàn dòng, không gộp dòng sai, không sửa cấu trúc để đoán dữ liệu.

`student_id`, phone, email, password và các field khác tiếp tục dùng mapping/validation hiện có. Hai giao diện tiếp tục dùng báo cáo thêm mới/đã tồn tại/lỗi và số dòng vật lý từ pipeline MOD4 trước.

## 3. Quy tắc và file/hàm thay đổi

### API dùng chung

`StudentNameNormalizer.normalize(String fullName)` là hàm Java thuần, một lượt theo Unicode code point:

1. Null → chuỗi rỗng.
2. Dấu ASCII `,`, `;`, ký tự thỏa `Character.isWhitespace()` hoặc `Character.isSpaceChar()` → dấu phân cách khoảng trắng.
3. Gộp các dấu phân cách liên tiếp thành một space ASCII, không có space đầu/cuối.
4. Giữ nguyên dấu tiếng Việt, dạng Unicode tổ hợp, hoa/thường, dấu ngoặc kép và mọi ký tự khác. Không chuyển NFC/NFD, không bỏ dấu hoặc đổi case.
5. Chuẩn hóa nhiều lần cho cùng một kết quả. Tên rỗng sau chuẩn hóa bị từ chối khi validate/save.

| File dưới `app/src/main/java/com/iritech/irissample/` | Hàm / thay đổi |
| --- | --- |
| `StudentNameNormalizer.java` | Thêm API `normalize` dùng chung. |
| `StudentValidation.java` | `requireValid` kiểm tra tên rỗng sau normalize. |
| `StudentFormValidation.java` | `check` kiểm tra tên chuẩn hóa; cập nhật ô tên khi form hợp lệ. |
| `AddStudentActivity.java` | `saveStudent` lấy tên sau `check`, trước worker và tạo entity. |
| `StudentManagementActivity.java` | Callback `showAddEditDialog` lấy tên sau `check` cho cả thêm/sửa. |
| `StudentCsvParser.java` | `parse` normalize duy nhất field tên sau `fields` và kiểm tra số cột. |
| `database/StudentRepository.java` | `saveInternal` normalize `input.fullName` trước validation/KDF/transaction cho cả hai API lưu. |

Không cần sửa source `StudentImport`, `ImportCsvActivity` hoặc `StudentEntity`: các đường lưu hiện có đã hội tụ qua parser/repository được sửa. Không thêm schema field, không đổi version v24 hoặc Room identity, không có migration hoặc destructive migration.

### Tests mới/cập nhật

- Mới: `StudentNameNormalizerTest`, `StudentNamePersistenceRobolectricTest`, `StudentNameFormRobolectricTest`.
- Cập nhật: `StudentCsvParserTest`, `ImportCsvActivityRobolectricTest`, `StudentFormValidationRobolectricTest`.
- Mới trong androidTest: `StudentNameNormalizationDeviceTest` gồm 2 cases, dùng `Cv1TestContext` và DB QA riêng; đã compile nhưng chưa thực thi trên thiết bị.
- Để build test APK, bỏ đúng UTF-8 BOM có sẵn ở `DatabaseV21SyncTest.java` và `ServerConnectionTest.java`; sửa `ServerConnectionTest.scopedStorageBackupRestoresAnIsolatedDatabaseWithoutStoragePermission` không dùng try-with-resources cho `BackupRestoreHelper` vì helper không triển khai AutoCloseable. Không thay assertions hoặc build/dependency configuration.

## 4. Regression tests thực chạy

Các kết quả dưới đây là automated JVM/Robolectric, không phải manual/device QA.

| TC | Kiểm chứng | Kết quả |
| --- | --- | --- |
| TC01 | `Nguyễn, Văn An` → `Nguyễn Văn An`; callback thật `AddStudentActivity.saveStudent` cập nhật input và persist đúng tên/contact, password vẫn xác thực được. | PASS |
| TC02 | `Trần; Thị Bình` → `Trần Thị Bình`; parser và persistence kiểm tra cùng kết quả. | PASS |
| TC03 | `Lê,; Văn,, Minh` và nhiều space → `Lê Văn Minh`. | PASS |
| TC04 | Quoted comma sau parse giữ đúng ID/phone/email/password; full_name thành `Nguyễn Văn An`; kiểm tra cả hai entry points import. | PASS |
| TC05 | Quoted semicolon sau parse thành `Trần Thị Bình`, cột còn lại đúng. | PASS |
| TC06 | Escaped quote `Lê "Minh", Khoa` → `Lê "Minh" Khoa`; giữ quote literal và mapping cột/header reorder/BOM/CRLF. | PASS |
| TC07 | Email/phone sai vẫn bị từ chối; dòng sai số cột, unquoted comma, malformed quote không được tự sửa/gộp; valid rows phía sau vẫn được import. | PASS |
| TC08 | Edit `Phạm, Văn; Nam` → `Phạm Văn Nam`; giữ ID/contact/hash/UUID/photo/vector và enrollment/status; resave không rehash. | PASS |
| TC09 | Giữ tiếng Việt, hoa/thường, dạng Unicode tổ hợp và supplementary code point; gộp tab/newline/NBSP/em space/narrow NBSP/ideographic space. | PASS |
| TC10 | Hai ID khác nhau cùng tên chuẩn hóa vẫn tạo hai rows/UUID khác nhau; import lại cùng ID không ghi đè. | PASS |
| Bổ sung | Null/space/dấu phân cách-only thành tên rỗng, validate/insert/edit bị chặn; dialog thật vẫn mở, error/focus ở tên và DB không có row mới. | PASS |
| Bổ sung | Đọc/import duplicate ID cũ không chuẩn hóa dữ liệu legacy; thêm sinh viên mới không rewrite row cũ. | PASS |

Focused run có 31 tests trong 8 suites; toàn bộ suite cuối có 196 tests, 0 failed/errors, 0 skipped. Các regression credential, backup/restore, auth/role, sync/outbox, face reference/embedding và attendance hiện có cũng nằm trong full suite.

Lần chạy focused đầu có lỗi mô phỏng click trước khi dialog nhận `OnShow`. Test đã được sửa để drain main looper trước click, sau đó focused/full suites PASS; không sửa production dialog nhằm né lỗi test.

### Lệnh và artifacts

JDK dùng thực tế: `C:\Users\USER\.jdks\jbr-17.0.14`. Không sửa Gradle/build config để làm xanh kiểm chứng.

| Lệnh / bước | Kết quả cuối |
| --- | --- |
| `:app:testDebugUnitTest` với filters StudentName/StudentCsvParser/StudentFormValidation/StudentValidation/ImportCsvActivity/StudentImportRepository | PASS — 31 tests |
| `:app:testDebugUnitTest` không filter | PASS — 196 tests |
| `:app:assembleDebug` | PASS |
| `:app:lintDebug` (chạy lại sau sửa nguồn androidTest) | PASS — 0 errors, 629 warnings |
| `:app:assembleDebugAndroidTest` | PASS sau sửa lỗi compilation của test có sẵn |
| `git diff --check` | PASS, exit 0; có thông báo Git LF/CRLF, không có whitespace error |
| Device readiness shell | TIMEOUT — 10 giây |
| `adb -s emulator-5554 install -r ...app-debug.apk` | TIMEOUT — 45 giây |
| Instrumentation và manual Android QA | NOT RUN — không cài được build mới vào emulator không phản hồi |

APK ứng dụng: `app/build/outputs/apk/debug/app-debug.apk` (71.763.844 bytes).

APK test: `app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk` (903.180 bytes).

Logs tại workspace: `mod4-name-targeted-tests.log`, `mod4-name-unit-tests.log`, `mod4-name-assemble.log`, `mod4-name-lint.log`, `mod4-name-android-test-build.log`, `mod4-name-device-tests.log`, `mod4-name-device-probe.log`, `mod4-name-diff-check.log` (build/log artifacts).

JUnit report: `app/build/reports/tests/testDebugUnitTest/index.html`; XML tại `app/build/test-results/testDebugUnitTest/`. Lint report: `app/build/reports/lint-results-debug.html` và `.txt`/`.xml`.

629 lint warnings bằng tổng số lần kiểm chứng MOD4 trước; không suppress warnings. Compiler vẫn có deprecated API notes. Không kết luận toàn bộ warnings đã được xử lý.

## 5. Bảo toàn dữ liệu và giới hạn

- Không bulk-normalize DB cũ, không thay constructor/DAO đọc dữ liệu, sync/restore hoặc đường cập nhật embedding. Row cũ chỉ đổi tên khi người dùng thực hiện thao tác sửa metadata tương ứng.
- Chính sách duplicate dựa student ID và duplicate face hiện có không đổi; không gộp/xóa theo họ tên.
- Không thay thuật toán/hash format, xác thực password, role, attendance, ảnh/vector, enrollment hoặc transaction/lock hiện có. Timestamps vẫn do cơ chế hiện tại quản lý khi update.
- Quoted newline CSV vẫn không hỗ trợ như trước; lỗi theo từng dòng vật lý, không tự gộp thành một sinh viên.
- Các form callback tests chạy trên Activity attach với dependencies của test, không khởi động native face initialization. Management import/dialog tests không inflate toàn bộ màn quản lý do vấn đề Material 1.0.0/AppCompat 1.7.1 đã ghi trong báo cáo MOD4 trước. Không coi đây là full-screen/device/face-camera QA PASS.
- Emulator có transport nhưng không phản hồi shell/cài APK. Chỉ dừng các ADB client thử nghiệm bị timeout; không kill emulator/server, uninstall, clear data hay reset DB. Test APK chưa được cài và instrumentation chưa chạy.

## 6. Retest trong Android Studio

1. Dùng emulator/device QA đang phản hồi bình thường. Kiểm tra `adb -s emulator-5554 shell getprop sys.boot_completed` trả `1`; nếu thiết bị hiện tại tiếp tục treo, chọn emulator QA khác hoặc xử lý trạng thái emulator trong Device Manager. Không Wipe Data/uninstall ứng dụng có dữ liệu cần giữ.
2. Build/Run app hiện tại; hoặc cài APK bằng `adb install -r` để giữ dữ liệu. Tạo sinh viên mới với `Nguyễn, Văn An`, `Trần; Thị Bình`, `Lê,; Văn,, Minh`; kiểm tra ô nhập và Database Inspector lưu tên đã chuẩn hóa, đúng ID/contact.
3. Thử tên `,; ;` hoặc chỉ Unicode spaces: phải error/focus ở tên và không tạo row/commit ảnh/enrollment. Kiểm tra cả form đầy đủ và dialog quản lý.
4. Sửa sinh viên có sẵn thành `Phạm, Văn; Nam`, password để trống. Kiểm tra hash/ảnh/vector/enrollment còn nguyên; password cũ vẫn xác thực đúng và password sai bị chặn.
5. Import qua cả hai giao diện với fixture sau; kiểm tra SV300/SV301/SV302 đúng ID/phone/email và tên chuẩn hóa. BAD1/BAD2/BAD3 phải báo lỗi theo dòng; dòng valid cuối vẫn được lưu. Hai mã SV300/SV303 được giữ riêng dù cùng tên.

```csv
student_id,full_name,phone,email
SV300,"Nguyễn, Văn An",0912345678,an@gmail.com
SV301,"Trần; Thị Bình",0912345679,binh@gmail.com
SV302,Lê Văn Minh,0912345680,minh@gmail.com
BAD1,Nguyễn, Văn An,0912345678,an@gmail.com
BAD2,"Trần; Thị Bình",abc123xyz,test@
BAD3,",; ;",0912345678,an@gmail.com
SV303,Nguyễn; Văn An,0912345681,other@gmail.com
SV304,"Lê ""Minh"", Khoa",0912345682,khoa@gmail.com
```

6. Import lại fixture: ID cũ không bị ghi đè, không gộp/xóa theo tên. Kiểm tra trước/sau một row legacy có dấu phân cách nhưng không được sửa vẫn nguyên tên.
7. Kiểm tra các màn danh sách/điểm danh/face reference/enrollment/role với dữ liệu QA; không coi unit tests là thay thế camera/device QA.

Để chạy hai instrumentation tests mới mà không dùng luồng tự uninstall, sau khi emulator đã sẵn sàng:

```powershell
$env:JAVA_HOME = 'C:\Users\USER\.jdks\jbr-17.0.14'
$nameTestAdb = 'C:\Users\USER\AppData\Local\Android\Sdk\platform-tools\adb.exe'
.\gradlew.bat :app:assembleDebug :app:assembleDebugAndroidTest
& $nameTestAdb -s emulator-5554 install -r .\app\build\outputs\apk\debug\app-debug.apk
& $nameTestAdb -s emulator-5554 install -r -t .\app\build\outputs\apk\androidTest\debug\app-debug-androidTest.apk
& $nameTestAdb -s emulator-5554 shell am instrument -w -r -e timeout_msec 60000 -e class com.iritech.irissample.StudentNameNormalizationDeviceTest com.iritech.android.irissample.test/androidx.test.runner.AndroidJUnitRunner
```

Tests dùng `Cv1TestContext` trong private QA cache, không reset `attendance.db` của app. Chỉ ghi QA/device PASS sau khi chạy và đọc kết quả thực tế.
