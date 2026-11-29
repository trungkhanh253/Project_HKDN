# API CONTRACT: FACE SERVICE (NHÓM 1 <-> NHÓM 3)
*Phụ trách: Đỗ Thị Thanh Thủy (Thành viên 2 - Face Service)*
*Bàn giao cho: TV3 (Đăng ký), TV4 (Matching), TV5 (Điểm danh)*

---

## 1. Mục tiêu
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
```

---

## 5. Lưu ý quan trọng về tương thích
* **Vector 192 chiều:** Sinh ra từ MobileFaceNet trên app Android (Nhóm 2) dành riêng cho luồng Offline.
* **Vector 512 chiều:** Sinh ra từ Face Service (Nhóm 3) dành riêng cho luồng Online trên Server.
* **Tuyệt đối không so sánh trực tiếp vector 192 với vector 512!**
