# TÀI LIỆU BÀN GIAO LIÊN NHÓM PHASE C – FACE-SERVICE (R50 + MBF 512D)

**Ngày lập tài liệu:** 2026-12-03  
**Phạm vi:** Tài liệu tổng quan dành cho **Android Team (Part A)**, **Backend Server Team (Group 1)** và **Mentor / Team Lead**  
**Repository Face-service:** `F:\Project_HKDN\Project_HKDN\Face-service` (Branch: `fix/multi-face-validation`, HEAD: `6737a89`)

---

## Mục lục
1. [Mục tiêu và Nguyên tắc Phân định Hiện trạng](#1-mục-tiêu-và-nguyên-tắc-phân-định-hiện-trạng)
2. [Kiến trúc Tổng thể: Local Mode vs Server Mode](#2-kiến-trúc-tổng-thể-local-mode-vs-server-mode)
3. [Ba Model Độc lập Trong Face-service](#3-ba-model-độc-lập-trong-face-service)
4. [Model Identity & Quy tắc Dữ liệu Cũ (R50 vs MBF)](#4-model-identity--quy-tắc-dữ-liệu-cũ-r50-vs-mbf)
5. [Trạng thái Hiện tại & Giới hạn Bắt buộc](#5-trạng-thái-hiện-tại--giới-hạn-bắt-buộc)
6. [Các Tài liệu Chi tiết Trong Bộ Bàn Giao](#6-các-tài-liệu-chi-tiết-trong-bộ-bàn-giao)

---

## 1. Mục tiêu và Nguyên tắc Phân định Hiện trạng

Để chuẩn bị cho **Phase C (Tích hợp liên nhóm)**, bộ tài liệu này chuẩn hóa kiến trúc giữa ba thành phần: **Android App (Part A)**, **Backend Server (Group 1)** và **Face-service**.

Các nhóm cần nắm rõ **6 nguyên tắc phân định** sau để tránh hiểu nhầm:

| Khái niệm A | ≠ | Khái niệm B | Giải thích thực tế (xác minh từ source) |
|---|---|---|---|
| **API default là `r50`** | ≠ | MBF không phải model chính | MBF là **model chính của task nhận diện mới**, nhưng API Face-service giữ `r50` làm mặc định để không làm gãy client cũ. |
| **MBF là model chính của task mới** | ≠ | API default đã đổi sang `mbf` | `app/main.py` vẫn mặc định `r50` khi bỏ trống `model`. Backend **bắt buộc truyền `model=mbf`** cho task mới. |
| **FaceStore SQLite (`app/db.py`)** | ≠ | PostgreSQL của Backend | `FaceStore` là SQLite nội bộ của Face-service; PostgreSQL (`student_faces_512`) do Group 1 quản lý. |
| **Cùng dimension `512`** | ≠ | Cùng embedding space | `w600k_r50.onnx` và `w600k_mbf.onnx` đều trả `512D`, nhưng khác weights và khác không gian vector — **tuyệt đối không so khớp chéo**. |
| **API trả `"model": "mbf"`** | ≠ | Backend đã lưu đúng model identity | Face-service trả kèm trường `model`, nhưng việc lưu `model_name`/`model_sha256` vào PostgreSQL do Backend tự thực hiện. |
| **Standalone tests `PASSED`** | ≠ | Toàn bộ Phase C đã tích hợp xong | `Face-service` đã pass `160` unit/integration tests và `13/13` manual Swagger, nhưng tích hợp E2E Android ↔ Backend ↔ Face-service là **NOT TESTED / PENDING**. |

---

## 2. Kiến trúc Tổng thể: Local Mode vs Server Mode

### 2.1. Android Local Mode (Offline / On-device)
Android tự thực hiện phát hiện, alignment, preprocessing và trích xuất MBF 512D trên thiết bị. `Face-service` **không tham gia** vào luồng này.

```mermaid
sequenceDiagram
    autonumber
    actor User as Người dùng
    participant Android as Android App (Local Mode)
    participant LocalDB as Room DB (Android)

    User->>Android: Chụp ảnh / Camera frame
    Android->>Android: Phát hiện khuôn mặt & kiểm tra 1 mặt
    Android->>Android: 5-landmark Alignment (112x112) + Preprocessing MBF
    Android->>Android: Chạy w600k_mbf.onnx -> L2-normalize (512D)
    Android->>LocalDB: Lưu / Truy vấn embedding theo model_identity = mbf
    Android-->>User: Kết quả nhận diện Local Mode
```

### 2.2. Android Server Mode (Online qua Backend & Face-service)
Android **chỉ gửi ảnh** lên Backend; Backend gọi `POST /v1/embeddings?model=mbf` trên `Face-service`.

```mermaid
sequenceDiagram
    autonumber
    actor User as Người dùng
    participant Android as Android App (Server Mode)
    participant Backend as Backend Server (Flask + PostgreSQL)
    participant FaceSvc as Face-service (FastAPI + ONNX)

    User->>Android: Chụp ảnh khuôn mặt
    Android->>Backend: Upload ảnh (Multipart image/photo)
    Note over Backend,FaceSvc: Backend BẮT BUỘC truyền model=mbf cho task mới
    Backend->>FaceSvc: POST /v1/embeddings?model=mbf (file, X-API-Key)
    FaceSvc->>FaceSvc: Decode EXIF + Detect (RetinaFace/SCRFD) + Chặn != 1 mặt (422)
    FaceSvc->>FaceSvc: Align 5 landmarks (112x112) + MbfRecognizer (w600k_mbf.onnx) + L2-norm
    FaceSvc-->>Backend: HTTP 200 {dim: 512, embedding: [...], model: "mbf", ...}
    Backend->>Backend: Lưu / So khớp pgvector theo đúng model identity (mbf)
    Backend-->>Android: Kết quả đăng ký / điểm danh
```

---

## 3. Ba Model Độc lập Trong Face-service

| Model | File (`models/`) | Dimension | Vai trò | Trạng thái |
|---|---|---|---|---|
| **ArcFace R50** | `w600k_r50.onnx` | 512D | Model cũ, **API default** bảo toàn tương thích ngược | **VERIFIED** |
| **ArcFace MBF** | `w600k_mbf.onnx` | 512D | Model mới từ `buffalo_s.zip`, dùng cho task mới qua `model=mbf` | **VERIFIED** *(threshold tạm)* |
| **MobileFaceNet** | `mobile_face_net.tflite` | 192D | Luồng tương thích cũ (`include_192=true` / `extract_both`) | **VERIFIED** |

---

## 4. Model Identity & Quy tắc Dữ liệu Cũ (R50 vs MBF)

- Vector R50 512D và vector MBF 512D **không thể so khớp chéo**, **không thể đổi tên cột** để biến R50 thành MBF, và **không thể chuyển đổi toán học** từ vector R50 sang vector MBF.
- Trong `Face-service`, `FaceStore` (`app/db.py`) đã phân tách bằng cột `model` (`'r50'` | `'mbf'`) và chặn HTTP 422 khi match sai model.
- Phía **Backend PostgreSQL (`student_faces_512`)**: Group 1 cần tự kiểm tra schema thực tế và gắn `model_name` / `model_sha256` cho từng vector, đồng thời chọn chiến lược xử lý dữ liệu R50 cũ (duy trì luồng `?model=r50` cho dữ liệu legacy, hoặc re-enroll trích xuất lại MBF từ ảnh gốc khi được phê duyệt).

---

## 5. Trạng thái Hiện tại & Giới hạn Bắt buộc

| Hạng mục | Trạng thái | Ghi chú |
|---|---|---|
| Tích hợp `MbfRecognizer` & API `model=mbf` | **IMPLEMENTED / VERIFIED** | Chạy `CPUExecutionProvider`, session dùng lại giữa các request |
| `FaceStore` SQLite đa model & chặn cross-model | **IMPLEMENTED / VERIFIED** | Idempotent migration cho DB cũ thành `'r50'` |
| Automated unit/integration tests | **VERIFIED** | `160 passed, 1 warning` (xác nhận từ Phase B3, không E2E) |
| Manual Swagger testing (A1–A9) | **VERIFIED** *(User-confirmed)* | `13/13` trường hợp/nhóm đạt PASS |
| Hiệu chuẩn `MBF_MATCH_THRESHOLD` | **PENDING** | Giá trị `0.40` hiện tại chỉ là tạm thời, chưa benchmark |
| Kiểm chứng Parity Android MBF ↔ Face-service MBF | **NOT TESTED / PENDING** | Thực hiện ở Phase C trên cùng tập ảnh |
| Tích hợp E2E Android ↔ Backend ↔ Face-service | **NOT TESTED / PENDING** | Thực hiện ở Phase C |

---

## 6. Các Tài liệu Chi tiết Trong Bộ Bàn Giao

- Dành cho Android Team: [ANDROID_TEAM_HANDOVER.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/ANDROID_TEAM_HANDOVER.md)
- Dành cho Backend Team (Group 1): [BACKEND_TEAM_HANDOVER.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/BACKEND_TEAM_HANDOVER.md)
- Checklist kiểm thử tích hợp Phase C: [PHASE_C_INTEGRATION_TEST_CHECKLIST.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/PHASE_C_INTEGRATION_TEST_CHECKLIST.md)
- Phân công trách nhiệm & Open Issues: [PHASE_C_OPEN_ISSUES_AND_RESPONSIBILITIES.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/PHASE_C_OPEN_ISSUES_AND_RESPONSIBILITIES.md)
- Báo cáo kiểm toán tài liệu B4.1: [PHASE_C_DOCUMENTATION_AUDIT_REPORT.md](file:///F:/Project_HKDN/Project_HKDN/Face-service/reports/phase_c_handover/PHASE_C_DOCUMENTATION_AUDIT_REPORT.md)
