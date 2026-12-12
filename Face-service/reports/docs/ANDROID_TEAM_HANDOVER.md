# TÀI LIỆU BÀN GIAO CHO ANDROID TEAM (PART A) – MBF 512D

**Ngày lập:** 2026-12-03  
**Đối tượng:** Android Team – Part A (`IrisSample-Android-Team2-main`)  
**Liên kết tổng quan:** [PHASE_C_CROSS_TEAM_HANDOVER.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/PHASE_C_CROSS_TEAM_HANDOVER.md)

---

## 1. Mục tiêu và Phân định Hai Chế độ Trên Android

1. **Local Mode (On-device):** Android tự phát hiện khuôn mặt, alignment 5 landmarks `112×112`, tiền xử lý và chạy `w600k_mbf.onnx` trực tiếp trên thiết bị để trích xuất embedding 512D. **Android không gọi trực tiếp Face-service trong Local Mode.**
2. **Server Mode:** Android **chỉ chụp/gửi ảnh** lên Backend Server (`IrisSample-Android-Team2-main/backend/server`). Backend sẽ gọi `Face-service` (`POST /v1/embeddings?model=mbf`) để trích xuất embedding MBF 512D.
3. **Offline/Sync 192D cũ:** Tiếp tục duy trì độc lập cho đến khi có kế hoạch chuyển đổi chính thức; tuyệt đối không ghi đè dữ liệu 192D (`768 bytes`) trong Room DB.

---

## 2. Thông Số Model Artifact Đã Xác Minh (`w600k_mbf.onnx`)

Xác minh trực tiếp từ `models/w600k_mbf.onnx` trên `Face-service` (`app/engine/mbf.py` và báo cáo B1):

| Thông số | Giá trị thực tế đã xác minh |
|---|---|
| **Nguồn chính thức** | InsightFace Model Zoo (`buffalo_s.zip`) |
| **SHA-256 Archive (`buffalo_s.zip`)** | `d85a87f503f691807cd8bb97128bdf7a0660326cd9cd02657127fa978bab8b5e` |
| **File ONNX** | `w600k_mbf.onnx` (`13,616,099` bytes) |
| **SHA-256 File ONNX** | `9cc6e4a75f0e2bf0b1aed94578f144d15175f357bdc05e815e5c4a02b319eb4f` |
| **Input Tensor** | Name: `input.1` \| Shape: `['None', 3, 112, 112]` \| Layout: `NCHW` \| Dtype: `float32` |
| **Output Tensor** | Name: `516` \| Shape: `[1, 512]` \| Dtype: `float32` |
| **Output L2-norm thô** | Chưa chuẩn hóa trong graph (kiểm chứng thực tế ≈ `11.76`) → **bắt buộc L2-normalize** |
| **License** | Non-commercial research purposes only (InsightFace Model Zoo) |

---

## 3. Pipeline Chuẩn Trên Face-service (Để Đối Chiếu Parity Với Android)

`Face-service` tách biệt rõ 3 bước xử lý:

1. **Face Detection (`app/engine/engine.py`):** Dùng `RetinaFaceDetector` (mặc định) hoặc `ScrfdDetector` để tìm bounding box và **5 điểm landmark**; từ chối nếu ảnh có `0` mặt hoặc `>= 2` mặt.
2. **Face Alignment (`app/engine/align.py`):** Không crop bbox hình chữ nhật. Sử dụng **Umeyama similarity transform** đưa 5 landmarks (`mắt trái`, `mắt phải`, `mũi`, `khóe miệng trái`, `khóe miệng phải`) về ma trận `ARCFACE_TEMPLATE` kích thước `112×112`:
   ```text
   [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
    [41.5493, 92.3655], [70.7299, 92.2041]]
   ```
3. **Preprocessing & Recognition (`app/engine/mbf.py`):**
   - Ảnh đầu vào `112×112`, thứ tự kênh màu **RGB** (từ BGR đảo `swapRB=True`).
   - Chuẩn hóa pixel: `(pixel - 127.5) / 127.5` (dải `[-1.0, 1.0]`).
   - Tensor layout: `NCHW` `(1, 3, 112, 112)`, `float32`.
   - Kiểm tra output đủ `512` phần tử hữu hạn (không `NaN`/`Inf`).
   - **L2 normalization:** `v / max(||v||_2, 1e-12)`.
   - **Cosine similarity:** Tích vô hướng của hai vector đã chuẩn hóa L2, nằm trong `[-1.0, 1.0]`.

### Lưu ý phân biệt với R50 và MobileFaceNet 192D
- **MobileFaceNet 192D (`app/engine/mobilefacenet.py`):** dùng `(pixel - 127.5) / 128.0`, layout `NHWC` `(1, 112, 112, 3)`, ra `192D`. **Không dùng nhầm công thức `/ 128.0` hay `NHWC` cho `w600k_mbf.onnx`.**
- **R50 512D (`app/engine/arcface.py`):** dùng cùng preprocessing `(x - 127.5) / 127.5` `NCHW` RGB như MBF, nhưng khác không gian đặc trưng → **tuyệt đối không so khớp chéo**.

---

## 4. Kiểm Thử Parity Cần Phối Hợp Ở Phase C

Hiện tại **chưa thể khẳng định** Android MBF và Face-service MBF cho embedding khớp nhau (`NOT TESTED`). Ở Phase C, hai nhóm cần phối hợp test parity:
1. Dùng **cùng tập ảnh đầu vào** (chỉ 1 khuôn mặt rõ nét).
2. Chạy cả 2 mức:
   - Mức 1: Đưa cùng ảnh `112×112` đã align vào model MBF trên cả Android và Face-service để kiểm tra sai số preprocessing + runtime.
   - Mức 2: Đưa cùng ảnh gốc qua full pipeline (detector + 5-landmark alignment + MBF) của Android và Face-service.
3. Đo `cosine_similarity(emb_android, emb_faceservice)` và xác định ngưỡng sai số chấp nhận được bằng thực nghiệm.

---

## 5. Các Vấn Đề Android Team Cần Xác Nhận & Phạm Vi Không Thuộc Face-service

### Android Team cần xác nhận:
1. File model `w600k_mbf.onnx` trên Android có đúng SHA-256 `9cc6e4a75f0e2bf0b1aed94578f144d15175f357bdc05e815e5c4a02b319eb4f` không?
2. Android Local Mode đã dùng **5-landmark Umeyama alignment** theo `ARCFACE_TEMPLATE` thay vì crop bbox chữ nhật chưa?
3. Room DB trên Android lưu vector 512D tách biệt thế nào với cột 192D cũ và có lưu `model identity` không?

### Những phần Face-service KHÔNG chịu trách nhiệm:
- Cài đặt ONNX Runtime / alignment / Room DB migration trên thiết bị Android.
- Quy định threshold production cho MBF (giá trị `0.40` hiện tại chỉ là tạm thời, chờ team benchmark).
- Quản lý đồng bộ embedding 512D hoặc xử lý PostgreSQL phía Backend Server.
