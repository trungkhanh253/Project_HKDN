# Mã kiểm tra chất lượng

Ngưỡng ở đây dùng mặc định của Settings hoặc cấu hình model thử nghiệm. GET all_checks phản ánh cấu hình tại thời điểm chạy. Tên mã trong cột thứ hai là mã lỗi khi vi phạm. Với các bước xử lý tệp và cấu trúc, PASS nghĩa là hoàn tất bước tương ứng.

| Kiểm tra | Mã lỗi | Ngưỡng đạt | Đơn vị | Xử lý | Gợi ý |
|---|---|---|---|---|---|
|portrait|PORTRAIT_REVIEW|< 0,504 đạt, từ 0,507 cần xem lại, ở giữa INCONCLUSIVE|điểm tương đối|REVIEW|Chụp trực tiếp hoặc xác minh thủ công.|
|file|MISSING_FILE|PASS|—|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|upload|IMAGE_TOO_LARGE|<= 10|MiB|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|decode|INVALID_IMAGE|PASS|—|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|pixels|IMAGE_TOO_LARGE|<= 25000000|px|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|frames|MULTI_FRAME_IMAGE|= 1|—|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|format|UNSUPPORTED_FORMAT|JPEG, PNG, WEBP, BMP|—|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|type|INVALID_FILE_TYPE|PASS|—|RETAKE|Gửi một ảnh JPEG hoặc PNG hợp lệ trong giới hạn kích thước.|
|color|GRAYSCALE_IMAGE|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|opaque|TRANSPARENT_IMAGE|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|detection|NO_FACE|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|count|MULTIPLE_FACES|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|bbox|INVALID_FACE_BBOX|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|landmarks|INVALID_LANDMARKS|PASS|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|alignment|ALIGNMENT_FAILED|112x112|—|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|face_min_side|FACE_TOO_SMALL|>= 64 px|px|RETAKE|Đưa camera gần hơn hoặc tăng độ phân giải.|
|eye_distance|FACE_TOO_SMALL|>= 20.0 px|px|RETAKE|Đưa camera gần hơn hoặc tăng độ phân giải.|
|det_score|LOW_DET_SCORE|>= 0.6|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|roll|POSE_ROLL|∣roll∣ <= 45.0°|deg|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|yaw|POSE_YAW|∣yaw∣ <= 30.0°|deg (ước tính)|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|pitch|POSE_PITCH|0.3 <= pitch <= 0.72|ratio|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|blur|BLURRY|>= 100 (Laplacian var)|Laplacian variance|RETAKE|Giữ máy ổn định, lấy nét vào mắt và dùng ảnh gốc.|
|brightness|BAD_BRIGHTNESS|40 <= brightness <= 220|gray|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|edge|FACE_CROPPED|>= 0.01|ratio|RETAKE|Lùi lại và đặt toàn bộ khuôn mặt ở giữa khung.|
|min_area|FACE_TOO_SMALL|>= 0.03|ratio|RETAKE|Đưa camera gần hơn hoặc tăng độ phân giải.|
|max_area|FACE_TOO_CLOSE|<= 0.85|ratio|RETAKE|Lùi lại và đặt toàn bộ khuôn mặt ở giữa khung.|
|offset|FACE_OFF_CENTER|<= 0.25|ratio|RETAKE|Lùi lại và đặt toàn bộ khuôn mặt ở giữa khung.|
|light_delta|UNEVEN_LIGHTING|<= 50.0|gray|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|resolution|LOW_RESOLUTION|>= 160|px|RETAKE|Đưa camera gần hơn hoặc tăng độ phân giải.|
|aspect|INVALID_ASPECT_RATIO|<= 3|ratio|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|contrast|LOW_CONTRAST|>= 16|gray std|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|shadow|UNDEREXPOSED_FACE|<= 0.25|ratio|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|highlight|OVEREXPOSED_FACE|<= 0.18|ratio|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|backlight|BACKLIGHT|<= 70|gray|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|noise|HIGH_NOISE|<= 12|gray|RETAKE|Giữ máy ổn định, lấy nét vào mắt và dùng ảnh gốc.|
|blocking|COMPRESSION_ARTIFACTS|<= 10|gray|RETAKE|Giữ máy ổn định, lấy nét vào mắt và dùng ảnh gốc.|
|local_shadow|FACE_SHADOW|<= 95|gray|RETAKE|Dùng ánh sáng dịu từ phía trước và tránh nguồn sáng phía sau.|
|color_cast|COLOR_CAST|<= 100|channel delta|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|focus|OUT_OF_FOCUS|>= 120|Tenengrad|RETAKE|Giữ máy ổn định, lấy nét vào mắt và dùng ảnh gốc.|
|closed|EYES_CLOSED|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|wink|ONE_EYE_CLOSED|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|squint|EYES_SQUINTING|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|open|MOUTH_OPEN|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|smile|EXTREME_SMILE|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|gaze|GAZE_OFF_CAMERA|<0.35, lỗi ≥0.70|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|mask|MASK_DETECTED|<0.20, lỗi ≥0.80|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|glasses|SUNGLASSES_DETECTED|Theo manifest|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|eyes|EYES_OCCLUDED|Theo manifest|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|nose|NOSE_OCCLUDED|Theo manifest|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|mouth|MOUTH_OCCLUDED|Theo manifest|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|occlusion|FACE_OCCLUDED|Theo manifest|score|RETAKE|Bỏ vật che để lộ cả mắt, mũi và miệng.|
|expression|EXTREME_EXPRESSION|Theo manifest|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|makeup|HEAVY_MAKEUP|Theo manifest|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|paint|FACE_PAINT|Theo manifest|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|spoof|SPOOF_DETECTED|<0.425, lỗi ≥0.85|score|REJECT|Chuyển sang xác minh trực tiếp.|
|manipulation|FACE_MANIPULATED|Theo manifest|score|REJECT|Chuyển sang xác minh trực tiếp.|
|synthetic|SYNTHETIC_FACE|Theo manifest|score|REJECT|Chuyển sang xác minh trực tiếp.|
|liveness|LIVENESS_FAILED|Theo manifest|score|REJECT|Chuyển sang xác minh trực tiếp.|
|artificial|ARTIFICIAL_FACE|Theo manifest|score|REJECT|Chuyển sang xác minh trực tiếp.|
|prosthetic|PROSTHETIC_DETECTED|Theo manifest|score|REJECT|Chuyển sang xác minh trực tiếp.|
|fiqa|LOW_FACE_QUALITY|Theo manifest|score|RETAKE|Chụp một người, nhìn thẳng, mở mắt và giữ nét mặt tự nhiên.|
|active|LIVENESS_REQUIRED|PASS|—|LIVENESS_REQUIRED|Thực hiện thử thách theo hướng dẫn.|

## Mã chi tiết trong errors

- `TOO_DARK` — Ảnh quá tối.
- `TOO_BRIGHT` — Ảnh quá sáng.
- `POSE_PITCH_UP` — Mặt có thể ngửa quá mức.
- `POSE_PITCH_DOWN` — Mặt có thể cúi quá mức.
- `FACE_TOO_FAR` — Khuôn mặt quá xa.
- `FACE_NEAR_EDGE` — Mặt quá sát mép.
- `EYE_DISTANCE_TOO_SMALL` — Khoảng cách mắt quá nhỏ.
- `LIVENESS_REQUIRED` — Cần thực hiện thử thách nhiều khung hình.
- `INVALID_POSE` — Không xác định được tư thế.
- `NOT_FRONTAL` — Mặt chưa trực diện.

Mã cha trong code và reasons vẫn giữ tương thích. INCONCLUSIVE yêu cầu REVIEW khi chưa đủ dữ liệu. MODEL_UNAVAILABLE và MODEL_ERROR yêu cầu RETRY. Danh sách NOT_SUPPORTED nằm trong [bảng đối chiếu](FACE_VALIDATION_GAP_ANALYSIS.md). Các mã đó không phải kết luận có thể trả về từ ảnh.
