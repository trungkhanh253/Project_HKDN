# Student Registration & Photo Update API Contract

## 1. Tổng quan

- Project: Project_HKDN – IriTech.
- Phụ trách: TV3.
- Base URL local: `http://localhost:5000/api/v1`
- Authentication: Bearer Token.
- Content-Type: multipart/form-data.

Backend tiếp nhận ảnh sinh viên, kiểm tra tính hợp lệ, gọi Face Service để sinh vector nhận diện và lưu dữ liệu vào PostgreSQL.

## 2. API đăng ký sinh viên

**Endpoint:** POST /students

### Request Body

| Field | Type | Required | Description |
|---|---|---|---|
| student_id | Text | Yes | Mã sinh viên |
| full_name | Text | Yes | Họ tên sinh viên |
| email | Text | No | Email |
| phone | Text | No | Số điện thoại |
| subject_id | Text | Có điều kiện | Mã môn học, bắt buộc đối với ADMIN |
| photo | File | Yes | Ảnh khuôn mặt sinh viên |

### Response

HTTP 201 Created.

Response chứa status, message và thông tin student.

Backend lưu ảnh, vector 192 chiều và vector 512 chiều.

## 3. API cập nhật ảnh sinh viên

**Endpoint:** PUT /students/{student_id}

### Request Body

| Field | Type | Required |
|---|---|---|
| photo | File | Yes |

### Response

HTTP 200 OK.

Backend thực hiện:

- Kiểm tra quyền cập nhật sinh viên.
- Kiểm tra tính hợp lệ của ảnh mới.
- Gọi Face Service để sinh lại hai vector.
- Cập nhật đường dẫn ảnh và hai vector.
- Xóa ảnh cũ sau khi cập nhật thành công.
- Xử lý rollback và dọn dẹp ảnh mới nếu lưu database thất bại.

## 4. Yêu cầu ảnh

- Định dạng JPEG hoặc PNG.
- Dung lượng tối đa 5 MB.
- Kích thước tối đa 20 triệu pixel.
- Ảnh phải chứa một khuôn mặt rõ ràng.
- Client không tự gửi vector 512 hoặc đường dẫn ảnh trong luồng đăng ký bằng ảnh.

## 5. HTTP Status Codes

| HTTP Status | Ý nghĩa |
|---|---|
| 200 | Cập nhật thành công |
| 201 | Đăng ký thành công |
| 400 | File ảnh hoặc request không hợp lệ |
| 401 | Thiếu hoặc sai token |
| 403 | Không có quyền thao tác |
| 404 | Tài nguyên không tồn tại |
| 409 | Trùng mã sinh viên |
| 422 | Dữ liệu hoặc ảnh không đáp ứng yêu cầu nhận diện |
| 500 | Lỗi xử lý nội bộ |
| 503 | Face Service không khả dụng |
| 504 | Face Service xử lý quá thời gian |

Các mã lỗi đã kiểm chứng qua Postman gồm INVALID_PHOTO, STUDENT_CONFLICT, INVALID_FACE_IMAGE, MISSING_TOKEN và FACE_SERVICE_UNAVAILABLE.

## 6. Phân quyền

- SUPER_ADMIN: Có quyền quản lý sinh viên toàn hệ thống.
- ADMIN: Chỉ thao tác trên sinh viên thuộc môn học mình phụ trách.
- Người dùng chưa xác thực không được đăng ký hoặc cập nhật ảnh.
- Không truy cập trực tiếp ảnh sinh viên qua URL công khai.

## 7. Dữ liệu nhận diện

| Trường | Mục đích |
|---|---|
| photo_path | Đường dẫn tương đối của ảnh đã lưu |
| face_embedding | Vector 192 chiều phục vụ nhận diện trên Android |
| face_embedding_512 | Vector 512 chiều phục vụ nhận diện online |

Hai vector được sinh từ ảnh đăng ký hoặc ảnh cập nhật thông qua Face Service.

Không chuyển đổi hoặc so sánh trực tiếp hai loại vector khác số chiều.

## 8. Kết quả kiểm thử

| Test Case | Result |
|---|---|
| Đăng ký bằng ảnh thật | PASS |
| Đăng ký trùng mã sinh viên | PASS |
| File ảnh không hợp lệ | PASS |
| Ảnh không có khuôn mặt | PASS |
| Ảnh có nhiều khuôn mặt | BLOCKED |
| Cập nhật ảnh sinh viên | PASS |
| Face Service mất kết nối | PASS |
| Giả lập lỗi database và dọn dẹp ảnh | PASS |
| Kiểm tra xác thực và phân quyền | PASS |
| Kiểm tra tính nhất quán database và file ảnh | PASS |
| Unit test liên quan | 6/6 PASS |

## 9. Lưu ý tích hợp

Client sử dụng multipart/form-data để gửi ảnh thật. Không cần tự sinh vector trong luồng đăng ký bằng ảnh.

Khi cập nhật ảnh thất bại, client cần hiển thị thông báo lỗi và không tự thay đổi dữ liệu nhận diện đã lưu.

Face Service hiện vẫn chấp nhận ảnh kiểm thử có nhiều khuôn mặt. Vấn đề đang chờ nhóm 3 xử lý và cần kiểm thử lại sau khi được khắc phục.

Kiểm thử rollback database hiện sử dụng mock repository để xác nhận cơ chế rollback và dọn dẹp file, chưa phải kiểm thử transaction PostgreSQL thực tế.