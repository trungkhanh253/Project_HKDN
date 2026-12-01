# IrisSample — IriAegis 26T

Ứng dụng Android duy nhất nằm trong `app/`. App này có chế độ Standalone và Server Mode để kết nối backend Nhóm 1; xem [hướng dẫn tích hợp](docs/integration-backend-android.md).

Báo cáo dễ hiểu để gửi hai nhóm: [Báo cáo chi tiết tích hợp Nhóm 1 và Nhóm 2](docs/Bao-cao-chi-tiet-tich-hop-Nhom-1-Nhom-2.docx).

<p align="center">
  <strong>Ứng dụng Android hỗ trợ quản lý lớp học và điểm danh bằng nhận diện khuôn mặt.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Android-3DDC84?logo=android&logoColor=white" alt="Android">
  <img src="https://img.shields.io/badge/Language-Java-orange?logo=java" alt="Java">
  <img src="https://img.shields.io/badge/Android%20SDK-23%2B-34A853" alt="Minimum Android SDK 23">
  <img src="https://img.shields.io/badge/Version-2.1.0-5865F2" alt="Version 2.1.0">
</p>

## Giới thiệu

**IrisSample** là ứng dụng Android phục vụ việc quản lý sinh viên, môn học và hoạt động điểm danh. Ứng dụng kết hợp camera, mô hình nhận diện khuôn mặt và cơ sở dữ liệu trên thiết bị để hỗ trợ ghi nhận điểm danh, kiểm tra khuôn mặt trùng khi đăng ký và quản lý thông tin lớp học.

## Chức năng chính

- **Quản lý tài khoản và phân quyền:** đăng nhập, hồ sơ quản trị viên và các vai trò quản trị.
- **Quản lý sinh viên:** thêm, sửa, tìm kiếm và nhập danh sách từ CSV.
- **Quản lý môn học:** theo dõi môn học, lịch học và danh sách sinh viên đăng ký.
- **Điểm danh:** hỗ trợ điểm danh bằng khuôn mặt và chế độ check-in mô phỏng.
- **Đăng ký khuôn mặt:** chụp ảnh, tạo embedding và kiểm tra khuôn mặt trùng lặp.
- **Báo cáo:** xem dữ liệu điểm danh, xuất CSV và gửi báo cáo qua email.
- **Sao lưu và khôi phục:** công cụ backup/restore cơ sở dữ liệu dành cho Super Admin.
- **Bảo vệ tài khoản:** hỗ trợ xác thực sinh trắc học của thiết bị và luồng đặt lại mật khẩu.

## Công nghệ

| Thành phần | Công nghệ |
| --- | --- |
| Nền tảng | Android, Java 17 |
| Giao diện | AndroidX, AppCompat, Material Components |
| Dữ liệu | SQLite và Android Room |
| Nhận diện khuôn mặt | ML Kit Face Detection, TensorFlow Lite / LiteRT |
| Biểu đồ | MPAndroidChart |
| Build | Gradle Wrapper, Android Gradle Plugin |

## Yêu cầu

- Android Studio có hỗ trợ Android Gradle Plugin `9.0.1`.
- JDK 17.
- Android SDK 36.
- Thiết bị hoặc emulator chạy Android 6.0 (API 23) trở lên.

## Bắt đầu

### Mở bằng Android Studio

1. Clone repository và mở thư mục dự án bằng Android Studio.
2. Chờ Gradle Sync hoàn tất và cài đặt các Android SDK được yêu cầu.
3. Chọn cấu hình `app`, kết nối thiết bị Android hoặc khởi động emulator, rồi nhấn **Run**.
4. Cấp quyền camera khi ứng dụng yêu cầu để sử dụng các chức năng chụp và nhận diện khuôn mặt.

### Build APK trên Windows

Mở PowerShell tại thư mục dự án và chạy:

```powershell
.\gradlew.bat assembleDebug
```

APK debug được tạo tại:

```text
app\build\outputs\apk\debug\app-debug.apk
```

## Cấu trúc dự án

```text
app/
├── src/
│   ├── main/
│   │   ├── assets/       # Mô hình và tài nguyên đi kèm
│   │   ├── java/         # Activity, xử lý dữ liệu và nhận diện khuôn mặt
│   │   └── res/          # Giao diện, hình ảnh và tài nguyên Android
│   ├── test/             # Unit tests
│   └── androidTest/      # Instrumented tests
└── schemas/              # Room database schemas
```

## Lưu ý

- Ứng dụng cần quyền camera cho các luồng chụp ảnh và điểm danh bằng khuôn mặt.
- Dữ liệu quản lý và điểm danh được lưu bằng cơ sở dữ liệu trên thiết bị. Hãy sao lưu dữ liệu phù hợp trước khi gỡ ứng dụng hoặc xóa dữ liệu ứng dụng.
- Không đưa thông tin xác thực, khóa ký ứng dụng hoặc dữ liệu cá nhân thật vào commit hay bản build chia sẻ công khai.

## Kiểm thử

Chạy unit tests:

```powershell
.\gradlew.bat test
```

Chạy Android instrumented tests trên thiết bị/emulator:

```powershell
.\gradlew.bat connectedAndroidTest
```
