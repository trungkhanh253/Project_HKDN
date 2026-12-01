# Phase 0 — Audit IrisSample IriAegis 26T

Ngày: **27/11/2026**. Trạng thái: **chỉ audit và đề xuất; chưa được duyệt triển khai**.

## Hồ sơ bàn giao

- [Báo cáo tổng hợp](AUDIT.md): kiến trúc, hiện trạng, phân quyền, lỗi và đề xuất UI/UX.
- [Kế hoạch Phase 1–6](IMPLEMENTATION-PLAN.md): công việc, file, migration, kiểm thử và tiêu chí nghiệm thu.
- [Feature Checklist](FEATURE-CHECKLIST.md): đối chiếu yêu cầu, trạng thái và phase phụ trách.
- [Session Handoff](SESSION-HANDOFF.md): checkpoint, ràng buộc và bước tiếp theo.
- [Android: dữ liệu và phân quyền](android-data-roles.md).
- [Backend/API](backend.md).
- [Iris, điểm danh và kiểm thử](iris-attendance-tests.md).
- [Baseline có hash source](baseline.json), [bằng chứng JUnit trước Phase 0](verification-evidence.json).

## Giới hạn kết luận

Đây là audit source và cấu trúc kiểm thử, không phải chứng nhận toàn ứng dụng đã PASS. Không chạy thao tác ghi lên database/API trong Phase 0. Không thay source, SDK, migration, tài khoản, ngưỡng nhận diện; không commit/push.

Các sửa đổi CSV, biểu đồ và chọn sinh viên có sẵn từ các yêu cầu trước vẫn được giữ nguyên, chưa commit. Baseline là **working tree**, không chỉ commit `55bb7b74`.

Không tìm thấy skill cài sẵn mang tên “Harness Engineering”. Các cơ chế yêu cầu được thể hiện bằng checklist, baseline hash, evidence, checkpoint và handoff trong thư mục này; không cài plugin hay tạo framework mới.
