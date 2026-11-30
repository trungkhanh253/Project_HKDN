# Bộ Test Case — Task 2 (STT 23: Tài liệu API và Test)

- **Phạm vi:** Nhóm 1 (Server / Android) tích hợp Face Service (Nhóm 3) và đồng bộ dữ liệu.
- **Thông số chuẩn:**
  - Face Service: `GET /health`, `POST /v1/embeddings?detector=retinaface|scrfd&include_192=true`, header `X-API-Key`.
  - Ngưỡng so khớp cosine mặc định: `0.40` (vector chuẩn ArcFace `512-d`, không so sánh chéo với vector `192-d`).
  - Mã lỗi chuẩn: `400`, `401`, `404`, `413`, `422`, `502`, `503`, `504`.
- **Nguyên tắc dữ liệu ảnh test:** Chỉ dùng ảnh của người đã có sự đồng ý; không commit ảnh cá nhân lên Git.

---

## Luồng 1: Đăng ký sinh viên & cập nhật ảnh/vector

| Mã TC | Tên kịch bản | Tiền điều kiện / Đầu vào | Bước thực hiện | Kết quả mong đợi |
|---|---|---|---|---|
| `REG-01` | Đăng ký hợp lệ + trích vector | Có token hợp lệ; ảnh khuôn mặt rõ, hợp lệ, **có sự đồng ý**; thông tin sinh viên hợp lệ | Tạo hồ sơ sinh viên và tải ảnh lên endpoint đăng ký/ảnh | Lưu thành công (`200`/`201`), trích xuất vector hợp lệ, đồng nhất dữ liệu |
| `REG-02` | Ảnh hỏng / không có mặt / nhiều mặt | File rỗng/hỏng, ảnh phong cảnh không có mặt, hoặc ảnh có nhiều khuôn mặt | Gửi ảnh không hợp lệ lên API đăng ký/cập nhật ảnh | Trả lỗi `400` hoặc `422`, không tạo/ghi đè hồ sơ lỗi |
| `REG-03` | Trùng dữ liệu | Sinh viên / mã định danh đã tồn tại theo quy tắc hệ thống | Gửi đăng ký trùng mã/dữ liệu | Từ chối hợp lệ (`400`/`409`), giữ nguyên dữ liệu cũ |
| `REG-04` | Cập nhật ảnh & vector | Hồ sơ đã tồn tại; ảnh mới hợp lệ (**có sự đồng ý**) | Gửi cập nhật ảnh mới cho sinh viên | Vector được cập nhật theo ảnh mới, dữ liệu đồng nhất |
| `REG-05` | Lỗi giữa chừng (DB / Face Service) | Face Service lỗi/timeout/sai `X-API-Key` hoặc lỗi lưu DB | Thực hiện đăng ký/cập nhật ảnh khi service phụ thuộc lỗi | Trả lỗi rõ ràng (`401`/`422`/`500`/`502`/`503`/`504`), **không để bản ghi/vector dang dở** |

---

## Luồng 2: Matching

| Mã TC | Tên kịch bản | Tiền điều kiện / Đầu vào | Bước thực hiện | Kết quả mong đợi |
|---|---|---|---|---|
| `MAT-01` | Khớp đúng người (`>= 0.40`) | Mẫu vector đã có; ảnh/vector đầu vào cùng người, `similarity >= 0.40` | Chạy đối khớp với ngưỡng mặc định `0.40` | Trả kết quả khớp (`match = true` / `1`), kèm điểm tương đồng |
| `MAT-02` | Không khớp (`< 0.40`) | Ảnh/vector khác người hoặc `similarity < 0.40` | Chạy đối khớp với ngưỡng `0.40` | Trả kết quả không khớp (`match = false` / `0`), không nhận diện nhầm |
| `MAT-03` | Thiếu vector / hết hạn | Bản ghi chưa có vector hoặc dữ liệu vector tạm hết hạn | Gọi đối khớp trên bản ghi thiếu vector | Báo lỗi/không khớp an toàn (`404`/`422`), không crash service |
| `MAT-04` | Kiểm soát ngưỡng & phân quyền | Thiếu token / sai role hoặc tham số ngưỡng không hợp lệ | Gọi API thiếu quyền hoặc truyền ngưỡng sai kiểu/khoảng | Chặn truy cập (`401`/`403`) hoặc trả lỗi tham số (`400`/`422`) |

---

## Luồng 3: Điểm danh

| Mã TC | Tên kịch bản | Tiền điều kiện / Đầu vào | Bước thực hiện | Kết quả mong đợi |
|---|---|---|---|---|
| `ATT-01` | Điểm danh hợp lệ bằng ảnh | Phiên điểm danh đang mở, đúng môn & quyền, ảnh khớp `>= 0.40` (**có đồng ý**) | Gửi yêu cầu điểm danh hợp lệ | Ghi nhận điểm danh thành công, trả về thông tin bản ghi |
| `ATT-02` | Sai người / không khớp | Ảnh không khớp sinh viên/đối tượng hoặc `similarity < 0.40` | Gửi yêu cầu điểm danh với ảnh không khớp | Từ chối điểm danh (`400`/`403`/`422`), không lưu bản ghi điểm danh |
| `ATT-03` | Gửi trùng (`UUID` / idempotency) | Cùng một `Idempotency-Key` / `UUID` / request định danh | Gửi lặp lại 2 lần liên tiếp cùng payload/key | Không tạo 2 bản ghi điểm danh trùng, phản hồi nhất quán |
| `ATT-04` | Sai môn / sai quyền / phiên đóng | Điểm danh sai môn học, phiên đã đóng hoặc thiếu quyền | Gửi yêu cầu điểm danh ngoài phạm vi hợp lệ | Từ chối (`400`/`401`/`403`/`404`), không lưu điểm danh |
| `ATT-05` | Face Service lỗi hoặc timeout | Face Service tắt, timeout, sai `X-API-Key` hoặc trả `5xx` | Gửi điểm danh khi Face Service gặp sự cố | Báo lỗi rõ ràng (`401`/`502`/`503`/`504`), **tuyệt đối không lưu điểm danh** |

---

## Luồng 4: Đồng bộ (Sync)

| Mã TC | Tên kịch bản | Tiền điều kiện / Đầu vào | Bước thực hiện | Kết quả mong đợi |
|---|---|---|---|---|
| `SYN-01` | Đồng bộ hai chiều thành công | Có dữ liệu thay đổi ở cả hai phía (Push & Pull) hợp lệ | Thực hiện `sync/push` rồi `sync/pull` | Hai bên đồng bộ trạng thái và cập nhật mốc `seq` đúng |
| `SYN-02` | Retry & xử lý xung đột (`conflict`) | Mạng/kết nối gián đoạn rồi retry, hoặc cùng bản ghi sửa đồng thời | Gửi lại request / đồng bộ bản ghi có xung đột | Retry an toàn không hỏng dữ liệu; conflict xử lý đúng contract |
| `SYN-03` | Bản ghi cũ `192-d` & vector `512-d` | Có bản ghi vector `192-d` cũ và vector ArcFace `512-d` | Kiểm tra xử lý/đồng bộ vector 2 kích thước | Không so sánh chéo 192 với 512; xử lý/nâng cấp vector 512 đúng quy tắc |