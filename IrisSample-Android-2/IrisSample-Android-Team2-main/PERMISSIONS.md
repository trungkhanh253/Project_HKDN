# Phân quyền ứng dụng Android

Ứng dụng hiện lưu dữ liệu cục bộ; workspace không có API/backend. `ADMIN` trong cơ sở dữ liệu là **giáo viên**. Danh tính được thiết lập sau khi đăng nhập thành công và giữ trong bộ nhớ tiến trình; khi đăng xuất hoặc tiến trình khởi động lại phải đăng nhập lại. Không dùng email/role từ `Intent` làm bằng chứng đăng nhập.

Ký hiệu: ✅ toàn bộ; 🔒 chỉ tài khoản hoặc môn được phân công (`subjects.instructor_id`); ❌ từ chối. Vai trò/giá trị không nhận diện được mặc định bị từ chối.

Với sinh viên đã tồn tại, giáo viên chỉ được sửa hồ sơ khi sinh viên đã ghi danh vào môn mình phụ trách. Import một mã sinh viên đã tồn tại vào môn khác chỉ thêm ghi danh, không ghi đè hồ sơ gốc.

| Chức năng | Sinh viên | Giáo viên | Super Admin |
|---|---|---|---|
| Đăng nhập tài khoản quản trị, đặt lại mật khẩu bằng token | ❌ | 🔒 | 🔒 |
| Xem/sửa hồ sơ tài khoản | ❌ | 🔒 | 🔒 |
| Tạo/xem/sửa/xóa/import giáo viên | ❌ | ❌ | ✅ |
| Xem môn | ❌ | 🔒 | ✅ |
| Tạo/import môn | ❌ | 🔒 | ✅ |
| Sửa/xóa môn | ❌ | 🔒 | ✅ |
| Gán/chuyển giáo viên phụ trách | ❌ | ❌ | ✅ |
| Xem sinh viên và ghi danh | ❌ | 🔒 | ✅ |
| Thêm/sửa sinh viên và khuôn mặt | ❌ | 🔒 | ✅ |
| Import sinh viên | ❌ | 🔒 | ✅ |
| Gỡ sinh viên khỏi môn | ❌ | 🔒 | ✅ |
| Xóa sinh viên khỏi hệ thống | ❌ | ❌ | ✅ |
| Điểm danh thủ công, xem thống kê, xuất CSV | ❌ | 🔒 | ✅ |
| Sao lưu/khôi phục, điểm danh demo | ❌ | ❌ | ✅ |
| Gửi email báo cáo | ❌ | ❌ | ❌ |

Điểm danh bằng mật khẩu sinh viên vẫn là luồng xác thực riêng trên thiết bị. Sinh viên chưa có tài khoản đăng nhập/role trong schema, nên chưa thể cấp quyền truy cập các màn hình hoặc tự xem dữ liệu theo role `STUDENT`. Việc thêm tài khoản sinh viên cần thiết kế và duyệt thay đổi schema riêng.

Ngoại lệ khởi tạo: khi chưa tồn tại Super Admin, ứng dụng cho phép tạo Super Admin đầu tiên hoặc khôi phục từ bản sao lưu với mật khẩu bản sao lưu. Sau khi đã có Super Admin, tạo giáo viên và sao lưu/khôi phục yêu cầu phiên Super Admin.

Quyền được định nghĩa tại `AccessPolicy.java`; các màn hình kiểm tra lúc mở và các thao tác ghi/xuất quan trọng kiểm tra lại trước khi thực hiện. Đây là kiểm soát trong ứng dụng Android, không phải kiểm soát phía server. Khi có backend, mọi endpoint phải xác thực và thực thi lại cùng ma trận trên server; 401/403 chỉ áp dụng cho API đó.
