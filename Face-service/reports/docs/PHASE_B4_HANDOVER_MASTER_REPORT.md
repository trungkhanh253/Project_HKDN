# BÁO CÁO TỔNG HỢP BÀN GIAO KỸ THUẬT – PHASE B4 (FACE-SERVICE PART B)

**Ngày lập báo cáo:** 2026-12-03  
**Người lập:** Senior Backend / Computer Vision Engineer  
**Repository:** `F:\Project_HKDN\Project_HKDN\Face-service`  
**Đối tượng nhận bàn giao:** Nhóm Android, Nhóm Backend Server, Mentor / Team Lead  
**Kết luận trạng thái:** **Face-service Part B: Implementation and standalone verification completed, with cross-team integration pending.**

---

## 1. Baseline Git và Nguồn Bằng Chứng

### 1.1. Thông tin Git tại thời điểm audit B4
- **Branch hiện tại:** `fix/multi-face-validation` (`ahead of 'origin/fix/multi-face-validation' by 1 commit`)
- **HEAD commit:** `6737a89ef0d5a1475afeb8ac99d4bc97c4555c7b` (`Merge pull request #19 from NHuyyi/fix/multi-face-validation`)
- **Working tree trước khi tạo tài liệu B4:**
  - Modified: `app/config.py`, `app/db.py`, `app/engine/__init__.py`, `app/engine/engine.py`, `app/main.py`, `app/schemas.py`, `tests/test_api.py`, `tests/test_core.py`
  - Untracked: `app/engine/mbf.py`, `reports/PHASE_B1_MBF_RECOGNIZER_IMPLEMENTATION_REPORT.md`, `reports/PHASE_B1_MBF_RECOGNIZER_REPORT.md`, `reports/PHASE_B2_MULTI_MODEL_FACESTORE_REPORT.md`, `reports/PHASE_B3_READINESS_AUDIT_REPORT.md`, `reports/bao_cao_kiem_thu_tich_hop_face_service_server.md`

### 1.2. Nguồn bằng chứng đã kiểm tra trực tiếp
- **Source code:** `app/config.py`, `app/db.py`, `app/schemas.py`, `app/main.py`, `app/matching.py`, `app/engine/__init__.py`, `app/engine/engine.py`, `app/engine/mbf.py`, `app/engine/arcface.py`, `app/engine/mobilefacenet.py`, `app/engine/align.py`.
- **Test code:** `tests/test_core.py`, `tests/test_api.py`, `tests/conftest.py`.
- **Báo cáo nội bộ:** `reports/PHASE_B1_MBF_RECOGNIZER_IMPLEMENTATION_REPORT.md`, `reports/PHASE_B2_MULTI_MODEL_FACESTORE_REPORT.md`, `reports/PHASE_B3_READINESS_AUDIT_REPORT.md`, `reports/bao_cao_kiem_thu_tich_hop_face_service_server.md`.
- **Kết quả kiểm thử thủ công Swagger (A1–A9):** Do người dùng trực tiếp thực hiện trên Face-service và cung cấp.

---

## 2. Tóm Tắt Nhiệm Vụ Part B và Kiến Trúc Hệ Thống

### 2.1. Mục tiêu Part B
Tích hợp model InsightFace **`w600k_mbf.onnx`** (`buffalo_s`) tạo embedding **512D** vào `Face-service`, đồng thời bảo toàn tuyệt đối các luồng nhận diện đang vận hành:

| Model | File | Dimension | Vai trò trong Face-service | Trạng thái |
|---|---|---:|---|---|
| **ArcFace R50** | `models/w600k_r50.onnx` | 512D | Model cũ, **mặc định** (`r50`), đảm bảo backward compatibility | Hoạt động (mặc định) |
| **ArcFace MBF** | `models/w600k_mbf.onnx` | 512D | Model mới tích hợp (`mbf`) từ `buffalo_s.zip` | Hoạt động (tùy chọn) |
| **MobileFaceNet** | `models/mobile_face_net.tflite` | 192D | Luồng tương thích cũ (`include_192=true` / `extract_both`) | Hoạt động (giữ nguyên) |

### 2.2. Phân định kiến trúc liên nhóm
- **Server Mode:** Android gửi **ảnh** lên Backend → Backend gọi `Face-service` (`POST /v1/embeddings`) để trích xuất embedding → Backend tiếp tục xử lý nghiệp vụ và lưu trữ.
- **Offline / Sync Mode:** Android vẫn duy trì luồng MobileFaceNet 192D hiện tại.
- **Android MBF độc lập:** Nhóm Android đang phát triển MBF 512D độc lập trên thiết bị; `Face-service` cung cấp embedding MBF 512D cho Server Mode và làm chuẩn đối chiếu parity ở Phase C.

---

## 3. Tóm Tắt Triển Khai Kỹ Thuật (Đã Xác Minh Qua Source Code)

### 3.1. Recognizer MBF (`app/engine/mbf.py` & `app/engine/engine.py`)
- **File model:** `models/w600k_mbf.onnx` (`13,616,099` bytes, SHA-256 `9cc6e4a75f0e2bf0b1aed94578f144d15175f357bdc05e815e5c4a02b319eb4f`), giải nén từ `buffalo_s.zip` (`d85a87f503f691807cd8bb97128bdf7a0660326cd9cd02657127fa978bab8b5e`).
- **Session lifecycle:** `FaceEngine.__init__` khởi tạo `self._recognizers = {"r50": self.recognizer}` và nạp sẵn `"mbf"` (`MbfRecognizer`) một lần trên `CPUExecutionProvider`; các request tái sử dụng session thông qua `_init_recognizer()`.
- **Tensor I/O thực tế của `w600k_mbf.onnx`:**
  - Input: `input.1`, shape `['None', 3, 112, 112]`, `float32` (NCHW).
  - Output: `516`, shape `[1, 512]`, `float32` (chưa L2-normalize trong graph).
- **Preprocessing & Postprocessing MBF:** Aligned BGR `112×112` → `swapRB=True` (BGR→RGB) → `(x - 127.5) / 127.5` → NCHW `float32` → ONNX inference → kiểm tra `shape == (512,)` & `np.isfinite` → `l2_normalize` về norm `1.0`.

### 3.2. So sánh Preprocessing giữa 3 Model trong Face-service

| Thuộc tính | ArcFace R50 (`w600k_r50.onnx`) | ArcFace MBF (`w600k_mbf.onnx`) | MobileFaceNet (`mobile_face_net.tflite`) |
|---|---|---|---|
| **Runtime** | ONNX Runtime | ONNX Runtime | TFLite (`ai-edge-litert` / `tflite-runtime`) |
| **Alignment** | 5 landmarks (`ARCFACE_TEMPLATE`, `112×112`) | 5 landmarks (`ARCFACE_TEMPLATE`, `112×112`) | 5 landmarks (`ARCFACE_TEMPLATE`, `112×112`) |
| **Hệ màu** | BGR → RGB (`swapRB=True`) | BGR → RGB (`swapRB=True`) | BGR → RGB (`cvtColor`) |
| **Công thức chuẩn hóa** | `(x - 127.5) / 127.5` | `(x - 127.5) / 127.5` | `(x - 127.5) / 128.0` |
| **Tensor Layout** | NCHW `(1, 3, 112, 112)` | NCHW `(1, 3, 112, 112)` | NHWC `(1, 112, 112, 3)` |
| **Output & Norm** | `(512,)` float32, L2-normalized | `(512,)` float32, L2-normalized | `(192,)` float32, L2-normalized |

### 3.3. Multi-Model FaceStore (`app/db.py`)
- Thêm cột `model TEXT NOT NULL DEFAULT 'r50'` và index `idx_faces_model` qua migration idempotent `_migrate_schema_locked()`.
- Toàn bộ dữ liệu SQLite cũ được gán `model = 'r50'`, bảo toàn nguyên vẹn `id`, `label`, `embedding`, `det_score`, `created_at`.
- Validation chặt chẽ: `normalize_model_name()` chỉ chấp nhận `'r50'` hoặc `'mbf'` (bỏ trống → `'r50'`); `_pack()` / `_unpack()` kiểm tra đúng `512` chiều, `2048` bytes, kiểu số hợp lệ và chặn `NaN`/`Inf`.
- **Phân tách tuyệt đối:** `gallery(model=...)` lọc `WHERE model=?`; `/v1/faces/{face_id}/match` kiểm tra `ref.model != query_model` trước khi trích xuất và trước khi gọi `cosine_similarity` → trả **HTTP 422**.
- **Vì sao không được trộn R50 và MBF:** Dù đều có 512 chiều (`2048 bytes`), R50 và MBF là hai mạng nơ-ron khác nhau, ánh xạ khuôn mặt vào hai không gian vector khác nhau; so khớp chéo cho điểm cosine vô nghĩa.

### 3.4. API Endpoints (`app/main.py` & `app/schemas.py`)

| Method & Path | Tham số chọn model | Mặc định khi bỏ trống | Hành vi nổi bật & Bảo vệ |
|---|---|---|---|
| `GET /health` | *(không)* | — | Trả `status`, `dim=512`, `detector`, `threshold` (R50), `stored_vectors` |
| `POST /v1/embeddings` | Query `model` | `r50` | Trả 512D (`r50` hoặc `mbf`), tùy chọn `include_192=True`; model sai → **422** |
| `POST /v1/faces` | Form `model` | `r50` | Enroll vào SQLite kèm `model`; model sai hoặc ảnh ≠1 mặt → **422** |
| `GET /v1/faces` | Query `model` | `None` (tất cả) | Lọc danh sách theo `r50` hoặc `mbf`; trả kèm trường `model` |
| `POST /v1/faces/{face_id}/match` | Form `model` | `r50` | Khác `ref.model` → **422**; `threshold=None` tự chọn ngưỡng theo model |
| `POST /v1/compare` | Form `model` | `r50` | Trích xuất cả 2 ảnh bằng cùng 1 model; model sai → **422** |
| `POST /v1/identify` | Form `model` | `r50` | Chỉ tìm kiếm 1:N trong `db.gallery(model=...)` |

---

## 4. Tổng Hợp Kết Quả Kiểm Thử (Automated vs Manual)

Cần phân biệt rõ hai nguồn kiểm chứng độc lập:

| Loại kiểm thử | Phạm vi & Phương thức | Người thực hiện | Kết quả |
|---|---|---|---|
| **Automated Regression Suite** | `.\.venv\Scripts\pytest.exe -q` + `py_compile` (Unit + Integration với `TestClient` và real model tests) | Coding Agent (xác nhận ở Phase B3) | **160 passed, 1 warning** (`0 failed`); không chạy E2E |
| **Manual Swagger Testing (A1–A9)** | Kiểm thử thủ công trực tiếp trên Swagger UI của `Face-service` với ảnh thực tế và `faces.db` thực tế | **Người dùng (User-confirmed)** | **13/13 nhóm/ca kiểm thử PASS** (chi tiết tại `MANUAL_SWAGGER_TEST_REPORT.md`) |

---

## 5. Phạm Vi Không Thuộc Part B

- Không thay đổi Backend Server (`IrisSample-Android-Team2-main/backend/server`), PostgreSQL schema hoặc API nghiệp vụ Backend.
- Không thay đổi mã nguồn Android App hoặc Room DB.
- Không hiệu chuẩn benchmark ngưỡng tối ưu cho MBF (`MBF_MATCH_THRESHOLD = 0.40` là giá trị tạm thời).
- Không tạo hoặc chạy E2E test liên hệ thống.
- Không sửa/xóa dữ liệu gốc của `data/faces.db`.

---

## 6. Những Điều Chưa Được Xác Minh & Rủi Ro / Giới Hạn Bắt Buộc

1. **MBF threshold `0.40` chưa được calibration/benchmark:** Hiện chỉ là giá trị tạm thời (`MBF_MATCH_THRESHOLD=0.40`); không được coi là ngưỡng production tối ưu hay tương đương độ chính xác R50.
2. **Chưa xác minh parity Android MBF và Face-service MBF:** Việc cùng trả về 512 chiều chưa chứng minh vector hai nền tảng khớp nhau; cần đối chiếu thực nghiệm ở Phase C.
3. **Chưa kiểm thử E2E thực tế với Backend và Android:** Chưa chạy luồng khép kín Android → Backend Server → Face-service với `model=mbf`.
4. **Quản lý model identity phía Backend:** Nếu Backend lưu cả R50 và MBF (cùng 512D) vào PostgreSQL (`student_faces_512`), Backend bắt buộc lưu kèm `model_name` hoặc `model_sha256` để tránh lỗi `503` và so khớp chéo.
5. **Điều kiện License InsightFace:** Model `w600k_mbf.onnx` thuộc InsightFace Model Zoo chỉ dành cho nghiên cứu phi thương mại; cần xác minh pháp lý trước khi sử dụng thương mại.
6. **Hiện tượng dữ liệu trong gallery R50 (quan sát ở A9.2):** Khi test `POST /v1/identify` với R50, nhiều candidate (`ht2`, `test_r50_a5`, `hieuthu2`, `ht2`) cùng đạt `similarity = 1.0`. Đây là vấn đề dữ liệu/gallery cũ có thể được enroll từ cùng ảnh hoặc embedding giống nhau (chưa kiểm tra ảnh gốc nên chưa kết luận chắc chắn), không phải lỗi của MBF.

---

## 7. Bộ Tài Liệu Bàn Giao Đi Kèm (`reports/phase_b4_handover/`)

1. [PHASE_B4_HANDOVER_MASTER_REPORT.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_b4_handover/PHASE_B4_HANDOVER_MASTER_REPORT.md) — Báo cáo tổng hợp chính (tài liệu này).
2. [MANUAL_SWAGGER_TEST_REPORT.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_b4_handover/MANUAL_SWAGGER_TEST_REPORT.md) — Báo cáo chi tiết 13 trường hợp kiểm thử thủ công Swagger A1–A9.
3. [ANDROID_HANDOVER_GUIDE.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_b4_handover/ANDROID_HANDOVER_GUIDE.md) — Hướng dẫn kỹ thuật chi tiết cho nhóm Android tích hợp `w600k_mbf.onnx`.
4. [SERVER_HANDOVER_GUIDE.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_b4_handover/SERVER_HANDOVER_GUIDE.md) — Hướng dẫn tích hợp API, cấu hình và quản lý model identity cho nhóm Backend Server.
5. [PHASE_C_INTEGRATION_CHECKLIST.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_b4_handover/PHASE_C_INTEGRATION_CHECKLIST.md) — Checklist tích hợp liên nhóm cho Phase C.

---

## 8. Kết Luận

**Face-service Part B: Implementation and standalone verification completed, with cross-team integration pending.**

`Face-service` đã sẵn sàng về mặt kỹ thuật cho việc trích xuất, lưu trữ và đối sánh độc lập giữa ArcFace R50 (mặc định), ArcFace MBF 512D và MobileFaceNet 192D. Các bước hiệu chuẩn threshold, kiểm chứng parity Android và tích hợp E2E với Backend/Android sẽ được triển khai ở Phase C theo checklist bàn giao.
