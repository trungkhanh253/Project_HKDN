<<<<<<< HEAD
# API CONTRACT: FACE SERVICE (NHÓM 1 <-> NHÓM 3)
*Phụ trách: Đỗ Thị Thanh Thủy (Thành viên 2 - Face Service)*
*Bàn giao cho: TV3 (Đăng ký), TV4 (Matching), TV5 (Điểm danh)*
=======
# API CONTRACT: FACE SERVICE – MODEL MBF & R50 (NHÓM 1 <-> NHÓM 3)

* **Phụ trách:** Đỗ Thị Thanh Thủy (TV2 – Face Service Client)
* **Bàn giao cho:** TV1 (Schema/Migration), TV3 (Đăng ký & chống trùng), TV4 (Face Matching), TV5 (API điểm danh), TV6 (Đồng bộ Server), TV8 (Deploy & Docker)
* **Phiên bản:** v2.0 – Hỗ trợ đa model (`mbf` / `r50`) và vector `512` / `192`
* **Ngày cập nhật:** 05/12/2026
>>>>>>> origin/dtk

---

## 1. Mục tiêu
<<<<<<< HEAD
Thống nhất chuẩn giao tiếp giữa Backend Server (Nhóm 1) và Dịch vụ Nhận diện khuôn mặt (Face Service - Nhóm 3) để trích xuất vector đặc trưng 512 chiều phục vụ nhận diện và điểm danh online.

---

## 2. Thông số kỹ thuật chung
* **Base URL:** `http://<face_service_host>:<port>` (Cấu hình qua biến môi trường `FACE_SERVICE_URL`).
* **Model:** ArcFace / InsightFace (ResNet/AntelopeV2).
* **Kích thước vector đặc trưng:** **512 số float** (Chuẩn hóa $L_2$ norm = 1.0).
* **Ngưỡng so khớp (Matching Threshold):** **Cosine Similarity $\ge 0.60$** (hoặc Cosine Distance $\le 0.40$).
* **Thời gian timeout:** 5.0 giây (Quá thời gian sẽ coi là gián đoạn dịch vụ).

---

## 3. Chi tiết API Endpoint

### `POST /v1/embeddings`
Trích xuất vector 512 chiều từ file ảnh khuôn mặt.

#### Request (Gửi đi từ Server Nhóm 1):
* **Content-Type:** `multipart/form-data`
* **Body:**
  * `file`: File nhị phân của ảnh (chấp nhận `.jpg`, `.jpeg`, `.png`, tối đa 5MB).

#### Response thành công (`200 OK`):
```json
{
  "status": "success",
  "model": "insightface_512",
  "dimension": 512,
  "embedding": [
    0.0241,
    -0.0812,
    0.0153,
    "..."
  ]
}
```

#### Response lỗi (Error Codes):
| HTTP Status | Mã lỗi (`code`) | Mô tả | Xử lý phía Server Nhóm 1 |
|---|---|---|---|
| `400 Bad Request` | `INVALID_IMAGE` | File không phải ảnh hợp lệ hoặc bị hỏng | Báo lỗi ảnh không hợp lệ |
| `422 Unprocessable` | `NO_FACE` | Không tìm thấy khuôn mặt trong ảnh | Báo người dùng chụp lại rõ mặt |
| `422 Unprocessable` | `MULTIPLE_FACES` | Phát hiện > 1 khuôn mặt | Báo người dùng chỉ chụp 1 người |
| `503 Service Unavailable` | `SERVICE_BUSY` | Face Service quá tải | Báo lỗi hệ thống bận |

Ví dụ payload lỗi:
```json
{
  "error": {
    "code": "NO_FACE",
    "message": "Không tìm thấy khuôn mặt nào trong ảnh gửi lên."
  }
}
```

---

## 4. Hướng dẫn sử dụng `FaceServiceClient` cho TV3, TV4, TV5

Đã hoàn thiện module `FaceServiceClient` tại:
`server/app/services/face_service_client.py`

### Đã tích hợp sẵn chế độ MOCK (Không cần chờ Nhóm 3):
Khi chưa cấu hình `FACE_SERVICE_URL` hoặc đặt `FACE_SERVICE_MOCK=true`, client sẽ tự động sinh vector giả lập 512 số float chuẩn L2 norm để TV3, TV4, TV5 test chức năng ngay lập tức.

### Cách gọi:
```python
from app.services.face_service_client import get_face_service_client

client = get_face_service_client()

# 1. TV3 (Đăng ký): Gửi ảnh lấy vector 512
embedding_512 = client.extract_embedding(image_bytes)

# 2. TV4 (Matching): So sánh 2 vector 512
is_same_person = client.is_match(embedding_1, embedding_2, threshold=0.60)
similarity_score = client.compute_similarity(embedding_1, embedding_2)
=======
Thống nhất chuẩn giao tiếp giữa Backend Server (Nhóm 1) và Face Service (Nhóm 3) trong giai đoạn nâng cấp sang model **MBF (`w600k_mbf` – 512 chiều)**, đồng thời giữ tương thích với dữ liệu vector **R50 (`w600k_r50` – 512 chiều)** cũ và **MobileFaceNet (192 chiều)** cho luồng Android offline.

---

## 2. Thông số kỹ thuật & Biến môi trường

| Biến môi trường | Mặc định | Mô tả |
|---|---|---|
| `FACE_SERVICE_URL` / `FACE_SERVICE_BASE_URL` | *(Bắt buộc khi chạy thật)* | Địa chỉ Face Service (VD: `http://face-service:8000`) |
| `FACE_SERVICE_EMBEDDINGS_PATH` | `/v1/embeddings` | Đường dẫn endpoint trích xuất vector |
| `FACE_SERVICE_DEFAULT_MODEL` | `mbf` | Model 512-d mặc định (`mbf` hoặc `r50`) |
| `FACE_SERVICE_API_KEY` | `""` | API key gửi qua header `X-API-Key` (nếu service bật bảo vệ) |
| `FACE_SERVICE_TIMEOUT_SECONDS` *(fallback `FACE_SERVICE_TIMEOUT`)* | `15.0` | Timeout (giây) cho mỗi request gọi Face Service |
| `FACE_SERVICE_MATCH_THRESHOLD` | `0.40` | Ngưỡng cosine similarity mặc định |
| `FACE_SERVICE_THRESHOLD_MBF` | `0.40` *(tạm thời)* | Ngưỡng tạm thời cho model `mbf` (cập nhật sau khi Nhóm 3 chốt benchmark MBF) |
| `FACE_SERVICE_THRESHOLD_R50` | `0.40` | Ngưỡng cho model `r50` (theo `Face-service/TASK_5_REPORT.md`) |

> **Quy định MOCK (Bắt buộc):**
> * **KHÔNG dùng MOCK trên môi trường thật.** `FaceServiceClient` mặc định `mock=False`. Nếu chưa cấu hình `FACE_SERVICE_URL` hoặc Face Service không khả dụng, client bắt buộc ném `FaceServiceUnavailableError` thay vì âm thầm tạo vector giả.
> * Chế độ `mock=True` **chỉ được phép dùng trong unit test** bằng cách truyền tường minh `FaceServiceClient(mock=True)`.

---

## 3. Chuẩn định danh Model (Model Identity) & Ngưỡng tạm thời

| Mã model chuẩn (`model`) | Tên file / alias từ Nhóm 3 | Số chiều 512 | Ngưỡng tạm thời | Mục đích |
|---|---|---|---|---|
| `mbf` | `mbf`, `w600k_mbf`, `w600k_mbf.onnx` | `512` (L2-norm) | `0.40` *(tạm thời)* | Model chính cho đăng ký mới và chuyển đổi |
| `r50` | `r50`, `w600k_r50`, `w600k_r50.onnx`, `arcface_r50` | `512` (L2-norm) | `0.40` | Model cũ giữ tương thích trong lúc chuyển đổi DB |

**Quy tắc tương thích bắt buộc (TV1 – TV6):**
1. **Tuyệt đối không so sánh chéo** vector sinh bởi `mbf` với vector sinh bởi `r50`.
2. **Tuyệt đối không gắn nhãn `mbf`** cho vector do `r50` sinh ra (và ngược lại). Client kiểm tra chặt chẽ `response.model == requested_model`; nếu thiếu trường `model` hoặc trả sai model sẽ ném lỗi ngay.
3. **Tuyệt đối không so sánh** vector `192` chiều (MobileFaceNet cho Android offline) với vector `512` chiều (ArcFace `mbf`/`r50` online).

---

## 4. Chi tiết API Endpoint: `POST /v1/embeddings`

### Request (Server Nhóm 1 -> Face Service Nhóm 3)
* **Method & Path:** `POST /v1/embeddings?model=<mbf|r50>&include_192=<true|false>`
  * `model` *(khuyến nghị luôn truyền tường minh)*: `mbf` hoặc `r50`.
  * `include_192`: `true` (đăng ký / đồng bộ cần đủ 512 + 192) hoặc `false` (điểm danh online chỉ cần 512).
  * `detector` *(tùy chọn)*: `retinaface` hoặc `scrfd`.
* **Headers:**
  * `Content-Type: multipart/form-data`
  * `X-API-Key: <FACE_SERVICE_API_KEY>` *(gửi khi có cấu hình API key)*
* **Body (`multipart/form-data`):**
  * `file`: File ảnh JPEG hoặc PNG (tối đa 10MB phía Face Service, 5MB phía Server).

### Response thành công (`200 OK`)
```json
{
  "model": "mbf",
  "dim": 512,
  "embedding": [0.0241, -0.0812, 0.0153],
  "dim_192": 192,
  "embedding_192": [0.112, 0.008, -0.031],
  "detector": "retinaface",
  "face": {
    "bbox": [120.0, 85.0, 230.0, 260.0],
    "landmarks": [[145.0, 120.0], [195.0, 120.0], [170.0, 155.0], [150.0, 195.0], [190.0, 195.0]],
    "det_score": 0.998,
    "face_count": 1,
    "rotation_applied": 0,
    "roll_degrees": 1.2
  }
}
```
*(Khi `include_192=false`, `dim_192` và `embedding_192` có thể là `null` hoặc không có trong JSON).*

### Quy ước xử lý lỗi (Error Contract)
Face Service (FastAPI) có thể trả lỗi theo dạng `{"detail": "..."}` hoặc `{"error": {"code": "...", "message": "..."}}`. `FaceServiceClient` chuẩn hóa cả 2 dạng về các Exception Python sau:

| HTTP Status | Mã / Dấu hiệu lỗi từ Face Service | Exception của `FaceServiceClient` | Ý nghĩa |
|---|---|---|---|
| `400` / `415` / `413` | `INVALID_IMAGE`, ảnh rỗng, ảnh quá lớn, không giải mã được | `InvalidImageFormatError` | File ảnh không hợp lệ hoặc quá dung lượng |
| `401` / `403` | `API key không hợp lệ` / `UNAUTHORIZED` | `FaceServiceAuthError` | Sai hoặc thiếu `X-API-Key` |
| `422` | `MULTIPLE_FACES` hoặc thông báo chứa *"nhiều hơn một khuôn mặt"* / *"multiple faces"* | `MultipleFacesDetectedError` | Ảnh có nhiều hơn 1 khuôn mặt |
| `422` | `NO_FACE` hoặc lỗi detect / align không tìm thấy mặt | `NoFaceDetectedError` | Không phát hiện khuôn mặt hợp lệ trong ảnh |
| `422` / `400` | `INVALID_MODEL` / `MODEL_NOT_SUPPORTED` / thông báo lỗi tham số `model` | `InvalidModelError` | Model không được hỗ trợ hoặc thiếu file model trên service |
| `200` *(sai contract)* | Thiếu trường `model` hoặc `response.model != requested_model` | `FaceServiceModelMismatchError` | Service trả sai model hoặc không khai báo model |
| `200` *(sai contract)* | `len(embedding) != 512`, `len(embedding_192) != 192`, chứa `NaN`/`Inf` | `FaceServiceError` | Dữ liệu vector trả về không hợp lệ |
| `Timeout` | Hết thời gian chờ (`FACE_SERVICE_TIMEOUT_SECONDS`) | `FaceServiceTimeoutError` | Face Service xử lý quá lâu |
| `5xx` / Lỗi mạng | Connection refused, DNS error, thiếu `FACE_SERVICE_URL`, HTTP `500/502/503` | `FaceServiceUnavailableError` | Face Service tạm thời không khả dụng |

---

## 5. Interface dùng chung bàn giao cho TV3 – TV6

Module: `server/app/services/face_service_client.py`

```python
from app.services.face_service_client import (
    DEFAULT_FACE_MODEL,          # "mbf"
    SUPPORTED_MODELS,            # ("mbf", "r50")
    FaceServiceClient,
    FaceServiceError,
    FaceServiceAuthError,
    FaceServiceUnavailableError,
    FaceServiceTimeoutError,
    InvalidImageFormatError,
    InvalidModelError,
    FaceServiceModelMismatchError,
    NoFaceDetectedError,
    MultipleFacesDetectedError,
    get_face_service_client,
)

client = get_face_service_client()

# 1. TV3 (Đăng ký / Đổi ảnh) & TV6 (Sync ảnh offline):
# Lấy cả vector 512 + vector 192 + model identity
res = client.extract_embeddings(
    image_bytes,
    filename="student.jpg",
    model="mbf",          # hoặc None để dùng FACE_SERVICE_DEFAULT_MODEL
    include_192=True,
)
# res = {
#     "model": "mbf",
#     "dim": 512,
#     "embedding": [...512 floats...],
#     "dim_192": 192,
#     "embedding_192": [...192 floats...],
#     "detector": "retinaface",
# }

# 2. TV4 (Face Matching) & TV5 (Điểm danh online):
# Gọi đúng model mà sinh viên đang lưu trong DB (vd: student.face_embedding_512_model)
res_verify = client.extract_embeddings(
    image_bytes,
    filename="checkin.jpg",
    model=student_model,  # "mbf" hoặc "r50"
    include_192=False,
)
threshold = client.get_threshold(res_verify["model"])  # 0.40 tạm thời
is_same = client.is_match(res_verify["embedding"], stored_512, threshold=threshold)

# 3. Tương thích ngược (nếu caller cũ chỉ cần list 512 float):
vec_512 = client.extract_embedding(image_bytes, filename="face.jpg", model="mbf")
>>>>>>> origin/dtk
```

---

<<<<<<< HEAD
## 5. Lưu ý quan trọng về tương thích
* **Vector 192 chiều:** Sinh ra từ MobileFaceNet trên app Android (Nhóm 2) dành riêng cho luồng Offline.
* **Vector 512 chiều:** Sinh ra từ Face Service (Nhóm 3) dành riêng cho luồng Online trên Server.
* **Tuyệt đối không so sánh trực tiếp vector 192 với vector 512!**
=======
## 6. Ghi chú phối hợp Nhóm 3 & TV8 (Blocker hiện tại cần kiểm tra)
* Bản `Face-service/app/main.py` hiện có trong repo (commit `db2bce2`) mới chỉ tải `w600k_r50.onnx`, **chưa có tham số query `model=mbf/r50` và chưa trả trường `model` trong `EmbeddingResponse`**.
* Khi TV8 hoàn thành Task 22 (cập nhật source mới của Nhóm 3 có `model=mbf/r50` và trả `"model": "mbf"|"r50"` trong response), `FaceServiceClient` sẽ chạy khớp 100% ở chế độ strict validation.
>>>>>>> origin/dtk
