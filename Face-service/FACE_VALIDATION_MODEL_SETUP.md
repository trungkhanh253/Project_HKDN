# Thiết lập kiểm tra trên CPU

Các tệp model nằm ngoài Git. Dùng Python 3.11 với môi trường riêng hoặc image Docker. Gói MediaPipe tùy chọn cần OpenCV 4 cho AIZOO. Dockerfile cài các thư viện Linux cho bản có MediaPipe. Không cài nhiều gói cv2 trong cùng môi trường.

```sh
python -m pip install -r requirements.txt
python -m scripts.download_quality_models
python -m scripts.download_quality_models --verify-only
docker build --build-arg WITH_LANDMARKER=1 -t face-service:quality-v2 .
```

Tệp nguồn và SHA256 được ghim trong [models.py](app/validation/models.py). Script không ghi đè file có sẵn. Để chạy scripts/smoke_quality.py, mount models và dataset chỉ đọc. Dịch vụ đầy đủ còn cần detector và model nhận diện cũ. Cấu hình bên dưới dùng đường dẫn trong container.

```dotenv
FACE_LANDMARKER_PATH=/srv/models/quality/landmarker.task
MASK_MODEL_DIR=/srv/models/quality
PORTRAIT_MODEL_DIR=/srv/models/quality
ANTI_SPOOF_PATH=/srv/models/quality/mn3.onnx
PROFILE_CHECKS={"STRICT":["portrait","closed","wink","squint","smile","gaze","open","mask","spoof"],"VERIFICATION":["spoof"],"ENROLLMENT":["closed","mask"]}
ALLOW_VALIDATION_DEBUG=0
ENABLE_LOCAL_SHADOW_CHECK=1
QUALITY_WARNINGS=local_shadow
```

Nếu không cấu hình PROFILE_CHECKS thì bốn profile chia sẻ chính sách cơ bản. REQUIRED_CHECKS là danh sách bắt buộc, phân tách bằng dấu phẩy. Gán những điều kiện bắt buộc của máy chủ vào đây. Kiểm tra ready, validation.loaded và all_checks trước khi nhận yêu cầu. Tắt đường dẫn model khi không sử dụng. Thiếu trọng số bắt buộc không được chấp nhận. Lỗi định dạng manifest, xung đột tên hoặc sai checksum ONNX tùy chỉnh có thể chặn khởi động.

## Manifest ONNX tùy chỉnh

CLASSIFIER_MANIFEST trỏ tới tệp JSON. Ví dụ cấu trúc cho model kính râm được cấp phép riêng, đầu vào là khuôn mặt đã căn chỉnh và resize, đầu ra là một xác suất rủi ro. Thay SHA256 và ngưỡng bằng giá trị đã kiểm chứng.

```json
{"glasses":{"file":"glasses.onnx","sha256":"REPLACE_WITH_REAL_DIGEST","low":0.2,"high":0.8,"size":[112,112],"color":"RGB","mean":[0,0,0],"scale":[255,255,255]}}
```

size theo chiều rộng rồi chiều cao. Tensor NCHW float32, giá trị từng kênh bằng (pixel - mean) / scale. Hỗ trợ RGB và BGR. Đầu ra nhiều lớp, embedding và logit cần adapter riêng. Không gắn model bất kỳ vào tên khác.

## Nguồn và quyền sử dụng

- [Google Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) cung cấp hệ số biểu cảm. Không phân phối lại gói .task cùng source.
- [AIZOO FaceMaskDetection](https://github.com/AIZOOTech/FaceMaskDetection) có giấy phép MIT trong kho nguồn. Dùng bản Caffe với OpenCV 4.
- [Open Model Zoo anti-spoof-mn3](https://docs.openvino.ai/2023.3/omz_models_model_anti_spoof_mn3.html) dùng model ONNX từ [manifest gốc](https://github.com/openvinotoolkit/open_model_zoo/blob/master/models/public/anti-spoof-mn3/model.yml). Đã đối chiếu SHA384 gốc và ghim SHA256 cục bộ.

Chỉ thực hiện thử nghiệm cục bộ. Chưa xác nhận đầy đủ quyền thương mại hoặc tái phân phối từng bộ trọng số và dữ liệu huấn luyện. Không tự động đưa trọng số vào image hoặc kho Git.

## Sàng lọc ảnh mô phỏng

Chạy lại `python -m scripts.download_quality_models` để tải hai encoder ONNX và tokenizer từ [CLIP ViT-B/32 bản ONNX](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/6b7c523703ae26e39be4b03774966f8571c7f523). Script đối chiếu SHA256 và giữ nguyên tệp đã có. Encoder văn bản chỉ chạy khi khởi động, không gửi ảnh lên mạng. Đọc [giới hạn của model gốc](https://huggingface.co/openai/clip-vit-base-patch32) trước khi sử dụng.

Bộ lọc lấy vùng vuông cạnh 1,8 lần cạnh dài khung mặt và giới hạn trong ảnh. Điểm = 0,5 + (cosine lớn nhất nhóm mô phỏng − cosine lớn nhất nhóm chân dung) / 4. PORTRAIT_REVIEW_LOW và PORTRAIT_REVIEW_HIGH đặt ngưỡng chuyển kiểm tra thủ công. Không dùng điểm này để suy ra loài, danh tính hoặc xác nhận liveness. Không có bộ phân loại chuyên biệt cho từng loại mô phỏng. Vẫn có thể bỏ sót ảnh giả và chuyển nhầm ảnh thật sang kiểm tra thủ công.
