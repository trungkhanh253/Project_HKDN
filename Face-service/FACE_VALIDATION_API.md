## Cách đọc kết quả trên cấu hình cổng 8000

Với QUALITY_RETAKE_FIRST=1, nếu ảnh không đạt kiểm tra cơ bản, máy chủ yêu cầu chụp lại và bỏ qua các classifier phụ thuộc chất lượng đầu vào. Giới hạn nghiêng đầu là 12°, quay ngang ước tính là 20°. Kiểm tra mờ dùng thêm tỷ lệ năng lượng đạo hàm trên vùng mắt và giữa mặt, ngưỡng thử nghiệm 0,022.

Khi MediaPipe đo được điểm nheo mắt, cười hoặc hướng nhìn từ 0,35 đến dưới 0,70, detailed=true hiển thị WARNING. Từ 0,70 trở lên vẫn là lỗi. Nếu không đo được hoặc chưa đủ bằng chứng chống giả mạo, kết quả vẫn cần kiểm tra thêm. Khi cả hai bộ lọc chân dung và khẩu trang cùng báo lỗi và mô tả hóa trang phù hợp hơn mô tả chân dung hoặc khẩu trang, API trả FACE_COVER_OR_PAINT. Đây là tín hiệu kết hợp, chưa kiểm định trên tập hóa trang độc lập.

# Hợp đồng API v1 cập nhật ngày 18/12/2026

Mở /docs, chọn Authorize khi có API key. Gọi GET /api/v1/faces/quality-config không cần tham số. checks giữ 8 mục cũ. all_checks liệt kê 62 mục, gồm trạng thái, ngưỡng, đơn vị, profile, hướng xử lý và mức độ. ready phản ánh việc nạp đầy đủ các classifier bắt buộc. unsupported chứa các trường hợp chưa có detector riêng.

POST /api/v1/faces/validate nhận multipart file, detailed, debug và return_aligned. Hai API dùng chung chính sách STRICT. Tham số profile cũ bị bỏ qua. Máy chủ gộp REQUIRED_CHECKS, QUALITY_ONLY và STRICT. Cấu hình demo bật 29 mục. ENROLLMENT và VERIFICATION vẫn dùng riêng cho các API nghiệp vụ khác.

```sh
curl -H "X-API-Key: $API_KEY" "http://localhost:8000/api/v1/faces/quality-config"
curl -H "X-API-Key: $API_KEY" -F file=@face.jpg -F detailed=true http://localhost:8000/api/v1/faces/validate
```

### Sàng lọc nội dung ảnh

Phép kiểm tra `portrait` so sánh vùng mặt có thêm bối cảnh với các mô tả chân dung và hình mô phỏng. Với `detailed=true`, xem `metrics.portrait`, `states.portrait` và `errors`. Điểm này không phải xác suất người thật. Từ 0,504 đến dưới 0,507 là INCONCLUSIVE. Từ 0,507 là PORTRAIT_REVIEW. Cả hai đều chặn ACCEPT, trả HTTP 422 và REVIEW khi không có lỗi ưu tiên cao hơn. Kiểm tra reasons nếu mã chính là lỗi khác. Thiếu model bắt buộc trả MODEL_UNAVAILABLE khi đến bước này.

Các trường chính khi ảnh có nhiều vấn đề, lược bớt metrics và states.

```json
{"success":false,"passed":false,"code":"BLURRY","reasons":["BLURRY","BAD_BRIGHTNESS"],"action":"RETAKE","identity_verified":false,"quality_score":null}
```

errors chứa mã cụ thể, legacy_code và suggestion. states có PASS, FAIL, SKIPPED, DISABLED, WARNING, ERROR và INCONCLUSIVE. MODEL_UNAVAILABLE trong errors tương ứng ERROR trong states. skipped_reasons chỉ ra lỗi chặn bước sau. QUALITY_WARNINGS chỉ cho phép hạ mức các phép đo tùy chọn vùng mặt đã bật. Không thể hạ mức kiểm tra giả mạo. VALIDATION_FAIL_FAST=1 dừng ở lỗi đầu tiên. Khi bằng 0, các bước độc lập có thể tiếp tục trên ảnh xử lý được. Lỗi đầu vào, số mặt và hình học không hợp lệ chặn các bước phụ thuộc.

Mức ưu tiên từ cao xuống thấp là REJECT, RETRY, RETAKE, REVIEW, LIVENESS_REQUIRED, ACCEPT. REJECT chỉ dùng khi có tín hiệu vượt ngưỡng của model được cấu hình. Với các classifier, điểm nhỏ hơn low là đạt, từ low đến dưới high cần kiểm tra thêm, từ high là lỗi. Ví dụ chỉ lỗi MODEL_UNAVAILABLE trả 503 RETRY, chỉ INCONCLUSIVE trả 422 REVIEW, chỉ SPOOF_DETECTED trả 422 REJECT.

HTTP 200 khi đạt, 400 khi không giải mã được, 401 khi sai khóa, 413 khi vượt giới hạn, 415 khi định dạng hoặc MIME sai, 422 khi thiếu file hoặc ảnh không đạt và 503 khi model bắt buộc lỗi. Thiếu file giữ detail của FastAPI kèm MISSING_FILE. Chỉ chấp nhận ảnh tĩnh JPEG, PNG, BMP và WebP. Chuyển sang 415 cho định dạng hợp lệ ngoài danh sách hoặc sai đuôi là thay đổi cần lưu ý với client cũ.

Xem [bảng mã](FACE_VALIDATION_ERROR_CODES.md) và [thiết lập model](FACE_VALIDATION_MODEL_SETUP.md).

---

## Ghi chú phiên bản trước

# Kiểm tra chất lượng và chính sách máy chủ

Swagger hiển thị quality-config và validate của v1. Các đường dẫn validation-config, validate v2 và hai đường dẫn liveness vẫn gọi được trực tiếp.

Dùng multipart/form-data, trường file. Gửi X-API-Key khi máy chủ đã cấu hình API_KEY. Đặt ALLOW_VALIDATION_DEBUG=0 để chặn debug và ảnh căn chỉnh ở v1. Giá trị mặc định 1 giữ khả năng tương thích với công cụ kiểm thử cũ. V2 không trả ảnh hay đặc trưng nhận diện.

| Phương thức và đường dẫn | Ý nghĩa |
|---|---|
| GET /api/v1/faces/quality-config | Tám tiêu chí cơ bản và cấu hình nâng cao trong validation |
| GET /api/v1/faces/validation-config | Giới hạn, các chính sách bổ sung và tên model đã nạp |
| POST /api/v1/faces/validate | Chọn detailed=true để thêm action, profile, states và chỉ số nâng cao. Mặc định giữ phản hồi v1 |
| POST /api/v2/faces/validate | Thêm profile QUALITY_ONLY, action và states |
| POST /v1/faces | ENROLLMENT. Có thể bật chặn trùng theo cùng model |
| POST /v1/compare | VERIFICATION. Trường file_a và file_b đều phải đạt khi bật |
| POST /v1/embeddings và /v1/faces/{face_id}/match | VERIFICATION |
| POST /v1/identify | IDENTIFICATION. Xét hai điểm cao nhất trước khi cắt top_k |
| POST /api/v1/faces/liveness/start | Tạo phiên khi có model liveness |
| POST /api/v1/faces/liveness | Gửi session_id và ba trường frames theo thứ tự trả về |

```sh
curl -F "file=@portrait.jpg" http://localhost:8000/api/v1/faces/validate -F "detailed=true"
curl -F "file_a=@a.jpg" -F "file_b=@b.jpg" http://localhost:8000/v1/compare
```

Ví dụ rút gọn khi yêu cầu model hóa trang nhưng chưa nạp trọng số

```json
{"success":false,"code":"MODEL_UNAVAILABLE","action":"RETRY","profile":"QUALITY_ONLY","reasons":["MODEL_UNAVAILABLE"],"states":{"makeup":"ERROR"}}
```

## Chính sách

ENFORCE_QUALITY=1 áp dụng kiểm tra cơ bản trước khi tạo vector. Mặc định tắt để giữ luồng v1. Bật vị trí, ánh sáng hoặc yêu cầu model cũng kích hoạt kiểm tra cơ bản ở các luồng liên quan. REQUIRED_CHECKS là danh sách tên model phân cách bằng dấu phẩy áp dụng toàn cục. PROFILE_CHECKS là JSON cộng thêm theo từng profile, xem .env.example. Không có tham số client để tắt. Việc bật ENFORCE_QUALITY riêng lẻ vẫn cho phép ảnh hóa trang đạt tiêu chí hình học.

VALIDATION_FAIL_FAST=1 trả lỗi đầu và bỏ qua suy luận bổ sung sau lỗi cơ bản. Các phép đo hình học và ảnh tĩnh vẫn được tính chung. Ở chế độ đầy đủ, xem reasons để biết các lỗi đồng thời. action và HTTP theo lỗi đầu. ACCEPT chỉ có nghĩa đạt chất lượng. REVIEW yêu cầu đánh giá bổ sung, RETAKE yêu cầu chụp lại, REJECT chặn ảnh và RETRY báo lỗi mô hình. Các API đối chiếu cũ vẫn dùng match. Không coi HTTP 200 là bằng chứng danh tính.

| HTTP | Mã hoặc tình huống |
|---|---|
| 400, 413 | INVALID_IMAGE, IMAGE_TOO_LARGE. Đọc nhiều nhất giới hạn byte cộng 1, kiểm tra số pixel trước OpenCV bằng Pillow |
| 401, 404 | Sai khóa, không tìm thấy bản ghi hoặc bản ghi hết hạn |
| 409 | DUPLICATE_FACE, AMBIGUOUS_MATCH. Kiểm tra trùng dùng khóa ghi SQLite và ngưỡng cùng model. Khoảng cách hai điểm phải nhỏ hơn MIN_SIMILARITY_MARGIN để báo mơ hồ khi điểm cao nhất đạt ngưỡng |
| 410, 429 | LIVENESS_SESSION_EXPIRED, SESSION_LIMIT |
| 422 | NO_FACE, MULTIPLE_FACES, FACE_TOO_SMALL, LOW_DET_SCORE, POSE_ROLL, POSE_YAW, POSE_PITCH, BLURRY, BAD_BRIGHTNESS, ALIGNMENT_FAILED |
| 422 | FACE_CROPPED, FACE_TOO_CLOSE, FACE_OFF_CENTER, UNEVEN_LIGHTING, INCONCLUSIVE, LIVENESS_FAILED hoặc mã từ bảng CODES trong app/validation/policy.py |
| 503 | MODEL_UNAVAILABLE, MODEL_ERROR, VALIDATION_UNAVAILABLE |
| 500 | Lỗi nội bộ |

## Hợp đồng mô hình phân loại

CLASSIFIER_MANIFEST trỏ tới một tệp JSON cục bộ. Mỗi khóa thuộc CODES, giá trị có file tương đối với MODELS_DIR, sha256, low và high. Chỉ nạp trọng số đáng tin cậy. Sai checksum hoặc cấu hình không hợp lệ dừng khởi tạo. Việc khai báo model chỉ nạp model, cần thêm tên vào REQUIRED_CHECKS hoặc PROFILE_CHECKS để bắt buộc chạy.

Đầu vào duy nhất RGB float32 [1,3,112,112] trong [0,1], đã căn chỉnh. Đầu ra duy nhất là xác suất rủi ro, kể cả liveness, với điểm cao biểu thị nguy cơ giả mạo. Điểm dưới low đạt, từ low đến dưới high chuyển xem xét, từ high trở lên từ chối. Phải hiệu chỉnh từng model trước khi sử dụng. Không nạp trực tiếp model có quy ước khác.

## Phiên thử nghiệm

Dùng một worker. Phiên lưu token ngẫu nhiên, hướng và thời hạn trong bộ nhớ, dùng một lần, mặc định 60 giây và tối đa 256 phiên. Gửi lần lượt ảnh giữa, quay về phía chỉ định theo tọa độ ảnh, rồi trở về giữa. Mỗi ảnh phải qua chính sách VERIFICATION và model liveness. Kiểm tra chuyển động qua độ lệch mũi theo khoảng cách mắt, so hai vector sau với vector đầu. Ngưỡng thử nghiệm 0,15 cần hiệu chỉnh. CHALLENGE_PASSED trả identity_verified=false. Chưa ràng buộc phiên với tài khoản hoặc luồng đăng nhập. Ba ảnh tải lên không chứng minh nguồn camera trực tiếp. Chưa dùng làm điều kiện cấp quyền.

### Thứ tự lỗi và độ lệch tâm

Khi có lỗi, `code` trùng với `reasons[0]`. Trong phản hồi chi tiết, `errors[0].legacy_code` là mã chính, còn `errors[0].code` có thể cụ thể hơn.

Khi bật `QUALITY_RETAKE_FIRST` và tắt `VALIDATION_FAIL_FAST`, nếu bước đo chất lượng chỉ báo `FACE_OFF_CENTER`, API vẫn chạy các kiểm tra khẩu trang và che mặt đã cấu hình. Nếu mô hình xác nhận khẩu trang, `MASK_DETECTED` đứng trước `FACE_OFF_CENTER`. Tín hiệu chưa chắc chắn không đủ để kết luận có khẩu trang.

Nếu có `FACE_OFF_CENTER`, `metrics` trả về độ lệch tâm khung mặt so với tâm ảnh theo chiều rộng (`center_offset_x`, dương sang phải) và chiều cao (`center_offset_y`, dương xuống dưới). Giá trị `offset` là trị tuyệt đối lớn hơn trong hai trục. Chỉ báo lỗi khi `offset` vượt `max_face_center_offset`.
