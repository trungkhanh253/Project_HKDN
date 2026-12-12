# TÀI LIỆU BÀN GIAO CHO BACKEND SERVER TEAM (GROUP 1) – FACE-SERVICE API

**Ngày lập:** 2026-12-03  
**Đối tượng:** Backend Server Team (Group 1 – Flask + PostgreSQL/pgvector)  
**Liên kết tổng quan:** [PHASE_C_CROSS_TEAM_HANDOVER.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/PHASE_C_CROSS_TEAM_HANDOVER.md)

---

## 1. Quy tắc Quan trọng Nhất Dành Cho Backend (Server Mode)

> **Cảnh báo:** `Face-service` hiện **vẫn mặc định `model=r50`** để bảo toàn tương thích ngược cho luồng cũ.  
> Cho task nhận diện MBF 512D mới, Backend **BẮT BUỘC phải truyền tường minh `model=mbf`**:
>
> **`POST /v1/embeddings?model=mbf`**
>
> Nếu Backend bỏ trống tham số `model`, `Face-service` không thể tự đoán request thuộc task mới hay cũ và sẽ tiếp tục chạy **R50**.

---

## 2. Đặc Tả API Chính: `POST /v1/embeddings`

Xác minh trực tiếp từ `app/main.py:213-233` và `app/schemas.py:17-25`:

### 2.1. Request Contract
- **Method & Path:** `POST /v1/embeddings`
- **Content-Type:** `multipart/form-data`
- **Multipart Field:** `file` (`UploadFile`, bắt buộc)
- **Header xác thực (`app/main.py:163-167`):** `X-API-Key` (bắt buộc nếu biến môi trường `API_KEY` trên `Face-service` được cấu hình khác rỗng; mặc định `""` không bắt buộc).
- **Query Parameters:**

| Tham số | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `model` | `Optional[str]` | `None` (→ `r50`) | Chọn recognizer 512D: `r50` hoặc `mbf`. Giá trị khác trả **HTTP 422**. |
| `detector` | `Optional[str]` | `None` (→ `retinaface`) | `retinaface` hoặc `scrfd`. |
| `include_192` | `bool` | `True` | `True`: trả thêm vector `192D` từ `mobile_face_net.tflite` (nếu file model tồn tại). |

### 2.2. Ví dụ Request

**Gọi MBF 512D (cho task mới):**
```http
POST /v1/embeddings?model=mbf HTTP/1.1
Host: <FACE_SERVICE_URL>
X-API-Key: <API_KEY_IF_SET>
Content-Type: multipart/form-data

file=@student_face.jpg
```

**Gọi R50 512D (giữ nguyên tương thích cũ – bỏ trống hoặc truyền `model=r50`):**
```http
POST /v1/embeddings HTTP/1.1
# hoặc: POST /v1/embeddings?model=r50
```

### 2.3. Response Schema (`EmbeddingResponse`) & HTTP Errors

```json
{
  "dim": 512,
  "embedding": [0.0123, -0.0456, "... (512 float32)"],
  "face": {
    "bbox": [120.5, 80.2, 310.1, 320.8],
    "landmarks": [[165.1, 150.2], [250.3, 149.8], [208.0, 198.4], [172.0, 250.1], [245.5, 249.6]],
    "det_score": 0.998,
    "face_count": 1,
    "rotation_applied": 0,
    "roll_degrees": -0.45
  },
  "dim_192": 192,
  "embedding_192": [0.0321, "... (192 float32)"],
  "detector": "retinaface",
  "model": "mbf"
}
```
*(Ghi chú: `dim_192` và `embedding_192` sẽ là `null` nếu `include_192=false` hoặc thiếu file `mobile_face_net.tflite` trên server).*

**Các mã lỗi HTTP Backend phải xử lý (`app/main.py:163-205`):**
- `400`: File rỗng hoặc không giải mã được định dạng ảnh.
- `401`: Sai hoặc thiếu `X-API-Key` (khi bật `API_KEY`).
- `413`: Ảnh vượt quá `MAX_UPLOAD_MB` (mặc định `10` MB).
- `422`: Không phát hiện được khuôn mặt, phát hiện $\ge 2$ khuôn mặt (`MultipleFacesError`), lỗi 5 landmarks (`AlignmentError`), hoặc truyền `model` không hợp lệ.

---

## 3. Phân Biệt FaceStore SQLite Và Các Endpoint Khác

- **`FaceStore` (`app/db.py`)** là SQLite nội bộ của `Face-service` (`data/faces.db`), **không phải** PostgreSQL của Backend.
- `GET /health` trả về `{"status": "ok", "dim": 512, "detector": ..., "threshold": cfg.match_threshold, "stored_vectors": store.count()}` — trong đó `threshold` phản ánh `MATCH_THRESHOLD` của **R50**, còn `stored_vectors` là tổng số bản ghi trong SQLite nội bộ của Face-service.
- Các endpoint dùng SQLite nội bộ (`POST /v1/faces`, `GET /v1/faces`, `POST /v1/faces/{id}/match`, `POST /v1/compare`, `POST /v1/identify`) đều mặc định `r50` khi bỏ trống `model` (riêng `GET /v1/faces` trả tất cả nếu không truyền `?model=`), hỗ trợ `model=mbf` và chặn cross-model matching bằng **HTTP 422**.

---

## 4. Model Identity, Dữ Liệu R50 Cũ Và Threshold

### 4.1. Lưu trữ Model Identity phía Backend (PostgreSQL)
- Cùng `512D` nhưng R50 và MBF **khác không gian embedding** → **tuyệt đối không so khớp chéo**.
- Khi Backend lưu embedding MBF từ `POST /v1/embeddings?model=mbf` vào PostgreSQL (`student_faces_512`), Backend phải tự lưu kèm **`model_name`** (`"r50"` | `"mbf"`) hoặc **`model_sha256`** (hoặc phân vùng dữ liệu tương đương).
- *(Lưu ý: Không khẳng định PostgreSQL schema hiện tại của Backend đã hỗ trợ sẵn hay chưa — Group 1 cần tự kiểm tra source/migration của Backend).*

### 4.2. Các phương án xử lý dữ liệu R50 cũ (Group 1 tự quyết định)
1. **Giữ luồng R50 riêng:** Khi sinh viên chỉ có vector `r50` cũ, Backend gọi `POST /v1/embeddings?model=r50` để đối sánh.
2. **Re-enroll / Trích xuất lại MBF từ ảnh gốc:** Dùng ảnh gốc của sinh viên gọi `POST /v1/embeddings?model=mbf` để tạo vector MBF mới.
3. **Chuyển đổi toàn bộ theo kế hoạch migration được phê duyệt.**

### 4.3. Threshold
- **R50 (`MATCH_THRESHOLD`):** `0.40` (đang sử dụng).
- **MBF (`MBF_MATCH_THRESHOLD`):** `0.40` chỉ là **giá trị tạm thời, chưa được benchmark/calibration**. Không tuyên bố ngưỡng này đạt chuẩn production.

---

## 5. Checklist Cập Nhật Phía Backend Cho Phase C

- [ ] Kiểm tra cấu hình URL `Face-service` và header `X-API-Key` trên Backend.
- [ ] Gửi `?model=mbf` cho luồng trích xuất MBF mới; giữ `?model=r50` (hoặc không truyền) cho dữ liệu R50 cũ.
- [ ] Parse và kiểm tra trường `model` trong JSON response của `POST /v1/embeddings`.
- [ ] Xác minh schema PostgreSQL (`student_faces_512`) có lưu `model_name`/`model_sha256` để chặn so khớp chéo và tránh lỗi `503`.
- [ ] Xử lý đầy đủ các HTTP status `400`, `401`, `413`, `422` (đặc biệt trường hợp ảnh nhiều mặt).
