# BÁO CÁO XỬ LÝ BUG – BUG-FACE-002

---

## 1. Thông Tin Bug

- **Bug ID:** `BUG-FACE-002`
- **Tiêu đề:** API vẫn trả HTTP 200 và metadata sai khi truyền `detector` không được hỗ trợ.
- **API bị ảnh hưởng:** `POST /v1/embeddings`
- **Mức độ ảnh hưởng:** Trung bình – Cao (ảnh hưởng tính đúng đắn của API contract, làm sai lệch metadata phản hồi so với mô hình thực thi, đồng thời tạo phiên ONNX RetinaFace dư thừa trong bộ nhớ cache `_detectors` cho mỗi chuỗi `detector` không hợp lệ).
- **Nguồn phát hiện:** QC.

---

## 2. Hiện Tượng Ban Đầu

Khi QC gọi `POST /v1/embeddings` với tham số không được hỗ trợ `detector=qc_unknown_detector`:
- API vẫn trả về **HTTP 200 OK**.
- Metadata trong response hiển thị `detector: "qc_unknown_detector"`.
- Vector embedding 512D trả về trùng khớp hoàn toàn với kết quả của `RetinaFace` (sai lệch vector tối đa bằng `0`).
- Lỗi tái hiện ổn định `3/3` lần.

---

## 3. Nguyên Nhân Gốc (Root Cause Analysis)

Truy vết trực tiếp trên source code thực tế trước khi sửa cho thấy lỗi phát sinh đồng thời ở **3 điểm** trong luồng `POST /v1/embeddings → run_extract → FaceEngine.extract → FaceEngine._init_detector`:

1. **Thiếu validation đầu vào ở tầng API (`app/main.py`):**
   - Endpoint `embeddings()` khai báo `detector: Optional[str] = Query(None, description="retinaface hoặc scrfd")` mà không kiểm tra tập giá trị hợp lệ.
   - Hàm `run_extract()` có kiểm tra `model_key not in ("r50", "mbf")` và trả `HTTP 422`, nhưng **không kiểm tra tham số `detector`** trước khi truyền thẳng `detector_backend=detector` xuống `eng.extract(...)`.
2. **Nhánh `else:` âm thầm khởi tạo `RetinaFaceDetector` trong `FaceEngine._init_detector()` (`app/engine/engine.py`):**
   - Trước khi sửa:
     ```python
     if name == "scrfd":
         det = ScrfdDetector(...)
     else:
         det = RetinaFaceDetector(...)
     self._detectors[name] = det
     ```
   - Mọi chuỗi khác `"scrfd"` (kể cả `"qc_unknown_detector"`) đều rơi vào nhánh `else:`, âm thầm khởi tạo `RetinaFaceDetector`, lưu vào cache `self._detectors["qc_unknown_detector"]` và chạy detection bình thường → **giải thích vì sao API trả HTTP 200 và embedding trùng khớp 100% với RetinaFace**.
3. **Gán trực tiếp chuỗi đầu vào chưa xác thực vào metadata (`app/engine/engine.py` & `app/main.py`):**
   - `FaceEngine.extract()` đặt `det_name = (detector_backend or ...).lower()` rồi trả `FaceResult(..., detector_name=det_name)`.
   - `embeddings()` trong `app/main.py` lấy `detector=getattr(r, "detector_name", c.detector_backend)` đưa thẳng vào `EmbeddingResponse` → **giải thích vì sao response hiển thị `detector: "qc_unknown_detector"` dù thực tế chạy RetinaFace**.

**Ghi chú kiến trúc fallback hiện có:** Qua kiểm tra toàn bộ `app/engine/engine.py`, `retinaface.py`, `scrfd.py` và `app/main.py`, service hỗ trợ đúng 2 detector là `retinaface` (mặc định) và `scrfd` (phương án dự phòng chọn qua `DETECTOR_BACKEND=scrfd` hoặc `detector=scrfd`); `FaceEngine._detect_upright()` có cơ chế xoay thử 4 góc (`0°/90°/180°/270°`), không có cơ chế tự động fallback runtime từ RetinaFace sang SCRFD khi lỗi.

---

## 4. Giải Pháp Đã Thực Hiện

### 4.1. Sửa lỗi chính
1. **`app/engine/engine.py` (`SUPPORTED_DETECTORS`, `normalize_detector_name`, `FaceEngine._init_detector`, `FaceEngine.extract`):**
   - Khai báo hằng số `SUPPORTED_DETECTORS = ("retinaface", "scrfd")` và hàm `normalize_detector_name(name, default="retinaface")` chuẩn hóa `.strip().lower()`, chỉ chấp nhận `"retinaface"` hoặc `"scrfd"`.
   - Nếu giá trị không hợp lệ (bao gồm chuỗi rỗng `""`, khoảng trắng `"   "`, `"qc_unknown_detector"`, `"invalid"`), ném `ValueError("Unsupported detector: '<value>'. Supported values: retinaface, scrfd")`.
   - Trong `_init_detector()` và `extract()`: gọi `normalize_detector_name()` **trước khi** khởi tạo detector hay chạy `_detect_upright()` / inference; chỉ cache key đã chuẩn hóa vào `self._detectors[key]` và luôn gán `detector_name` đã chuẩn hóa vào `FaceResult`.
2. **`app/engine/__init__.py`:**
   - Export `SUPPORTED_DETECTORS` và `normalize_detector_name`.
3. **`app/main.py` (`embeddings`, `run_extract`):**
   - Validate tham số `detector` bằng `normalize_detector_name(detector)` khi `detector is not None` ngay tại `embeddings()` (trước cả `read_image` và `run_extract`) và bảo vệ lần 2 trong `run_extract()` trước khi gọi `eng.extract(...)`.
   - Khi không hợp lệ → trả **HTTP 422** (đồng nhất với convention validation hiện tại của `model` và `NoFaceError`/`MultipleFacesError` trên toàn API) kèm `detail`: `"Unsupported detector: '<value>'. Supported values: retinaface, scrfd"`.
   - Khi `detector` không được truyền (`None`) → giữ nguyên hành vi mặc định (`c.detector_backend`).
   - Giữ nguyên response metadata `detector=getattr(r, "detector_name", detector_key or c.detector_backend)` nên nếu engine có cơ chế fallback hợp lệ trả `detector_name` thực tế thì metadata vẫn phản ánh chính xác.

### 4.2. Thay đổi phụ (kiểm thử)
- Cập nhật `FakeEngine` và bổ sung test cho `TC01–TC07` trong `tests/test_api.py`.
- Bổ sung unit test cho `normalize_detector_name` và `FaceEngine` trong `tests/test_core.py`.

---

## 5. Kết Quả Kiểm Thử

### Lệnh đã chạy
1. `& ".venv\Scripts\python.exe" -m py_compile app/engine/engine.py app/engine/__init__.py app/main.py tests/test_core.py tests/test_api.py` → Exit code `0`.
2. `& ".venv\Scripts\python.exe" -m pytest tests/test_api.py tests/test_core.py -v` → **`77 passed, 1 warning in 3.60s`**.
3. `& ".venv\Scripts\python.exe" -m pytest -q` (toàn bộ unit/integration regression tests trong repo, không chạy E2E/benchmark) → **`491 passed, 1 warning in 11.90s`**.

### Bảng kết quả Test Case bắt buộc

| Test case | Input | Expected | Actual | Status |
|---|---|---|---|---|
| **TC01** | `detector=retinaface` | API xử lý thành công (HTTP 200, dim=512, detector=`retinaface`) | HTTP 200, `dim=512`, `len(embedding)=512`, `detector="retinaface"` (`test_bug_face_002_valid_detectors_and_default`) | **PASS** |
| **TC02** | `detector=scrfd` | API xử lý thành công (HTTP 200, dim=512, detector=`scrfd`) | HTTP 200, `dim=512`, `len(embedding)=512`, `detector="scrfd"` (cả `scrfd` và `SCRFD`) (`test_bug_face_002_valid_detectors_and_default`) | **PASS** |
| **TC03** | `detector=qc_unknown_detector` | HTTP 422, không chạy detector/tạo embedding, error message rõ ràng | HTTP 422, `eng.calls == []`, không có key `embedding`/`detector`, `detail` chứa `Unsupported detector` và `retinaface, scrfd` | **PASS** |
| **TC04** | `detector=invalid` (và `""`, `"   "`) | HTTP 422, không chạy detector/tạo embedding, error message rõ ràng | HTTP 422, `eng.calls == []`, không có key `embedding`/`detector`, `detail` chứa `Unsupported detector` và `retinaface, scrfd` | **PASS** |
| **TC05** | Không truyền `detector` | Giữ nguyên default behavior hiện tại (`retinaface`) | HTTP 200, `detector="retinaface"`, `eng.calls[-1]["detector_backend"] is None` | **PASS** |
| **TC06** | Detector hợp lệ (`retinaface`/`scrfd`) + ảnh không có mặt | Giữ nguyên HTTP 422 `NoFaceError` | HTTP 422 với `"Không phát hiện được khuôn mặt"` cho cả `retinaface` và `scrfd` (`test_bug_face_002_valid_detector_no_face_preserves_behavior`) | **PASS** |
| **TC07** | Fallback hợp lệ (rotation fallback 0°→90°/180°/270° & engine fallback trả `scrfd`) | Giữ nguyên hành vi fallback hợp lệ & metadata khớp detector thực tế | Rotation fallback (`test_upright_pixels_coordinates_and_compensation`) & `FallbackEngine` (`test_bug_face_002_fallback_behavior_preserved`) đều **PASS**; request invalid vẫn bị chặn 422 | **PASS** |

- **Các test chưa thực hiện trong phase này:** Không chạy E2E trên Uvicorn live (theo quy định) và không chạy benchmark/stress test.

---

## 6. So Sánh Trước Và Sau Khi Fix

| Nội dung | Before Fix | After Fix |
|---|---|---|
| Detector không hợp lệ (`qc_unknown_detector`, `invalid`, `""`) | Trả HTTP `200 OK` | Trả HTTP `422 Unprocessable Entity` với thông báo `Unsupported detector: '...'. Supported values: retinaface, scrfd` |
| Metadata `detector` | Hiển thị nguyên chuỗi không hợp lệ (`"qc_unknown_detector"`) | Không trả metadata thành công; detector hợp lệ luôn trả tên chuẩn hóa khớp thực tế |
| Embedding 512D khi detector không hợp lệ | Vẫn âm thầm chạy RetinaFace và tạo embedding | Không chạy detector, không tạo embedding (`eng.calls == []`) |
| Detector hợp lệ (`retinaface`, `scrfd`, mặc định) | Hoạt động bình thường | Giữ nguyên schema và hành vi (`TC01`, `TC02`, `TC05` PASS) |
| Fallback hợp lệ & NoFace/MultiFace | Hoạt động theo thiết kế | Được bảo toàn nguyên vẹn (`491 passed`) |

---

## 7. Phạm Vi Ảnh Hưởng Và Regression

- **Các file chỉnh sửa:**
  - `app/engine/engine.py`
  - `app/engine/__init__.py`
  - `app/main.py`
  - `tests/test_core.py`
  - `tests/test_api.py`
- **Các file tạo mới:**
  - `reports/bug_fixes/BUG-FACE-002_FIX_REPORT.md`
- **Chức năng được bảo toàn:** RetinaFace, SCRFD, R50 512D, MBF 512D, MobileFaceNet 192D, alignment/preprocessing, API key authentication, validation chất lượng khuôn mặt, FaceStore multi-model, tất cả endpoint khác (`/v1/faces`, `/v1/compare`, `/v1/identify`, `/api/v1/faces/validate`, `/health`).
- **Rủi ro / nội dung chưa kiểm chứng:** Các kiểm thử API sử dụng `TestClient` + `FakeEngine`/`FallbackEngine` (chưa gửi HTTP live tới tiến trình Uvicorn chạy model ONNX thật theo quy định không chạy E2E).

---

## 8. Git Baseline

- **Trước khi thực hiện:**
  - Branch: `main`
  - HEAD: `1413de4a55e1c492654dcf6db7425bd14c1b3485` (`1413de4 Merge pull request #26 from NHuyyi/feature/face-service-stress-test-report`)
  - Working tree: sạch (`git status --short` trống).
- **Sau khi hoàn thành:**
  - Branch và HEAD giữ nguyên (`main`, `1413de4a55e1c492654dcf6db7425bd14c1b3485`).
  - Modified: `app/engine/__init__.py`, `app/engine/engine.py`, `app/main.py`, `tests/test_api.py`, `tests/test_core.py`.
  - Untracked: `reports/bug_fixes/BUG-FACE-002_FIX_REPORT.md`.
  - Không commit, không push, không dùng lệnh Git phá hủy.

---

## 9. Tổng Kết Bàn Giao QC

- **Trạng thái sửa lỗi:** `BUG-FACE-002` **đã được fix** ở cả tầng API (`app/main.py`) lẫn tầng Core Engine (`app/engine/engine.py`).
- **Nguyên nhân gốc:** Đã xử lý triệt để cả 3 điểm (thiếu validation query `detector`, nhánh `else:` tự động khởi tạo `RetinaFaceDetector`, và việc phản chiếu chuỗi không hợp lệ vào response metadata).
- **Kết quả kiểm thử tự động:** `TC01–TC07` đều **PASS**; toàn bộ bộ hồi quy đạt **`491 passed, 0 failed`**.
- **Đề nghị cho QC:** **Cần QC thực hiện retest** trên môi trường service chạy thật (bao gồm `detector=qc_unknown_detector`, `detector=invalid`, `detector=retinaface`, `detector=scrfd`, và không truyền `detector`) để xác nhận đóng bug.
- **Giới hạn kiểm thử còn tồn tại:** Chưa chạy E2E live trên Uvicorn thật trong phạm vi nhiệm vụ fix bug này.
