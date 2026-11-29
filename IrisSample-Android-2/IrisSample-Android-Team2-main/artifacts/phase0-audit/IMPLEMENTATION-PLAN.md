# IrisSample — Implementation Plan sau Phase 0

> **For agentic workers:** Sau khi người dùng duyệt, dùng `superpowers:executing-plans` hoặc phương thức thực thi được người dùng chọn, làm từng task và kiểm tra trước task tiếp theo. Không coi tài liệu này là quyền bắt đầu sửa source.

**Goal:** Hoàn thiện nghiệp vụ, quyền và UI của ba role trên kiến trúc hiện có; không xây lại ứng dụng.

**Architecture:** Giữ Java/XML/AppCompat, SQLiteOpenHelper + Room chung `attendance.db`, Retrofit/WorkManager và Flask/PostgreSQL. Tách boundary nghiệp vụ ở các module cần sửa, truyền principal/scope vào thao tác dữ liệu; không thêm hệ quyền động hoặc chuyển toàn bộ framework.

**Tech Stack:** Các dependency/version hiện tại trong `app/build.gradle`; không đề xuất nâng hàng loạt thư viện trong nhiệm vụ này.

**Spec:** [Yêu cầu người dùng](requirements.md), [Audit](AUDIT.md), [Checklist](FEATURE-CHECKLIST.md).

## Global Constraints

- Không sửa source trước khi người dùng duyệt; không commit/push nếu chưa được yêu cầu riêng.
- Không reset DB, không destructive migration; sao lưu có kiểm tra phục hồi trước thay đổi schema; không sửa dữ liệu thật để test.
- Không tạo role thứ tư, không hardcode tài khoản/mật khẩu/số Dashboard.
- Không đổi SDK/thuật toán/ngưỡng matching Iris/Face khi chưa có căn cứ và duyệt riêng.
- Mỗi phase giữ tương thích client/dữ liệu cũ, lưu checkpoint và evidence rồi mới chuyển phase.
- PASS chỉ dành cho case đã thực thi; NOT RUN/BLOCKED/FAIL ghi riêng, không suy từ source hay build thành công.
- Các đường dẫn bên dưới tương đối repo. `J` = `app/src/main/java/com/iritech/irissample`, `T` = `app/src/test/java/com/iritech/irissample`, `D` = `app/src/androidTest/java/com/iritech/irissample`, `B` = `backend/server`.
- Các tên file mới là **đề xuất**. Chốt model/contract được đánh dấu cần xác nhận trước khi tạo migration/interface tương ứng.

## Review Focus

1. Account/scope đổi khi UI, import hoặc sync đang chạy: kết quả cũ không được ghi vào tài khoản/scope mới.
2. Student bị gỡ/ghi danh lại sau buổi học: thống kê quá khứ không đổi và hồ sơ không nhân bản.
3. Ca qua nửa đêm, nhiều buổi cùng ngày, buổi 0 người điểm danh: không tính sai hoặc mất buổi.
4. CSV trùng/SQL lỗi giữa file, rotate/process recreation: kết quả nhập phải khớp số dòng đã commit.
5. Restore đang có pending outbox/tombstone và hai thiết bị sync: không hồi sinh bản ghi trái policy hay để mẫu sinh trắc ngoài scope.

## Phase 0 — Checkpoint audit

- [x] Inventory source/module/schema/test và working tree.
- [x] Báo cáo thực tế khác yêu cầu, ma trận quyền, lỗi/rủi ro và UI/UX.
- [x] Đề xuất phase/files/migration/tests/checklist/handoff.
- [ ] Người dùng duyệt kế hoạch và các quyết định trong AUDIT mục 7.

## Phase 1 — Quyền và lỗi nghiệp vụ quan trọng

### P1.1 — Hợp đồng quyền Android/API và tài khoản

**Modify:** `J/AccessPolicy.java`, `J/auth/AuthRepository.java`, `J/ServerSessionCoordinator.java`, `B/app/routes.py`, `B/app/auth.py`, `B/app/repositories/sync_repository.py`, `B/app/openapi.yml`, `PERMISSIONS.md`.

**Create nếu cần:** `B/app/authorization.py` nhận principal + canonical operation + target đã resolve. Không nhận role từ client làm bằng chứng.

- [ ] Viết regression cho alias/case/whitespace/list/object, UUID vs natural key, DELETE student của Admin, unknown/disabled role, stale token và refresh sau reset. Case không có quyền phải 401/403 và DB không đổi.
- [ ] Chạy test để thấy lỗi đúng nguyên nhân trên fixture riêng; không dùng API/database hiện tại.
- [ ] Chuẩn hóa/validate một lần trước authorization; enforce lại tại boundary ghi. Bỏ security/reset fields khỏi DTO profile/generic sync; preserve self-update fields được phép.
- [ ] Chốt và thực hiện auth_version/revocation cùng migration M1 nếu duyệt; không đổi khóa JWT toàn hệ thống để thu hồi một user.
- [ ] Kiểm tra luồng local/offline, bootstrap và gọi trực tiếp service/repository không bỏ qua guard.

**Test:** `T/AccessPolicyTest.java`, `T/AccessPolicyRobolectricTest.java`, `T/ServerLogoutRobolectricTest.java`, `B/tests/test_role_access.py`, `B/tests/test_security.py`, `B/tests/test_password_reset_flow.py`.

### P1.2 — Retention, cleanup, restore và demo

**Modify:** `J/DatabaseHelper.java`, `J/StudentListActivity.java`, `J/StudentManagementActivity.java`, `J/AdminListActivity.java`, `J/AdminDetailActivity.java`, `J/MockCheckinActivity.java`, `J/BackupRestoreHelper.java`, `J/BackupRestoreActivity.java`, `J/sync/data/SQLiteSyncRepository.java`, `J/sync/worker/SyncWorkScheduler.java`, các backend repository liên quan.

- [ ] Chốt retention và restore cross-account/server trước sửa đường xóa. Đích đề xuất: withdraw không xóa history; global erase là workflow riêng của Super Admin.
- [ ] Viết test withdraw→reenroll giữ history; lỗi DB không làm mất ảnh; cache/scope/remote-delete không để admin vector orphan; restore không chạy đồng thời writer/sync.
- [ ] Cô lập demo bằng kho QA/local riêng, không outbox dữ liệu demo vào bảng chính thức. Đọc số liệu Dashboard/report không bao gồm demo. Không tự xóa demo cũ chưa xác định nguồn.
- [ ] Chạy regression backup sai password/tamper/schema mới, rollback khi lỗi, pending outbox/tombstone hai thiết bị trên bản sao dữ liệu.

**Test:** `T/CheckinBackupRestoreRobolectricTest.java`, `T/CheckinPersistenceRobolectricTest.java`, `T/sync/SyncStabilityAndConflictRobolectricTest.java`; đề xuất `T/EnrollmentRetentionRobolectricTest.java`, `T/DemoIsolationRobolectricTest.java`, `T/RestoreConcurrencyRobolectricTest.java`.

### P1.3 — Một luồng ghi CSV và thời gian thống nhất

**Modify:** `J/ImportCsvActivity.java`, `J/StudentImport.java`, `J/StudentManagementActivity.java`, `J/AttendanceTimeUtils.java`, `J/AttendanceManagementActivity.java`, `B/app/tasks.py`.

- [ ] Test một dòng chỉ commit một lần; student có sẵn chỉ thêm enrollment, không ghi đè hồ sơ; summary phản ánh đúng kết quả commit.
- [ ] Test quyền bị thu hồi khi worker đang chạy; lỗi SQL giữa file theo chính sách partial/atomic đã chốt.
- [ ] Bỏ vòng ghi thứ hai và thống nhất contract import; giữ picker mở trực tiếp. Xử lý lifecycle job/progress không để Activity mới đứng chờ.
- [ ] Dùng một quy tắc thời gian cho recorder/report; test ca 23:00–01:00, trước/đúng/sau ranh giới muộn. Không đổi nghiệp vụ cửa sổ giờ khi chưa duyệt.

**Test:** `T/ImportCsvFlowRobolectricTest.java`, `T/ImportCsvActivityRobolectricTest.java`, `T/StudentImportRepositoryRobolectricTest.java`, `T/AttendanceTimeUtilsTest.java`, `B/tests/test_import_jobs.py`.

**Gate Phase 1:** R01/R02/R03 hiện tại/R05/R06/R07 có test regression đạt trong phạm vi triển khai; không còn đường Admin xóa Student toàn cục hoặc ghi ngoài scope qua API. Nếu retention/restore chưa chốt, task tương ứng BLOCKED và không tuyên bố phase hoàn thành. Giữ nguyên history/count/hash cần giữ trên fixture. Build + lint + unit + backend role tests đạt, role E2E có evidence. Checkpoint CP1 ghi phạm vi còn blocked.

## Phase 2 — Sinh viên và hồ sơ 4 tab

### P2.1 — Student principal và self-service

**Create đề xuất:** `J/StudentDetailActivity.java`, `J/StudentDetailRepository.java`, `J/StudentAccountRepository.java`, `app/src/main/res/layout/activity_student_detail.xml`; các layout tab riêng. Backend service/endpoint student account và own profile.

**Modify:** `J/LoginActivity.java`, `J/ProfileActivity.java` hoặc reuse phần field phù hợp, `J/AccessPolicy.java`, `J/auth/{AuthApi,AuthRepository,LoginResponse,MeResponse,AuthTokenStore}.java`, `J/network/ApiService.java`, manifest, `B/app/{models,routes,auth}.py`.

- [ ] Chốt login identifier, cấp tài khoản/reset, whitelist field, online/offline. Đề xuất student account linked student_id, credential riêng; không biến checkin_password thành login credential.
- [ ] Viết test Student không thể đọc/sửa người khác bằng đổi ID/Intent/query/export hoặc gọi repository/API trực tiếp; cấm sửa mã, kết quả và biometric.
- [ ] Tạo identity/API/schema M2 và UI 4 tab. Reuse StudentRepository/StudentEntity/recorder/report, không tạo student mirror.
- [ ] Tab Iris chỉ hiển thị trạng thái có bằng chứng; thiếu tích hợp hiện “Chưa có dữ liệu Iris”, không suy từ avatar/face vector. Các action thay Iris tiếp tục gate phần cứng/SDK.

### P2.2 — Danh sách và thao tác hàng loạt

**Modify:** `J/StudentListActivity.java`, `J/StudentAdapter.java`, `J/ExistingStudentEnrollmentDialog.java`, `J/database/{StudentDao,StudentRepository}.java`, `app/src/main/res/layout/{activity_student_list,item_student}.xml`.

- [ ] Một query/filter contract cho tên/mã/môn/Iris/status buổi/sort; page 20 giữ nguyên mặc định. Tên/avatar/detail mở hồ sơ; chế độ multi-select không xung đột chọn để điểm danh.
- [ ] Test tìm/lọc/sort trước pagination, reset page đúng lúc, không nhảy cuộn khi sync không đổi dữ liệu; total và count kết quả đúng.
- [ ] Batch assignment chỉ tạo membership, giữ lựa chọn qua filter/page; test cùng tên khác mã, trùng mã, 0/1/20/21/10.000 sinh viên và thu hồi quyền giữa chừng.
- [ ] Query/thumbnail tác vụ nặng chạy nền và gắn lifecycle; chưa quyết định paging SQL/index mới trước baseline đo.

**Test đề xuất:** `T/StudentDetailAccessRobolectricTest.java`, `T/StudentAccountTest.java`, `T/StudentListPaginationRobolectricTest.java`, `T/ExistingStudentEnrollmentRobolectricTest.java`, `B/tests/test_student_self_access.py`; device E2E ba role.

**Gate Phase 2:** 4 tab có trạng thái loading/empty/error; Student isolation negative cases đạt; batch không đổi profile; migration M2 giữ dữ liệu cũ; filter/page/export khớp cùng dataset. Iris hardware chưa đạt phải ghi riêng BLOCKED, không đánh toàn module Iris hoàn thành.

## Phase 3 — Môn học, buổi học và điểm danh

### P3.1 — Session và dữ liệu lịch sử

**Create đề xuất:** `J/AttendanceSessionRepository.java`, `J/SubjectDetailActivity.java`, layout chi tiết môn; server session service/model. Reuse StudentListActivity và AttendanceManagementActivity làm đường vào roster/report.

**Modify:** `J/SubjectListActivity.java`, `J/adapter/SubjectWithSchedulesAdapter.java`, `J/model/SubjectWithSchedules.java`, `J/AttendanceRecorder.java`, `J/model/AttendanceRecord.java`, `J/AttendanceManagementActivity.java`, database/sync model và `B/app/{models,routes}.py`, `B/app/repositories/{checkin_repository,sync_repository}.py`.

- [ ] Chốt session status, nhiều buổi/ngày, roster tại thời điểm buổi, đi muộn, override/sửa có lý do. Đề xuất `AttendanceSessionRepository` cung cấp create/open/close/list và roster snapshot; chi tiết chữ ký chốt cùng model M3 trước viết code.
- [ ] Test hai buổi cùng ngày, buổi 0 người, buổi tương lai, ca qua đêm, SV chưa/đã hết enrollment, xác thực thất bại, chưa Iris, hai thiết bị gửi cùng lượt và retry sau timeout.
- [ ] Tạo session model + constraint unique `(session_id, student_id)` cho record chính thức mới; server xác minh scope/enrollment/method. Giữ lịch sử legacy riêng, không tự tạo buổi “đã học” từ lịch tương lai.
- [ ] Reuse pipeline nhận diện hiện có. Chỉ bật Iris thật sau contract/hardware verification; face/manual được nhận diện bằng method riêng, không gán nhãn IRIS.

### P3.2 — Detail môn và thống kê đúng session

- [ ] Card có số SV thật, filter GV/assignment; detail nối thông tin, lịch, roster, CSV, session, report/export hiện có.
- [ ] Thống kê chỉ buổi đã diễn ra/đủ điều kiện theo policy; dùng roster snapshot để enrollment thay đổi không viết lại lịch sử.
- [ ] Test correction giữ bản gốc và audit actor/lý do, không sửa trực tiếp âm thầm; export số liệu khớp màn hình.

**Test đề xuất:** `T/AttendanceSessionTest.java`, `T/AttendanceStatisticsTest.java`, `T/AttendanceReferenceRobolectricTest.java`, `B/tests/test_attendance_sessions.py`, `D/IrisAttendanceDeviceTest.java` (BLOCKED nếu thiếu thiết bị).

**Gate Phase 3:** full session flow + zero attendance + concurrency đạt trên Android/backend; old records còn đọc được, không reset UUID/history/outbox; real Iris gate độc lập có evidence thực tế hoặc ghi BLOCKED.

## Phase 4 — UI/UX, Dashboard và Navigation

**Modify:** `J/MainActivity.java`, danh sách/detail/form đã nêu, `app/src/main/res/values/{colors,styles,strings}.xml`, layout/header/button/dialog dùng lại. **Create đề xuất:** `J/DashboardRepository.java` và layout card role trong framework hiện tại.

- [ ] Snapshot/test aggregate theo principal: Admin chỉ môn mình; Super Admin tổng toàn hệ thống; Student chỉ chính mình. Test fixture 0, 1, nhiều môn, buổi tương lai và withdrew.
- [ ] Dashboard thật: số môn/SV/GV, trạng thái Iris thật, buổi/lịch sử, liên kết chức năng đúng role. Không dùng `has_face` thay `has_iris`.
- [ ] Chuẩn hóa spacing/typography/state/accessibility; icon nút có contentDescription; form scroll khi keyboard, validate inline; phục hồi state/search/page khi rotate.
- [ ] UI test 320/360/411dp, landscape nếu hỗ trợ, font 1.0/1.3/2.0, keyboard mở, nội dung Việt dài; tap liên tiếp không mở trùng màn.

**Test đề xuất:** `T/DashboardRepositoryTest.java`, `T/StudentNavigationRobolectricTest.java`, `D/RoleDashboardDeviceTest.java`. Gate: aggregate khớp SQL/API fixture, accessibility/layout không đè/cắt CTA, không lỗi back stack/phiên; người dùng review hình ảnh trước đánh hoàn thành UI.

## Phase 5 — Admin, CSV, báo cáo và nhật ký

**Modify:** `J/{AdminListActivity,AdminDetailActivity,RegisterAdminActivity,SubjectListActivity,StudentCsvParser,StudentImport,ImportCsvActivity,StudentManagementActivity,AttendanceManagementActivity}.java`, backend `app/{tasks,csv_validation,models,routes}.py`, `openapi.yml`.

**Create đề xuất:** service/account status/audit repository, CSV preview UI và report query dùng chung. Chốt schema M4 khi cần.

- [ ] Admin search/status, activate/deactivate, môn phụ trách và đổi GV; service transaction chặn xóa/disable Super Admin cuối, kể cả hai request đồng thời. Không reset password qua generic sync fields.
- [ ] CSV template → chọn tệp trực tiếp → preview hợp lệ/lỗi theo dòng → xác nhận → progress → kết quả commit. Bản ghi có sẵn không overwrite; bỏ qua/add membership theo lựa chọn nghiệp vụ rõ ràng. Test UTF-8/BOM/quoted/malformed/oversize/duplicates/FK lỗi/concurrency/cancel/rotate.
- [ ] Thống kê SV/môn/GV/buổi/date range, CSV export chung dataset, escape CSV và bảo vệ spreadsheet formula; kiểm tra scope trước query/export, không xuất password/vector/template.
- [ ] Audit actor/time/action/target/result/request ID/lý do; server là nguồn tin cậy. Android offline events không được giả làm sự kiện đã xác thực server. Test không ghi password/token/vector/ảnh/reset token.

**Test:** các parser/import tests hiện có, `B/tests/test_csv_validation.py`, `test_import_jobs.py`, `test_role_access.py`; đề xuất `test_admin_lifecycle.py`, `test_audit_events.py`, `T/ReportExportTest.java` và device CSV flow.

**Gate Phase 5:** preview/count/error/progress khớp dữ liệu commit; last-admin invariant đạt API/DB/service; audit đủ các thao tác yêu cầu; mọi report tính/CSV đúng scope và session; không có bí mật trong logs/exports.

## Phase 6 — Security, hiệu năng và Regression

**Modify theo bằng chứng:** Manifest/network config, `B` deployment/config/API limits, query/index/thumbnail/worker, `.github/workflows/android-ci.yml`; không tối ưu hàng loạt trước đo.

- [ ] Cấu hình HTTPS và môi trường dev/production, Redis internal/ACL, payload limits/redaction, lifecycle/revocation, cache/backup sinh trắc theo policy đã duyệt; kiểm tra dependency có căn cứ, không đổi thuật toán matching.
- [ ] Benchmark baseline và sau thay đổi trên cùng thiết bị/build/dataset được phép: 100/1.000/10.000 SV; query/search/page/import/duplicate face/nhận diện. Ghi p50/p95, bộ nhớ, lỗi/ANR và số lượng dữ liệu. Chốt ngưỡng nghiệm thu sau baseline; không bịa mốc hiệu năng.
- [ ] Chạy full JVM, lint/build, backend isolated DB, migration matrix và device E2E ba role; bổ sung CI backend/device phù hợp tài nguyên. Failure ngoài phạm vi vẫn là blocker hoặc được người dùng chấp nhận rõ ràng.
- [ ] Real Iris: SDK/license/USB/ABI/hotplug/quality/duplicate/failed matching/network interruptions, consent và thiết bị thật. Không có thiết bị: giữ BLOCKED.

**Gate Phase 6:** không còn lỗi HIGH mở trong phạm vi bàn giao; mọi ca đã chạy có evidence, không dùng unit để thay hardware; baseline so sánh được; backup phục hồi đã chứng minh; remaining BLOCKED được báo rõ và không gắn nhãn production-ready.

## Migration database — phương án đề xuất, chưa thực thi

| Mã | Nhu cầu | Thay đổi additive dự kiến | Điều kiện trước triển khai |
|---|---|---|---|
| M1 | Phase 1: retention, revoke, audit tối thiểu | Trạng thái/thời điểm membership, auth_version/account status, event metadata cần thiết | Chốt retention/restore/session policy; server/client cùng hợp đồng |
| M2 | Phase 2: Student account | Bảng student_accounts liên kết student_id + credential hash riêng; principal/token mapping | Chốt mã/email, cấp/reset, offline, field whitelist; không tạo password mặc định |
| M3 | Phase 3: buổi học | attendance_sessions, roster snapshot, checkin session_id nullable cho legacy, method/source, constraint/index cho dữ liệu mới | Chốt buổi và thống kê; khảo sát duplicates read-only; không gộp/xóa hàng cũ âm thầm |
| M4 | Phase 5: audit/admin | audit_events, correction history/account lifecycle nếu M1 chưa đáp ứng | Audit không chứa PII/biometric payload/secret; luật giữ log được duyệt |

- `StudentSchema.VERSION` hiện 24. Phân bổ version mới cho **từng schema thực sự phát hành**, bắt đầu 25; không dồn nhiều phase vào version chưa chốt hoặc sửa migration đã chạy.
- SQLiteOpenHelper/Room export identity/schema phải đồng bộ; backend dùng Alembic migration additive tương ứng. Không gọi fallbackToDestructiveMigration hoặc reset.
- Trước mỗi migration: backup mã hóa được phép, xác minh hash/integrity và restore trên bản sao; ghi counts/UUID/FK/outbox/schema. Không in password/vector/ảnh.
- Fixture 20/21/22/23/24 → target, migration interrupted/failure, rollback và older-client behavior phải được thực thi. Nếu SQLite cần rebuild table, thiết kế copy/validate/atomic swap và recovery riêng, không áp dụng khi chưa duyệt.
- Không dùng lịch hoặc checkin_date để tự tạo buổi đã diễn ra mà không gắn nguồn legacy/độ chắc chắn. Không tự đánh vắng các buổi tương lai.
- Quét duplicate chỉ đọc trước unique mới; trường hợp trùng cần kế hoạch hòa giải được duyệt, không tự xóa bản ghi.

## Verification commands và môi trường

Lệnh dự kiến sau duyệt, chạy trong môi trường test riêng:

```powershell
.\gradlew.bat --no-daemon '-Dorg.gradle.jvmargs=-Xmx512m' --max-workers=1 -I .gradle/qa-test-memory.init.gradle :app:testDebugUnitTest :app:lintDebug :app:assembleDebug --console=plain
```

File init memory hiện là cấu hình local bị ignore; CI cần cấu hình tương đương đã review, không phụ thuộc máy cá nhân. Chạy test unit đúng tên trước, full suite là gate cuối phase, không lặp vô cớ. Device: `:app:connectedDebugAndroidTest` chỉ trên AVD/thiết bị test được chỉ định; test có thể ghi fixture, không dùng thiết bị dữ liệu thật.

Backend: tạo DB/Redis test tách biệt, đặt `TEST_BASE_URL`/`TEST_DATABASE_URL` của test service rồi `python -m pytest backend/server/tests -q`. Không chạy suite hiện tại trỏ mặc định `localhost:5000` khi đó là backend chứa dữ liệu người dùng: một số tests chủ động ghi dữ liệu.

Evidence mỗi phase gồm command, exit code, commit + working-tree hash, suite/case, thiết bị/SDK, dataset, expected/actual, artifact và lỗi còn mở. Kiểm thử tấn công chỉ trên fixture được phép, không gửi payload thử lên backend đang dùng.

## Bàn giao sau mỗi phase

- [ ] Cập nhật Feature Checklist bằng evidence cụ thể.
- [ ] Ghi CP1…CP6, source/schema/protocol version, migration/rollback và blocker.
- [ ] Regression phạm vi liên quan đạt trước chuyển phase; lỗi mới sửa trong phase đó.
- [ ] Bàn giao ảnh/video/UI evidence nếu có thay UI và giữ yêu cầu test thủ công của người dùng.
- [ ] Không tự commit/push; chờ yêu cầu riêng.
