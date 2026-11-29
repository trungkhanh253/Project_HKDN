# Phase 0 — Iris, điểm danh và kiểm thử

Ngày audit: 27/11/2026. Phương pháp: chỉ đọc source, cấu hình, inventory và báo cáo có sẵn; không chạy build/test, không mở camera, không gọi API, không sửa DB. Không xem/in dữ liệu ảnh, template hay vector sinh trắc học. Các số dòng là snapshot workspace hiện tại; thay đổi chưa commit của người dùng được giữ nguyên.

Mức độ: HIGH = ảnh hưởng nghiệp vụ chính/toàn vẹn báo cáo; MEDIUM = thiếu kiểm soát hoặc bằng chứng; LOW = cải thiện vận hành. `BLOCKED` mô tả việc chưa thể xác minh thực nghiệm, không có nghĩa mã đã hỏng.

## 1. Iris SDK và pipeline face

| ID | Trạng thái / mức độ | Bằng chứng file:dòng | Kết luận |
|---|---|---|---|
| IR-01 | EXISTING / thông tin | `settings.gradle:1`, `app/build.gradle:105`, `app/build.gradle:114`, `app/build.gradle:70` | Dấu vết Iris legacy còn trong settings, dependency local fileTree và cấu hình tên thư viện native; module `:iris`/`:iricapture+` bị comment. Cấu hình tên `.so` không chứng minh SDK được đóng gói hoặc chạy. Không tìm thấy `.aar`/`.jar` SDK trong inventory workspace đã đọc. |
| IR-02 | MISSING / HIGH | `app/src/main/java/com/iritech/irissample/MainActivity.java:29`, `MainActivity.java:149`, `MainActivity.java:404`, `MainActivity.java:418`, `MainActivity.java:459`, `MainActivity.java:470`, `MainActivity.java:640`; cùng thư mục | Import SDK, setup USB, start capture, xử lý enroll/verify/identify và callback kết quả đang bị comment. Đây là scaffolding, chưa là tích hợp Iris hoạt động. `LicenseCheckHelper.java:1`, `:23`, `:35` cũng cho thấy phần thực thi helper bị comment. |
| IR-03 | MISSING / HIGH | `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:171`, `:189`; `app/src/main/java/com/iritech/irissample/database/StudentSchema.java:8`, `:12`; `backend/server/app/models.py:201` | Chưa thấy model template Iris riêng gắn sinh viên/mắt trái/phải, version SDK/algorithm, quality, enrollment state hay nguồn chứng thực Iris trong schema hiện hành đã đọc. Không được dùng vector face 192 chiều làm template Iris. |
| IR-04 | BLOCKED / HIGH | `MainActivity.java:404`; `app/src/main/AndroidManifest.xml:132` | Enrollment, matching, quality threshold, duplicate checking, USB hotplug/permission, license và ABI Iris thật chưa thể kết luận PASS. Cần thiết bị Iris tương thích, SDK/bản quyền được cấp, ma trận ABI/Android và người kiểm thử được phép. Emulator, ảnh raw có sẵn và test face không thay thế được bằng chứng phần cứng này. |
| FC-01 | EXISTING / thông tin | `app/build.gradle:140`, `:143`; `app/src/main/java/com/iritech/irissample/FaceMatchHelper.java:22`, `:76`; `database/face/FaceSimilarityCalculator.java:9`, `:11`, `:83` | Face đang dùng ML Kit + MobileFaceNet/LiteRT, tensor float32 `[1,112,112,3] → [1,192]`, cosine threshold 0.75. Đây là pipeline khác Iris. |
| FC-02 | EXISTING / thông tin | `app/src/main/java/com/iritech/irissample/FaceCaptureActivity.java:430`, `:684`, `:688`, `:693`, `:696`; `database/face/FaceRepository.java:67`, `:116`, `:119`, `:145` | Có yêu cầu đúng một mặt, kiểm tra vector hợp lệ, chặn đổi mặt không khớp bản cũ, kiểm tra trùng và lock đăng ký. Phạm vi trùng theo `type` tại `FaceRepository.java:70`, chưa phải chính sách trùng toàn hệ thống. |
| FC-03 | IMPROVE / MEDIUM | `app/src/main/java/com/iritech/irissample/FaceCaptureActivity.java:430`, `:455`, `:633`, `:646`, `:687` | Nhánh đã đọc kiểm tra số mặt/crop/vector nhưng chưa thấy quality gate đo blur, sáng, góc mặt, kích thước tối thiểu hoặc kiểm tra sống. Chưa có bằng chứng hiệu chỉnh FAR/FRR cho threshold 0.75. Cần xác nhận yêu cầu chống giả mạo và dataset kiểm định trước khi chọn giải pháp. |

Các đường dẫn rút gọn `MainActivity.java`, `database/face/...` trong bảng trên lần lượt tương đối với `app/src/main/java/com/iritech/irissample/`.

## 2. Điểm danh, demo, buổi học và báo cáo

| ID | Trạng thái / mức độ | Bằng chứng file:dòng | Kết luận và trường hợp ảnh hưởng |
|---|---|---|---|
| AT-01 | EXISTING / thông tin | `app/src/main/java/com/iritech/irissample/AttendanceRecorder.java:16`, `:21`, `:25`, `:27`, `:31`; `StudentListActivity.java:625`, `:673` | Luồng face ghi qua transaction, kiểm tra quyền/enrollment, dùng timezone VN và từ chối điểm danh lặp cùng sinh viên+môn+ngày. Có callback face matched trước bước ghi. |
| AT-02 | MISSING / HIGH | `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:189`; `AttendanceRecorder.java:31`; `backend/server/app/models.py:201`, `:214` | Chưa có `attendance_session`/`session_id`. Một môn có hai buổi trong một ngày bị gộp; recorder từ chối lần thứ hai. Nếu sản phẩm chỉ cho một buổi/môn/ngày thì phải ghi rõ giới hạn này. |
| AT-03 | BUG / HIGH | `app/src/main/java/com/iritech/irissample/AttendanceManagementActivity.java:822`, `:838`, `:876`, `:902`, `:925`, `:1430`; `DatabaseHelper.java:1241` | Tổng buổi được suy ra từ `DISTINCT checkin_date` của lịch sử điểm danh. Buổi có 0 người điểm danh không có hàng để xuất hiện; báo cáo học kỳ không thể tính đủ vắng mặt cho buổi đó. Ví dụ hai buổi đã học, buổi 2 cả lớp vắng → tổng buổi chỉ là 1. |
| AT-04 | BUG / HIGH | `app/src/main/java/com/iritech/irissample/DatabaseHelper.java:189`; `backend/server/app/models.py:201`; `MockCheckinActivity.java:318`, `:334`; `AttendanceManagementActivity.java:969`, `:973`, `:975`, `:981`, `:991` | Schema không có unique nghiệp vụ cho sinh viên+môn+ngày/buổi. Demo insert trực tiếp, không dùng guard lặp của recorder. Chart dùng Set để tính số vắng nhưng cộng đúng giờ/muộn theo từng row: có row trùng sẽ tăng số có mặt và làm lệch mẫu số/tỉ lệ. Đây là lỗi xác định với dữ liệu trùng, chưa khẳng định DB hiện có dữ liệu trùng. |
| AT-05 | NEED CONFIRMATION / HIGH | `app/src/main/java/com/iritech/irissample/MockCheckinActivity.java:98`, `:334`, `:337`, `:446`; `AccessPolicy.java:64`; `app/src/main/AndroidManifest.xml:73` | Demo có kiểm tra quyền nhưng ghi/xóa trực tiếp bảng `checkin_history`, trigger sync ở server mode; không có cờ `is_demo` trong bảng đã đọc. Có thể ảnh hưởng báo cáo thật và dữ liệu đồng bộ. Cần chốt demo phải tách DB/app QA hay được xem như sửa điểm danh nghiệp vụ. |
| AT-06 | NEED CONFIRMATION / HIGH | `app/src/main/java/com/iritech/irissample/StudentListActivity.java:254`, `:262`, `:265`; `AttendanceRecorder.java:27`; `AttendanceTimeUtils.java:139` | Sai ngày/ngoài cửa sổ giờ chỉ hiện cảnh báo rồi vẫn tiếp tục; recorder không kiểm tra lịch. Cần chốt đây là override được phép hay phải chặn. Nếu cho override, cần vai trò/quyền và lý do được ghi nhận. |
| AT-07 | BUG / MEDIUM | `app/src/main/java/com/iritech/irissample/AttendanceManagementActivity.java:679`, `:708`, `:712`; `AttendanceTimeUtils.java:139`, `:163` | Báo cáo dùng so sánh chuỗi HH:mm:ss với giờ bắt đầu+15 phút; utility cửa sổ giờ đã xử lý qua nửa đêm bằng số giây. Với ca 23:00–01:00, điểm danh 01:05 được report là đúng giờ vì chuỗi `01:05` nhỏ hơn `23:15`, trong khi utility xác định cửa sổ muộn. Không có cùng một quy tắc dùng chung. |
| AT-08 | IMPROVE / MEDIUM | `app/src/main/java/com/iritech/irissample/AttendanceManagementActivity.java:807`, `:887`, `:981`, `:1414` | Báo cáo dùng roster enrollment hiện tại cho các ngày lịch sử. Chưa thấy roster snapshot/effective dates; thay đổi enrollment có thể đổi kết quả lịch sử. Cần chốt quy tắc sinh viên vào/rời lớp. |

Các đường dẫn chỉ tên file trong bảng này tương đối với `app/src/main/java/com/iritech/irissample/`.

## 3. Test inventory và giới hạn bằng chứng

Đếm file source tại thời điểm audit: 59 file `*Test.java` trong `app/src/test/java`, 9 file trong `app/src/androidTest/java`, 15 file `test_*.py` trong `backend/server/tests`; ngoài ra có script legacy `test_phase3.py`, `test_phase5_sync.py`, `test_check.py`. Đây là số file, không phải số test đã PASS.

| Phạm vi | Hiện có | Thiếu/cần cải thiện |
|---|---|---|
| Face JVM/Robolectric | `FaceSimilarityCalculatorTest.java`, `FaceEmbeddingConverterTest.java`, `FaceDuplicateDetectionTest.java`, `FaceReferenceGuardRobolectricTest.java`, `ExistingStudentEnrollmentRobolectricTest.java`; cosine benchmark tại `app/src/test/java/com/iritech/irissample/FaceCosineJvmBenchmarkTest.java:13` | Chưa thấy accuracy/quality/liveness Iris hay face thực nghiệm đủ tập dữ liệu. Cosine synthetic không đo camera/inference/accuracy. |
| Attendance | `app/src/test/java/com/iritech/irissample/AttendanceTimeUtilsTest.java:7`, `:22`; `MockCheckinTimeRobolectricTest.java:14`; `AttendanceReferenceRobolectricTest.java:49`, `:67`; `CheckinAuthenticationRobolectricTest.java:23`, `:32`; `MockCheckinAccessRobolectricTest.java` | Chưa thấy coverage chuyên biệt buổi 0 người, 2 buổi/ngày, roster theo thời điểm, duplicate row/2 thiết bị, timezone VN của demo và đối chiếu CSV/chart/list cùng dataset. |
| Device | `app/src/androidTest/java/com/iritech/irissample/Cv1ModelContractTest.java:14`, `:34`; `Cv1DatabaseTest.java`; `DatabaseV21SyncTest.java`; `FaceSyncDeviceTest.java:25`, `:85`; `ServerConnectionTest.java:39`, `:65`; avatar/name tests | Device tests cần xem từng loại side effect trước khi chạy. `FaceSyncDeviceTest.java:88`, `:118` cấu hình server mode và ghi; `ServerConnectionTest.java:65` dùng API thật theo arguments. Không chạy trong Phase 0. |
| CI | `.github/workflows/android-ci.yml:80`, `:83` chạy unit tests/lint; `:52` assembleDebug; `app/build.gradle:25` có runner | Workflow hiện không có emulator/connected test job, backend pytest job hay hardware Iris gate. `android-ci.yml:40` cài API29 trong khi compileSdk=36 tại `app/build.gradle:15`; cải thiện provisioning SDK rõ ràng, chưa kết luận CI đang fail vì chưa xem run. |

### Báo cáo test đã có, không phải lần chạy mới

Chỉ tìm thấy 3 XML dưới `app/build/test-results/testDebugUnitTest/` trong lần đọc này:

| Báo cáo | Tests | Failures/errors/skipped | Timestamp trong XML |
|---|---:|---|---|
| `TEST-com.iritech.irissample.CheckinPersistenceRobolectricTest.xml:2` | 7 | 0/0/0 | 2026-11-27T13:27:47.268Z |
| `TEST-com.iritech.irissample.ExistingStudentEnrollmentRobolectricTest.xml:2` | 4 | 0/0/0 | 2026-11-27T13:28:09.520Z |
| `TEST-com.iritech.irissample.StudentNavigationRobolectricTest.xml:2` | 5 | 0/0/0 | 2026-11-27T13:28:26.887Z |

16 test được báo PASS trong artifact cục bộ; không có bằng chứng gắn chắc chắn với HEAD + toàn bộ thay đổi chưa commit, và không đại diện toàn bộ suite. Không chạy lại test để tạo số PASS mới.

`docs/BENCHMARK_REPORT.md:3`, `:7`, `:17`, `:19`, `:20`, `:26`, `:125` ghi nhận lần đo 13/11/2026, 3/3 pass, detect 34.78ms, extract 30.64ms, total 66.08ms, save Room 2.10ms và trỏ đến `docs/benchmark-results/20261113-223650-e3cc587/`. Thư mục raw results đó không có trong inventory local đã tìm; chỉ coi là báo cáo lịch sử, chưa xác minh độc lập. `FaceBenchmarkTest.java:69`, `:148` có test pipeline/Room thật; `scripts/run-face-benchmark.ps1:119` đẩy ảnh vào thiết bị và `:193` thu log. Không chạy vì cần dữ liệu/thiết bị được chấp thuận và có ghi dữ liệu test.

`backend/server/tests/conftest.py:12`, `:29`, `:51` dùng server/DB theo môi trường. DB fixture rollback không bảo đảm HTTP API fixture được rollback; không chạy pytest/API integration trên backend hiện hữu trong Phase 0.

## 4. Đề xuất giai đoạn sau khi duyệt kế hoạch

| Giai đoạn | File/phạm vi cần tác động | Test và migration cần có |
|---|---|---|
| P1 — chốt nghiệp vụ | `AttendanceTimeUtils`, `StudentListActivity`, `AttendanceManagementActivity`, demo policy | Xác nhận cửa sổ điểm danh/override, 1 hay nhiều buổi/ngày, roster lịch sử, cách tính đúng giờ/muộn/vắng và demo có đồng bộ không. Tạo dataset synthetic cố định, test report/CSV cùng oracle nghiệp vụ. |
| P2 — session và toàn vẹn | `DatabaseHelper`, `database/StudentSchema`, Room schema/migration, backend models/migrations, sync mapping/repository, `AttendanceRecorder` | Thêm bảng session và khóa `student_id + session_id`; backfill legacy từ môn+ngày nhưng đánh dấu không thể suy ra buổi 0 người hay nhiều buổi/ngày. Không tự suy đoán dữ liệu lịch sử. Migration phải xử lý hàng trùng trước khi thêm unique, có reconciliation hai thiết bị/offline và rollback plan. |
| P3 — thống nhất ghi/báo cáo/demo | `AttendanceRecorder`, `MockCheckinActivity`, `AttendanceManagementActivity`, export | Tách demo hoặc ghi nguồn/override rõ ràng; mọi writer theo contract thống nhất. Test concurrent writes, duplicates, buổi vắng toàn bộ, trước/sau enrollment, qua nửa đêm, sửa lịch sau điểm danh, CSV/chart/list, backend roundtrip. |
| P4 — tích hợp Iris | settings/dependencies, manifest, adapter SDK mới, template entity/repository và migration riêng | Chốt SDK/license/ABI; adapter capture/enroll/verify/identify, quality/duplicate/error contracts; fake adapter cho JVM. Template có modality/version/eye, không chung blob face. Hardware gate riêng: USB deny/hotplug, license, quality, same/different identity, duplicate enrollment, reset/re-enroll, timeout, lifecycle, latency/FAR/FRR. **BLOCKED cho đến khi có phần cứng và SDK hợp lệ.** |
| P5 — CI và bằng chứng | `.github/workflows/android-ci.yml`, runner/script QA, reports | Unit/Robolectric; backend trong DB/service test riêng; emulator QA riêng; opt-in device/hardware job. Lưu commit/dirty-state fingerprint, thiết bị/OS/ABI/model+SDK version, test count, raw logs không chứa biometrics, p50/p95/error rate. Báo cáo cũ giữ nhãn historical; không dùng để cam kết hiệu năng hiện tại. |

Không có source patch, commit, push, migration hay test execution được thực hiện bởi nhánh audit này.
