# Báo cáo Phase 0

## 1. Phạm vi và bằng chứng

- Baseline: nhánh `main`, HEAD `55bb7b74b2e9d04757bafe41409b99de7d98c0d5` **cộng thay đổi chưa commit** ghi trong [baseline.json](baseline.json).
- Kiểm kê: 117 file Java production (24.149 dòng), 28 layout XML; 12 file Python trong backend app. Đọc entry point, luồng liên quan, schema, repository, API, cấu hình và test của từng module. Không giải mã/reverse engineer binary SDK/model hay kiểm tra nội dung database chứa dữ liệu cá nhân.
- Có 59 file unit/Robolectric, 10 file device test, 15 file backend test. Đếm tĩnh: 313 annotation `@Test` unit, 39 `@Test` device, 92 hàm pytest; đây **không phải số test đã PASS**, cũng không phải tổng số case sau parameterization.
- Evidence trước Phase 0 còn trên đĩa: 16 test/3 suite không lỗi; phạm vi chỉ `CheckinPersistence`, `ExistingStudentEnrollment`, `StudentNavigation`. Báo cáo và hash trong [verification-evidence.json](verification-evidence.json). Build debug và cài máy ảo đã thực hiện ở yêu cầu trước, không đại diện kiểm thử cả dự án.
- Phase 0 không chạy lại full suite, không chạy exploit, không ghi/xóa/reset dữ liệu, không thử nhập/xóa tài khoản thật. Chưa đo baseline hiệu năng. Iris thật: **BLOCKED**, chưa có bằng chứng thiết bị/SDK/license hoạt động.

`EXISTING`: có implementation và có bằng chứng kiểm tra trong phạm vi nêu. `IMPROVE`: đã có nhưng thiếu yêu cầu hoặc chưa đủ bằng chứng ổn định. `MISSING`: chưa thấy implementation tương ứng. `BUG`: có đường code sai/cụ thể, kèm giới hạn xác minh. `NEED CONFIRMATION`: cần chốt nghiệp vụ hoặc thiết bị. Các phân loại không thay cho kết quả kiểm thử runtime.

## 2. Kiến trúc hiện tại

```mermaid
flowchart LR
    UI[Android Activity / XML / Adapter] --> POLICY[AccessPolicy / phiên đăng nhập]
    UI --> DB[DatabaseHelper / SQLiteOpenHelper]
    UI --> REPO[StudentRepository / FaceRepository]
    REPO --> ROOM[Room: StudentDao / FaceEmbeddingDao]
    ROOM --> LOCAL[(attendance.db v24)]
    DB --> LOCAL
    LOCAL --> OUTBOX[Outbox / deferred / cursor]
    OUTBOX --> SYNC[SyncManager / WorkManager / Retrofit]
    SYNC --> API[Flask / JWT / kiểm tra quyền]
    API --> PG[(PostgreSQL / pgvector)]
    API --> QUEUE[Redis / RQ worker]
    UI --> FACE[Camera / ML Kit / model khuôn mặt]
    IRIS[Iris SDK: luồng runtime bị comment]
```

- Java + XML/AppCompat; một số Material component, ListView và RecyclerView cùng tồn tại; không có kiến trúc ViewModel đồng nhất. Logic UI, query và nghiệp vụ thường nằm trong Activity lớn.
- `DatabaseHelper` và Room dùng **cùng file** `attendance.db`, version 24 (`database/StudentSchema.java:7`, `database/face/FaceDatabase.java`). Room chỉ quản lý một phần schema; không tạo thêm bản sao student database.
- Bảng nghiệp vụ: admin, subjects, students, enrollments, checkin_history, email recipient; có face_embeddings và các bảng/triggers phục vụ đồng bộ. Password đăng nhập quản trị và password điểm danh sinh viên là hai loại credential khác nhau.
- Sync có outbox, UUID, cursor, deferred FK, tombstone và retry. Backend hiện hữu gồm Flask, JWT, SQLAlchemy/PostgreSQL, pgvector, Redis/RQ. `PERMISSIONS.md` còn mô tả “không backend” và phiên chỉ trong RAM: tài liệu đã lệch source.
- Nhận diện khuôn mặt và Iris là **hai hệ sinh trắc khác nhau**. Không dùng `face_embedding` để kết luận sinh viên đã đăng ký Iris, không đổi ngưỡng/SDK để lấp khoảng trống Iris.

## 3. Hiện trạng theo module

| Module | Phân loại | Đã có | Còn thiếu/cần cải thiện |
|---|---|---|---|
| Đăng nhập | IMPROVE | Admin/Super Admin; server/local, hash, refresh/session, reset | Student account chưa có; kiểm tra vòng đời token và đồng nhất quyền nhiều tầng |
| Sinh viên — danh sách | IMPROVE | Tìm tên/mã có hỗ trợ dấu, phân trang 20, CRUD có kiểm tra scope, CSV, hiển thị mã | Hồ sơ chi tiết, trạng thái Iris thật, số môn, filter Iris/môn, sort tùy chọn, batch từ danh sách toàn hệ thống |
| Chọn sinh viên có sẵn trong môn | EXISTING | Tìm tên/mã, chọn nhiều, loại SV đã ghi danh, chỉ thêm quan hệ | Có 4 test tự động; chưa kiểm thử UI thiết bị toàn bộ cỡ màn hình/lifecycle |
| Lưu/ghi danh lặp cùng mã | EXISTING | PK student_id và enrollment cặp khóa; test không nhân bản hồ sơ | Không đồng nghĩa mọi luồng sync/CSV đã được chứng minh không trùng |
| Hồ sơ sinh viên 4 tab | MISSING | AddStudentActivity là form tạo/sửa; có dialog thống kê riêng | Chưa có màn hình 4 tab Thông tin/Môn học/Điểm danh/Iris và self-service |
| Môn học | IMPROVE | Tạo/sửa/xóa, tìm mã/tên/giảng viên, phân công GV, CSV, Xem SV/Nhập SV | Card chưa có số SV; chưa có filter GV/đã phân công độc lập; chi tiết mới là dialog thông tin |
| Điểm danh | IMPROVE / MISSING | Recorder theo SV/môn/ngày, kiểm tra đầu vào, trạng thái và báo cáo | Buổi học tường minh, roster theo buổi, chống trùng ở DB/API, trạng thái buổi, sửa có audit |
| Iris thật | NEED CONFIRMATION | Có dấu vết SDK, quyền và code cũ | Luồng khởi chạy/nhận kết quả bị comment; không có bằng chứng enrollment/matching/quality thật |
| Face | IMPROVE | Camera, vector, duplicate check, repository, test/model contract | Không thay thế Iris; cần benchmark/hardware E2E, lifecycle và bảo vệ dữ liệu |
| Demo | BUG | Có màn demo và sinh dữ liệu | Cần cô lập với dữ liệu chính thức; xem báo cáo Iris/điểm danh |
| Dashboard | MISSING | Trang chủ menu card theo quyền | Chưa có số liệu thật theo từng role, lịch gần nhất hay dashboard Student |
| Quản lý giảng viên | IMPROVE | CRUD, mã/email, validation, phân công qua module môn | Trạng thái active/inactive, filter, danh sách môn trong hồ sơ, invariant Super Admin cuối cùng xuyên tầng |
| CSV | BUG / IMPROVE | UTF-8, quoted field, validation, lỗi theo dòng, bỏ trùng mã | Hai lượt ghi trong luồng import SV, preview, template hiển thị, progress cụ thể, lifecycle/streaming |
| Báo cáo | IMPROVE | Theo môn/ngày/kì; biểu đồ, CSV/email theo quyền | Mẫu số buổi rõ ràng, buổi không ai checkin, theo GV/toàn hệ thống, xuất theo bộ lọc đồng nhất |
| Backup/restore | IMPROVE | Flow và test mã hóa/kiểm tra phiên đã có | Chạy phục hồi dữ liệu lớn/đời schema cũ trong bản sao; phân biệt backup cá nhân/toàn hệ thống |
| Audit log | MISSING | Có log kỹ thuật và metadata sync | Chưa đủ nhật ký nghiệp vụ actor/time/action/object/result, không lộ bí mật |

## 4. Ma trận quyền: thực tế và đích đề xuất

“Sở hữu” là môn do giảng viên đang được phân công; cần xác nhận quyền của người tạo sau khi chuyển giảng viên. Source chuẩn kiểm tra: `AccessPolicy.java:54–100`, login chỉ chấp nhận ADMIN/SUPER_ADMIN tại `LoginActivity.java:861–864`. Mục này mô tả quyền ứng dụng; các khoảng trống API ở mục 5 có thể làm suy yếu enforcement thực tế.

| Nghiệp vụ | Student hiện tại | Admin hiện tại | Super Admin hiện tại | Đích theo yêu cầu |
|---|---|---|---|---|
| Đăng nhập/hồ sơ cá nhân | Chưa có | Tài khoản mình | Tài khoản mình | Thêm Student chính chủ, whitelist trường được sửa |
| Xem danh sách SV | Không | Toàn bộ danh sách; sửa có scope | Toàn bộ | Student chỉ chính mình; Admin cần chốt trường PII được xem |
| Tạo/sửa SV | Không | Tạo trong môn mình; SV có sẵn phải thuộc scope khi sửa hồ sơ | Toàn bộ | Không tự cấp quyền sửa hồ sơ ngoài phạm vi chỉ vì biết mã |
| Gán/gỡ khỏi môn | Không | Môn mình | Mọi môn | Giữ; gỡ không xóa lịch sử |
| Xóa hồ sơ SV toàn hệ thống | Không | Từ chối ở UI/policy | Cho phép | Chỉ Super Admin, có retention và audit được duyệt |
| Tạo môn | Không | Có, gắn giảng viên theo policy | Có | Giữ, không dynamic permission |
| Sửa/xóa môn/điểm danh | Không | Môn phụ trách | Mọi môn | Chốt archive thay xóa nếu có lịch sử |
| Phân công/thay GV | Không | Không | Có | Giữ |
| Quản lý giảng viên | Không | Không | Có | Giữ; chặn vô hiệu/xóa Super Admin cuối |
| Iris | Không có self-service | Có UI/call cũ nhưng chưa hoạt động thật | Tương tự | Admin/Super Admin đúng scope, xác nhận SV và consent, audit |
| Demo | Không | Có trong policy hiện tại | Có | Cả hai; dữ liệu tách chính thức |
| Báo cáo/CSV | Không | Theo môn; email báo cáo bị chặn | Mọi môn, gửi email có quyền | Student chỉ cá nhân; không xuất PII ngoài scope |
| Cấu hình máy chủ/backup | Không | Không có quyền cấu hình toàn hệ thống theo hướng thiết kế | Có; có ngoại lệ bootstrap | Giữ, kiểm lại entry point bootstrap/offline |
| Nhật ký toàn hệ thống | Không | Chưa có | Chưa có | Super Admin; Admin chỉ thao tác trong phạm vi nếu cần |

Không tạo role thứ tư, không permission builder. Student là role **yêu cầu nhưng chưa triển khai**, không thể chỉ bật nút hoặc gán `STUDENT` vào Intent. Backend phải ràng buộc principal với student_id trên server.

## 5. Lỗi và rủi ro ưu tiên

Các nhận định dưới đây dựa trên đường code; chưa chạy tấn công/ghi dữ liệu để xác nhận khai thác. Tham chiếu chi tiết ở các báo cáo chuyên đề.

| ID | Mức | Phát hiện/bằng chứng | Tác động và phase |
|---|---|---|---|
| R01 | HIGH | Route sync nhận diện tên bảng không `strip()`, repository có `strip().lower()` (`backend/server/app/routes.py:220,660,681`; `repositories/sync_repository.py:281`) | Cùng input có thể bỏ qua kiểm tra quyền ở route rồi được repository chấp nhận. Phase 1: canonicalize/validate một lần, fail closed, test negative toàn alias |
| R02 | HIGH | Gỡ SV xóa cả checkin_history (`DatabaseHelper.java:1169–1181`); xóa toàn cục cũng xóa history (`:1146–1153`) | Mất lịch sử thật; chốt retention, sửa giao dịch và đồng bộ trước phát hành |
| R03 | HIGH | Backend thiếu hợp đồng enrollment/idempotency đầy đủ cho checkin; client khóa theo ngày, chưa session | Điểm danh sai phạm vi/trùng khi concurrency hoặc nhiều buổi/ngày; Phase 1 chặn lỗi hiện tại, Phase 3 model buổi |
| R04 | HIGH | Luồng Iris bị comment (`MainActivity.java:404–418`, `LoginActivity.java:456–467`) | Không thể nghiệm thu hệ thống nhận diện Iris bằng test face/mock; thiết bị/SDK/license là gate |
| R05 | HIGH | Demo dùng đường lưu điểm danh chính thức; xem báo cáo Iris/điểm danh | Sai báo cáo thật; cô lập dữ liệu từ Phase 1 |
| R06 | HIGH | Password reset/refresh token và scope sync/tombstone cần khép kín; báo cáo backend | Phiên cũ hoặc quyền cũ có thể tồn tại; Phase 1 và regression hai thiết bị |
| R07 | MEDIUM/HIGH | `ImportCsvActivity.java:74` gọi StudentImport.save rồi `:77` lặp ghi/ghi danh lần nữa; summary dùng kết quả lượt đầu `:99` | Không chứng minh nhân đôi student_id, nhưng có ghi lặp, thống kê sai/permission check không đồng nhất. Phase 1: một writer/transaction contract |
| R08 | MEDIUM | Thống kê dùng ngày có checkin làm buổi, không có explicit session; báo cáo chuyên đề | Buổi không ai điểm danh không hiện; mẫu số sai; Phase 3 |
| R09 | MEDIUM | Import recreated Activity `state != null` không mở picker, worker cũ không gắn lại (`ImportCsvActivity.java:35,130`) | Có thể màn trong suốt chờ vô hạn khi xoay/OS recreate trong lúc import; cần test tái hiện trước sửa |
| R10 | MEDIUM | Nhiều query/filter/load ảnh tại UI thread (`StudentListActivity.java:395,427,492`; `StudentAdapter.java:151`) | Nguy cơ lag với dữ liệu lớn, chưa có số đo ANR; Phase 2/6 |
| R11 | HIGH có điều kiện triển khai | Cleartext được cho phép trong manifest; Redis/Postgres publish port; credential/ảnh/vector cần phân loại backup | Chưa thử mạng/khai thác. Phải chốt môi trường dev/production và thiết kế bảo vệ; xem backend + Android report |
| R12 | MEDIUM | Repository/helper không phải tất cả đều tự có actor/scope; `StudentRepository.java:17` nhận IDs trực tiếp | Kiểm tra UI không đủ; thêm boundary nghiệp vụ và test gọi trực tiếp, không tạo thêm cơ chế quyền động |
| R13 | MEDIUM | `PERMISSIONS.md` lệch code: backend, phiên, demo/email | Người phát triển/test áp dụng sai hợp đồng; cập nhật cùng permission contract Phase 1 |
| R14 | MISSING | Chưa có audit log nghiệp vụ, Student account, session, inactive account đầy đủ | Không thể hoàn thành yêu cầu bằng sửa giao diện; cần schema additive được duyệt |

Chưa có căn cứ kết luận mọi bản ghi trùng tên là lỗi nhân bản. Evidence trước đó có tên trùng/mã khác; test PK/lặp cùng mã chỉ chứng minh phạm vi test. Không tự xóa dữ liệu test hoặc gộp người theo tên.

## 6. UI/UX đề xuất

Giữ Java/XML, AppCompat và xanh ngọc trong `colors.xml`/`styles.xml`. Không chuyển Compose hoặc thay SDK.

1. Dashboard ba role dùng aggregate query đúng scope; chỉ hiện số thật. Empty state giải thích thiếu dữ liệu; không đặt số giả để lấp card.
2. Dùng chung typography 14/16/20/24sp và spacing 8/12/16/24dp như lựa chọn thiết kế đề xuất; vùng chạm tối thiểu 48dp. Kiểm tra font scale 1.0/1.3/2.0, không khóa chiều cao nhãn.
3. Danh sách SV: tên/avatar mở hồ sơ, chọn nhiều là chế độ riêng; phân biệt thao tác chọn điểm danh và mở chi tiết. Một nguồn query/search/filter/sort dùng chung trước phân trang và xuất CSV.
4. Hồ sơ 4 tab; trạng thái Iris chỉ lấy từ bằng chứng Iris, thông tin face hiển thị riêng. Không hiển thị template/vector.
5. Chi tiết môn tái sử dụng danh sách SV và báo cáo hiện có; thêm đường vào buổi học, không viết hệ điểm danh thứ hai.
6. Một CTA chính mỗi bước. CSV vẫn mở picker trực tiếp; sau chọn tệp mới preview/validation rồi xác nhận nhập. Preview không phải màn yêu cầu chọn tệp lần hai.
7. Loading/empty/error/success nhất quán; lỗi tiếng Việt có hướng khắc phục, không toast lỗi kỹ thuật/secret. Lưu lựa chọn, bộ lọc, vị trí cuộn; tác vụ dài gắn vòng đời, không phụ thuộc Activity cũ.
8. Nút nguy hiểm ghi rõ **Gỡ khỏi môn** và **Xóa hồ sơ khỏi hệ thống**; cho thấy tác động dữ liệu trước xác nhận.
9. Biểu đồ không đặt nhãn vào lát 0/rất nhỏ; có bảng số liệu để đọc trên màn nhỏ và accessibility. Thay đổi biểu đồ hiện tại được giữ.

## 7. Các quyết định cần xác nhận

1. **Student login:** dùng mã SV hay email làm tên đăng nhập; ai cấp/kích hoạt/reset tài khoản? Đề xuất credential tài khoản riêng, không tái dùng mật khẩu điểm danh hiện tại; giữ bảng admin và liên kết student account với student_id.
2. **Iris hay Face:** SDK/version/license/thiết bị Iris nào được phép dùng? Có tiếp tục face như phương thức riêng không? Chưa có thiết bị thì phần Iris phải BLOCKED, không đánh PASS bằng camera face.
3. **Retention:** gỡ khỏi môn giữ toàn bộ lịch sử là mặc định đề xuất. Xóa toàn cục sẽ archive/ẩn danh hay xóa thật; giữ bao lâu; môn có lịch sử có được xóa không? Không tự chọn thời hạn lưu dữ liệu.
4. **Buổi học:** một môn có nhiều buổi cùng ngày không; ai được mở/đóng/sửa kết quả; quy tắc đi muộn; cho phép nhập bù không? Đề xuất session có roster snapshot, buổi tương lai không tính vắng.
5. **Scope Admin:** xem toàn bộ danh mục sinh viên có được xem mọi PII không; người tạo còn quyền sau khi chuyển GV không? Đề xuất sửa hồ sơ chỉ sinh viên thuộc môn đang phụ trách, ghi danh không tự cấp quyền sửa lịch sử môn khác.
6. **Triển khai:** local/offline có phải tính năng chính thức lâu dài, hay chỉ cache của server; chính sách phát hành và khóa ký release; thiết bị/mạng được phép dùng để đo hiệu năng?

## 8. Khuyến nghị duyệt

Duyệt kế hoạch theo Phase 1–6 trong [IMPLEMENTATION-PLAN.md](IMPLEMENTATION-PLAN.md). Ưu tiên Phase 1 xử lý quyền API, mất lịch sử, dữ liệu demo và ghi lặp CSV. Không thực hiện phần schema/SDK chưa được xác nhận. Chưa thể kết luận dự án hoàn thiện hoặc sẵn sàng production.
