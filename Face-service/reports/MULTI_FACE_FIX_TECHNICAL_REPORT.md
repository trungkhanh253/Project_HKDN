# BÁO CÁO KỸ THUẬT: XỬ LÝ LỖI CHẤP NHẬN ẢNH NHIỀU KHUÔN MẶT TRONG HỆ THỐNG FACE SERVICE
*(TECHNICAL REPORT: FIX MULTI-FACE IMAGE ACCEPTANCE IN FACE SERVICE)*

---

## MỤC LỤC
- [A. Bối cảnh sự cố và nguyên nhân gốc rễ (Problem & Root Cause)](#a-bối-cảnh-sự-cố-và-nguyên-nhân-gốc-rễ-problem--root-cause)
- [B. Tổng quan giải pháp thiết kế (Solution Overview)](#b-tổng-quan-giải-pháp-thiết-kế-solution-overview)
- [C. Chi tiết các thay đổi trong mã nguồn (Detailed Code Changes)](#c-chi-tiết-các-thay-đổi-trong-mã-nguồn-detailed-code-changes)
- [D. Luồng xử lý dữ liệu sau khi cập nhật (Updated Processing Flow)](#d-luồng-xử-lý-dữ-liệu-sau-khi-cập-nhật-updated-processing-flow)
- [E. Hành vi và phản hồi của các API Endpoints (API Behavior)](#e-hành-vi-và-phản-hồi-của-các-api-endpoints-api-behavior)
- [F. Bằng chứng kiểm thử tự động và thủ công (Testing Evidence)](#f-bằng-chứng-kiểm-thử-tự-động-và-thủ-công-testing-evidence)
- [G. Hạn chế kỹ thuật và lưu ý vận hành (Limitations & Considerations)](#g-hạn-chế-kỹ-thuật-và-lưu-ý-vận-hành-limitations--considerations)
- [H. Tình trạng Git và tóm tắt thay đổi (Git & Change Summary)](#h-tình-trạng-git-và-tóm-tắt-thay-đổi-git--change-summary)
- [I. Cẩm nang bảo vệ đồ án trước Mentor (Mentor Presentation Notes)](#i-cẩm-nang-bảo-vệ-đồ-án-trước-mentor-mentor-presentation-notes)

---

## A. BỐI CẢNH SỰ CỐ VÀ NGUYÊN NHÂN GỐC RỄ (PROBLEM & ROOT CAUSE)

### 1. Bối cảnh và phản ánh từ đội ngũ phát triển (Android & Server Team)
Trong bài toán nhận diện sinh viên phục vụ điểm danh và quản lý học đường, tính duy nhất của danh tính sinh viên là điều kiện tiên quyết. Đội ngũ phát triển phía Mobile (Android) và Server đã phát hiện và báo cáo một lỗi nghiêm trọng:
- Khi người dùng gửi ảnh chụp chứa **nhiều hơn một khuôn mặt** (ví dụ: ảnh chụp nhóm, ảnh selfie có người đứng cạnh, ảnh dính mặt người đi ngang qua phía sau), hệ thống **vẫn trả về mã HTTP 200 OK**.
- Hệ thống tự động trích xuất vector đặc trưng (embedding 512 chiều từ ArcFace) từ một trong số các khuôn mặt đó và ghi danh thành công vào cơ sở dữ liệu SQLite (`faces.db`).

### 2. Tác hại đối với bài toán nghiệp vụ (Student Registration)
1. **Ô nhiễm dữ liệu danh tính (Identity Corruption):** Nếu sinh viên A đăng ký khuôn mặt bằng ảnh chụp chung với sinh viên B, hệ thống có thể chọn nhầm khuôn mặt của sinh viên B làm khuôn mặt đại diện cho sinh viên A.
2. **Sai lệch kết quả so khớp và điểm danh (False Positive/Negative):** Khi sinh viên A bước vào điểm danh, camera quét mặt sinh viên A nhưng vector trong cơ sở dữ liệu lại là của sinh viên B, dẫn đến điểm danh thất bại. Ngược lại, nếu sinh viên B bước vào, hệ thống lại điểm danh nhầm cho sinh viên A.
3. **Lỗ hổng bảo mật gian lận (Security Loophole):** Sinh viên có thể cố tình sử dụng ảnh chụp chung hoặc ảnh lồng ghép để đánh lừa hệ thống, gây khó khăn cho việc truy vết và kiểm toán danh tính.

### 3. Phân tích nguyên nhân gốc rễ trong mã nguồn (Technical Root Cause)
Truy vết ngược luồng xử lý từ phát hiện khuôn mặt đến Controller:
- **Tầng Core Engine (`app/engine/engine.py`):**
  Phương thức `FaceEngine._detect_upright()` thực hiện xoay ảnh thử nghiệm ở 4 góc (0°, 90°, 180°, 270°) và thu thập tất cả các khuôn mặt có kích thước $\ge 40\text{px}$ (`min_face_size`). Khi có 2 khuôn mặt trở lên, danh sách `faces` chứa toàn bộ các đối tượng khuôn mặt này.
  
  Mã nguồn cũ trước khi sửa:
  ```python
  # TRƯỚC KHI SỬA (app/engine/engine.py)
  upright, faces, angle = self._detect_upright(img_bgr, detector=det)
  face = self._pick_main(faces)  # <-- NGUYÊN NHÂN GỐC RỄ
  aligned = align_face(upright, face.kps, 112)
  emb = self.recognizer.embed(aligned)
  ```
  Trong đó, phương thức tĩnh `_pick_main()` được lập trình như sau:
  ```python
  @staticmethod
  def _pick_main(faces: List[DetectedFace]) -> DetectedFace:
      # Chọn theo diện tích nhân điểm phát hiện ở hướng đầu tiên hợp lệ.
      return max(faces, key=lambda f: f.area * f.score)
  ```
  `_pick_main()` đã **âm thầm chọn khuôn mặt có tích $(\text{diện tích} \times \text{điểm tin cậy})$ lớn nhất**. Dù thuộc tính `face_count` trong `FaceResult` có ghi nhận đúng số lượng khuôn mặt (ví dụ: `face_count = 2`), phương thức `extract()` vẫn tiếp tục chạy hàm căn chỉnh Umeyama (`align_face`) và nạp vào mô hình ArcFace để sinh embedding cho khuôn mặt lớn nhất đó.

- **Tầng API Controller (`app/main.py`):**
  Tất cả các endpoint xử lý ảnh (`/v1/embeddings`, `/v1/faces`, `/v1/faces/{id}/match`, `/v1/compare`, `/v1/identify`) đều ủy quyền việc trích xuất cho hàm trợ giúp tập trung `run_extract()`.
  
  Mã nguồn cũ của `run_extract()`:
  ```python
  # TRƯỚC KHI SỬA (app/main.py)
  def run_extract(eng, img: np.ndarray, detector: Optional[str] = None, extract_192: bool = False) -> FaceResult:
      try:
          try:
              return eng.extract(img, detector_backend=detector, extract_192=extract_192)
          except TypeError:
              return eng.extract(img)
      except (NoFaceError, AlignmentError) as e:
          raise HTTPException(422, str(e))
  ```
  Hàm `run_extract()` chỉ xử lý ngoại lệ `NoFaceError` (không có mặt nào) và `AlignmentError` (lỗi toạ độ 5 điểm landmark). Do `FaceEngine.extract()` không ném lỗi khi có nhiều mặt, `run_extract()` coi kết quả trả về là hợp lệ và chuyển tiếp cho các Controller xử lý, dẫn đến phản hồi HTTP 200 OK.

---

## B. TỔNG QUAN GIẢI PHÁP THIẾT KẾ (SOLUTION OVERVIEW)

### 1. Nguyên tắc nghiệp vụ mới
**Quy tắc bắt buộc:** Một ảnh gửi vào hệ thống nhận diện khuôn mặt phải chứa **CHÍNH XÁC ĐÚNG 1 KHUÔN MẶT HỢP LỆ**. Mọi trường hợp có 0 khuôn mặt hoặc từ 2 khuôn mặt trở lên đều phải bị từ chối với mã trạng thái **HTTP 422 Unprocessable Entity** và dừng toàn bộ chu trình xử lý ngay lập tức.

### 2. Định nghĩa ngoại lệ nghiệp vụ `MultipleFacesError`
Thay vì trả về kết quả hoặc dùng mã lỗi chung chung, hệ thống bổ sung lớp ngoại lệ nghiệp vụ tường minh:
```python
class MultipleFacesError(Exception):
    def __init__(self, count: int, message: Optional[str] = None):
        self.count = count
        super().__init__(message or f"Ảnh có nhiều hơn một khuôn mặt (phát hiện {count} khuôn mặt). Vui lòng chỉ chụp đúng một người.")
```
- Mang theo thuộc tính `count` (số lượng mặt thực tế phát hiện được) phục vụ mục đích kiểm thử và ghi vết log.
- Tạo sẵn thông điệp thân thiện bằng tiếng Việt, thông báo rõ số lượng khuôn mặt được tìm thấy trong ảnh.

### 3. Kiến trúc bảo vệ 2 lớp (Defense-in-Depth: Core Engine & API Layer)
Việc xác thực được đặt tại cả hai tầng kiến trúc:
1. **Lớp 1 — Tại Core Engine (`FaceEngine.extract`):**
   - Kiểm tra điều kiện `len(faces) > 1` ngay sau bước phát hiện (`_detect_upright`).
   - Nếu vi phạm, ném ngay `MultipleFacesError(len(faces))`.
   - **Dừng xử lý sớm (Fail-Fast):** Không gọi `align_face()` (cắt/xoay ma trận), không gọi `ArcFaceRecognizer.embed()` (chạy mạng nơ-ron tích chập tốn kém tài nguyên CPU).
2. **Lớp 2 — Tại API Layer (`app/main.py::run_extract`):**
   - Đóng vai trò là điểm kiểm soát tập trung (Centralized Gatekeeper) cho toàn bộ các API endpoint.
   - Bắt `MultipleFacesError` và chuyển đổi sang `HTTPException(status_code=422, detail=str(e))`.
   - Bổ sung lớp phòng hộ bổ sung (Safeguard): Kiểm tra `getattr(res, "face_count", 1) > 1` và `== 0`. Đảm bảo ngay cả khi có ai đó truyền vào một Engine mock hoặc Custom Engine của bên thứ ba không ném ngoại lệ, API layer vẫn kiên quyết từ chối với HTTP 422.

---

## C. CHI TIẾT CÁC THAY ĐỔI TRONG MÃ NGUỒN (DETAILED CODE CHANGES)

### 1. File `app/engine/engine.py`
- **Vai trò:** Điều phối toàn bộ quy trình từ ảnh thô, phát hiện hướng thẳng, căn chỉnh và gọi mô hình ArcFace 512D / MobileFaceNet 192D.
- **Các thành phần thay đổi:** Khai báo lớp `MultipleFacesError`, phương thức tĩnh `_pick_main()`, phương thức `extract()`.

#### Bảng so sánh Before vs After:
```python
# ===========================================================================
# 1. Khai báo ngoại lệ MultipleFacesError
# ===========================================================================
# TRƯỚC KHI SỬA:
class NoFaceError(Exception):
    pass

# SAU KHI SỬA:
class NoFaceError(Exception):
    pass


class MultipleFacesError(Exception):
    def __init__(self, count: int, message: Optional[str] = None):
        self.count = count
        super().__init__(message or f"Ảnh có nhiều hơn một khuôn mặt (phát hiện {count} khuôn mặt). Vui lòng chỉ chụp đúng một người.")
```

```python
# ===========================================================================
# 2. Cập nhật phương thức _pick_main()
# ===========================================================================
# TRƯỚC KHI SỬA:
@staticmethod
def _pick_main(faces: List[DetectedFace]) -> DetectedFace:
    # Chọn theo diện tích nhân điểm phát hiện ở hướng đầu tiên hợp lệ.
    return max(faces, key=lambda f: f.area * f.score)

# SAU KHI SỬA:
@staticmethod
def _pick_main(faces: List[DetectedFace]) -> DetectedFace:
    if len(faces) > 1:
        raise MultipleFacesError(len(faces))
    if not faces:
        raise NoFaceError("Không phát hiện được khuôn mặt hợp lệ trong ảnh")
    return faces[0]
```
*Giải thích:* Phương thức `_pick_main` không còn cho phép hành vi âm thầm chọn khuôn mặt lớn nhất. Nếu danh sách có nhiều hơn 1 mặt, nó lập tức ném lỗi `MultipleFacesError`.

```python
# ===========================================================================
# 3. Cập nhật phương thức extract()
# ===========================================================================
# TRƯỚC KHI SỬA:
upright, faces, angle = self._detect_upright(img_bgr, detector=det)
face = self._pick_main(faces)
aligned = align_face(upright, face.kps, 112)
emb = self.recognizer.embed(aligned)

# SAU KHI SỬA:
upright, faces, angle = self._detect_upright(img_bgr, detector=det)
if len(faces) > 1:
    raise MultipleFacesError(len(faces))
face = faces[0]
aligned = align_face(upright, face.kps, 112)
emb = self.recognizer.embed(aligned)
```
*Giải thích:* Đoạn mã `if len(faces) > 1: raise MultipleFacesError(len(faces))` chặn đứng luồng xử lý trước các hàm biến đổi hình học và suy luận mạng nơ-ron nặng.

---

### 2. File `app/engine/__init__.py`
- **Vai trò:** Package interface công khai cho module `app.engine`.
- **Nội dung thay đổi:** Xuất `MultipleFacesError` vào danh sách `__all__` để các module khác import trực tiếp.

```python
# TRƯỚC KHI SỬA:
from .engine import FaceEngine, FaceResult, NoFaceError
from .mobilefacenet import MOBILEFACENET_DIM, MobileFaceNetRecognizer

__all__ = ["FaceEngine", "FaceResult", "NoFaceError", "MobileFaceNetRecognizer", "MOBILEFACENET_DIM"]

# SAU KHI SỬA:
from .engine import FaceEngine, FaceResult, MultipleFacesError, NoFaceError
from .mobilefacenet import MOBILEFACENET_DIM, MobileFaceNetRecognizer

__all__ = ["FaceEngine", "FaceResult", "NoFaceError", "MultipleFacesError", "MobileFaceNetRecognizer", "MOBILEFACENET_DIM"]
```

---

### 3. File `app/main.py`
- **Vai trò:** Khởi tạo ứng dụng FastAPI, cấu hình dependency injection và định tuyến các API endpoint.
- **Nội dung thay đổi:** Import `MultipleFacesError`, nâng cấp hàm `run_extract()`.

```python
# TRƯỚC KHI SỬA:
from .engine import FaceEngine, FaceResult, NoFaceError

def run_extract(eng, img: np.ndarray, detector: Optional[str] = None, extract_192: bool = False) -> FaceResult:
    try:
        try:
            return eng.extract(img, detector_backend=detector, extract_192=extract_192)
        except TypeError:
            return eng.extract(img)
    except (NoFaceError, AlignmentError) as e:
        raise HTTPException(422, str(e))

# SAU KHI SỬA:
from .engine import FaceEngine, FaceResult, MultipleFacesError, NoFaceError

def run_extract(eng, img: np.ndarray, detector: Optional[str] = None, extract_192: bool = False) -> FaceResult:
    try:
        try:
            res = eng.extract(img, detector_backend=detector, extract_192=extract_192)
        except TypeError:
            res = eng.extract(img)
    except (NoFaceError, AlignmentError) as e:
        raise HTTPException(422, str(e))
    except MultipleFacesError as e:
        raise HTTPException(422, str(e))

    if getattr(res, "face_count", 1) > 1:
        raise HTTPException(422, f"Ảnh có nhiều hơn một khuôn mặt (phát hiện {res.face_count} khuôn mặt). Vui lòng chỉ chụp đúng một người.")
    if getattr(res, "face_count", 1) == 0:
        raise HTTPException(422, "Không phát hiện được khuôn mặt hợp lệ trong ảnh")
    return res
```
*Giải thích:*
- Khối `except MultipleFacesError as e` bắt ngoại lệ được ném ra từ tầng engine và đóng gói lại thành lỗi HTTP 422 mang nội dung thông báo cụ thể.
- Hai dòng kiểm tra `getattr(res, "face_count", 1)` là chốt chặn an toàn dự phòng (Safety Guard), bảo vệ dịch vụ khi chạy cùng các engine giả lập trong môi trường test hoặc tích hợp bên ngoài.

---

### 4. File `scripts/evaluate.py` và `compare_old_vs_new.py`
- **Vai trò:** Các script độc lập phục vụ đánh giá mô hình và benchmark so sánh độ chính xác.
- **Nội dung thay đổi:** Bổ sung xử lý `MultipleFacesError` khi duyệt qua tập dữ liệu ảnh, tránh làm sập script benchmark khi gặp ảnh mẫu chứa nhiều người.

```python
# Trong scripts/evaluate.py:
from app.engine import FaceEngine, MultipleFacesError, NoFaceError

try:
    r = eng.extract(img)
except (NoFaceError, MultipleFacesError) as e:
    print(f"[bỏ qua] không hợp lệ ({e}): {path}")
    continue
```

```python
# Trong compare_old_vs_new.py:
from app.engine import FaceEngine, MultipleFacesError, NoFaceError

try:
    upright, faces, angle = eng._detect_upright(img)
    face = eng._pick_main(faces)
except (NoFaceError, MultipleFacesError) as e:
    skipped.append((path, str(e)))
    continue
```

---

### 5. File `tests/test_core.py` và `tests/test_api.py`
- **Vai trò:** Bộ kiểm thử đơn vị tầng lõi và kiểm thử tích hợp tầng API.
- **Nội dung thay đổi:**
  - `test_core.py`: Chuyển đổi test case cũ `test_multiface_uses_area_times_score_and_filters_size` thành `test_multiface_rejected_and_filters_size` (kỳ vọng ném `MultipleFacesError`), bổ sung kiểm tra `_pick_main()` trực tiếp và kiểm tra phát hiện nhiều mặt ở góc ảnh xoay.
  - `test_api.py`: Nâng cấp `FakeEngine` hỗ trợ mô phỏng ném `MultipleFacesError`, bổ sung 8 test case toàn diện phủ kín mọi endpoint (`/v1/embeddings`, `/v1/faces`, `/v1/faces/{id}/match`, `/v1/compare`, `/v1/identify`, và safeguard).

---

## D. LUỒNG XỬ LÝ DỮ LIỆU SAU KHI CẬP NHẬT (UPDATED PROCESSING FLOW)

Quy trình tuần tự từ lúc nhận dữ liệu ảnh từ client đến khi trả phản hồi:

```mermaid
flowchart TD
    Start(["Client gửi HTTP Request (Multipart Form / Image File)"]) --> ReadImg["1. Đọc và giải mã dữ liệu ảnh (decode_image + EXIF)"]
    ReadImg --> DetectUpright["2. Thử xoay 4 hướng (0°, 90°, 180°, 270°) và phát hiện khuôn mặt (_detect_upright)"]
    
    DetectUpright --> CheckCount{"3. Kiểm tra số lượng khuôn mặt (len(faces))"}
    
    CheckCount -- "0 khuôn mặt" --> RaiseNoFace["Ném NoFaceError('Không phát hiện được khuôn mặt...')"]
    CheckCount -- ">= 2 khuôn mặt" --> RaiseMultiFace["Ném MultipleFacesError(count)<br/>'Ảnh có nhiều hơn một khuôn mặt (phát hiện X)...'"]
    CheckCount -- "Đúng 1 khuôn mặt" --> AlignFace["4. Căn chỉnh khuôn mặt chuẩn 112x112 theo 5 landmarks (align_face)"]
    
    RaiseNoFace --> Catch422["run_extract bắt ngoại lệ -> Ném HTTPException(status_code=422)"]
    RaiseMultiFace --> Catch422
    Catch422 --> Resp422(["Trả về HTTP 422 Unprocessable Entity<br/>(Dừng xử lý - DB không đổi)"])
    
    AlignFace --> ArcFaceInfer["5. Suy luận mạng ArcFace trích xuất vector 512D (FaceEngine.extract)"]
    ArcFaceInfer --> ControllerExec["6. Controller thực hiện tác vụ nghiệp vụ:<br/>- Lưu DB (Enroll)<br/>- So khớp 1:1 (Match/Compare)<br/>- Tìm kiếm 1:N (Identify)<br/>- Xuất vector (Embeddings)"]
    ControllerExec --> Resp200(["Trả về HTTP 200 OK kèm kết quả JSON"])
```

### So sánh hai nhánh xử lý:
1. **Nhánh thành công (Đúng 1 khuôn mặt):**
   Ảnh hợp lệ $\rightarrow$ Trích xuất landmarks $\rightarrow$ Umeyama Alignment cắt ảnh $112 \times 112$ $\rightarrow$ Trích xuất embedding ArcFace (và MobileFaceNet nếu có yêu cầu) $\rightarrow$ Đăng ký hoặc so khớp $\rightarrow$ Trả về **HTTP 200 OK**.
2. **Nhánh từ chối (Nhiều khuôn mặt):**
   Ảnh phát hiện 2 mặt $\rightarrow$ Kích hoạt `MultipleFacesError(2)` $\rightarrow$ **Dừng ngay lập tức** (không thực hiện cắt ảnh, không chạy mạng nơ-ron, không chạm vào database) $\rightarrow$ API chuyển đổi thành **HTTP 422 Unprocessable Entity** kèm thông điệp chi tiết.

---

## E. HÀNH VI VÀ PHẢN HỒI CỦA CÁC API ENDPOINTS (API BEHAVIOR)

Bảng so sánh chi tiết hành vi của các endpoint trước và sau khi áp dụng bản sửa lỗi:

| Endpoint | Hành vi trước khi sửa | Hành vi sau khi sửa (Chuẩn hóa) | Minh họa phản hồi lỗi HTTP 422 |
| :--- | :--- | :--- | :--- |
| **`POST /v1/embeddings`** | HTTP 200 OK: Trả vector 512D của khuôn mặt lớn nhất. | **HTTP 422 Unprocessable Entity**: Từ chối trích xuất, không tạo vector. | `{"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt). Vui lòng chỉ chụp đúng một người."}` |
| **`POST /v1/faces`** *(Đăng ký sinh viên)* | HTTP 200 OK: Ghi danh khuôn mặt lớn nhất vào SQLite DB. | **HTTP 422 Unprocessable Entity**: **Bảo toàn dữ liệu tuyệt đối**, số lượng bản ghi DB không đổi. | `{"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt). Vui lòng chỉ chụp đúng một người."}` |
| **`POST /v1/faces/{id}/match`** *(So khớp với DB)* | HTTP 200 OK: So sánh khuôn mặt lớn nhất của ảnh gửi lên với ID lưu trữ. | **HTTP 422 Unprocessable Entity**: Dừng so khớp ngay tại khâu xử lý ảnh query. | `{"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt). Vui lòng chỉ chụp đúng một người."}` |
| **`POST /v1/compare`** *(So khớp 2 ảnh)* | HTTP 200 OK: Lấy mặt lớn nhất của ảnh A so với mặt lớn nhất của ảnh B. | **HTTP 422 Unprocessable Entity**: Từ chối nếu `file_a` HOẶC `file_b` có $\ge 2$ mặt. | `{"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 3 khuôn mặt). Vui lòng chỉ chụp đúng một người."}` |
| **`POST /v1/identify`** *(Tìm kiếm 1:N)* | HTTP 200 OK: Tìm kiếm ứng viên tương đồng với khuôn mặt lớn nhất. | **HTTP 422 Unprocessable Entity**: Dừng trước khi thực hiện nhân ma trận gallery. | `{"detail": "Ảnh có nhiều hơn một khuôn mặt (phát hiện 2 khuôn mặt). Vui lòng chỉ chụp đúng một người."}` |

> **Bảo toàn tính toàn vẹn cơ sở dữ liệu (Database Integrity):** Trong endpoint `POST /v1/faces`, lệnh `db.add()` nằm phía sau `run_extract()`. Khi ảnh chứa nhiều khuôn mặt, exception được kích hoạt trong `run_extract()`, chu trình xử lý bị ngắt trước khi luồng thực thi chạm đến tầng cơ sở dữ liệu. Nhờ đó, không có bản ghi rác nào bị ghi vào cơ sở dữ liệu.

---

## F. BẰNG CHỨNG KIỂM THỬ TỰ ĐỘNG VÀ THỦ CÔNG (TESTING EVIDENCE)

### 1. Bằng chứng kiểm thử tự động (Automated Testing)
Bộ kiểm thử hồi quy và tích hợp đã được thực thi toàn diện qua pytest:
- **Số lượng test thực thi:** **149 passed, 1 warning** trong thời gian **7.31 giây** (Tăng từ 140 passed ban đầu lên 149 passed).
- **Cảnh báo duy nhất (1 warning):** `StarletteDeprecationWarning` do thư viện bên ngoài `fastapi.testclient` sử dụng `httpx` cũ, không ảnh hưởng đến logic của dự án.
- **Kiểm tra biên dịch cú pháp:** Đã chạy `python -m py_compile` thành công trên toàn bộ các file sửa đổi.

#### Các kịch bản kiểm thử tự động tiêu biểu đã bổ sung:
1. `test_embeddings_single_face_accepted`: Xác minh ảnh 1 mặt trả về HTTP 200 và `face_count == 1`.
2. `test_embeddings_multi_face_rejected`: Xác minh ảnh 2 mặt trả về HTTP 422 với thông điệp chứa cụm `"2 khuôn mặt"`.
3. `test_embeddings_no_face_rejected`: Xác minh ảnh 0 mặt trả về HTTP 422 với thông báo không tìm thấy mặt.
4. `test_enroll_multi_face_rejected_and_no_db_record`: Gửi ảnh 2 mặt và 3 mặt vào `/v1/faces`, kiểm tra status 422 và kiểm tra `len(db.list())` không tăng lên.
5. `test_match_with_stored_multi_face_rejected`: Kiểm tra từ chối 422 khi ảnh đầu vào đối chiếu với ID có 2 mặt.
6. `test_compare_rejects_either_image_with_multi_face`: Kiểm thử đầy đủ tổ hợp ma trận: (1 mặt, 1 mặt) $\rightarrow$ 200; (2 mặt, 1 mặt) $\rightarrow$ 422; (1 mặt, 2 mặt) $\rightarrow$ 422; (2 mặt, 2 mặt) $\rightarrow$ 422; (0 mặt, 1 mặt) $\rightarrow$ 422.
7. `test_identify_multi_face_rejected`: Kiểm tra ảnh query nhận diện 1:N chứa 2 mặt bị từ chối 422.
8. `test_run_extract_safeguard_for_engine_returning_multi_count`: Giả lập một engine trả về `face_count = 4` mà không ném lỗi, xác minh hàm `run_extract` vẫn chặn và trả về HTTP 422.
9. `test_multiface_rejected_and_filters_size`: Kiểm thử tầng lõi Core Engine xác minh `FaceEngine.extract()` ném `MultipleFacesError` với `count = 3` và không gọi `recognizer`.

---

### 2. Bằng chứng kiểm thử thủ công qua Swagger UI (User-Confirmed Manual Testing)
> **Lưu ý xác nhận nguồn dữ liệu:** Các kịch bản dưới đây được người dùng trực tiếp thực hiện kiểm thử độc lập thông qua giao diện tài liệu tương tác Swagger UI (`/docs`) trên môi trường thực tế và xác nhận đạt 100%:

| STT | Kịch bản kiểm thử thủ công | Dữ liệu đầu vào thực tế | Kết quả mong đợi | Kết quả kiểm thử thực tế (User Confirmed) | Trạng thái |
| :---: | :--- | :--- | :---: | :---: | :---: |
| 1 | Ảnh có đúng 1 khuôn mặt | File ảnh chân dung rõ mặt | HTTP 200 OK | HTTP 200 OK | **PASS** |
| 2 | Ảnh có 2 khuôn mặt | File ảnh 2 người chụp chung | HTTP 422 kèm `"2 khuôn mặt"` | HTTP 422 kèm `"2 khuôn mặt"` | **PASS** |
| 3 | Ảnh có 3 khuôn mặt | File ảnh chụp nhóm 3 người | HTTP 422 kèm `"3 khuôn mặt"` | HTTP 422 kèm `"3 khuôn mặt"` | **PASS** |
| 4 | Ảnh không có khuôn mặt | File ảnh phong cảnh / nền trơn | HTTP 422 | HTTP 422 | **PASS** |
| 5 | Đăng ký ảnh 2 mặt vào `/v1/faces` | Ảnh 2 người, kiểm tra số lượng DB | HTTP 422, DB record không tăng | HTTP 422, DB record giữ nguyên | **PASS** |
| 6 | So khớp ảnh qua `/v1/compare` | Ảnh A (1 mặt) và Ảnh B (2 mặt) | HTTP 422 | HTTP 422 | **PASS** |

---

## G. HẠN CHẾ KỸ THUẬT VÀ LƯU Ý VẬN HÀNH (LIMITATIONS & CONSIDERATIONS)

1. **Phụ thuộc vào năng lực của bộ dò (Detector Sensitivity):**
   Hệ thống đếm số lượng khuôn mặt dựa trên kết quả phát hiện của mô hình RetinaFace hoặc SCRFD. Bộ dò hoạt động dựa trên hai ngưỡng cấu hình trong `Settings`:
   - `det_score_threshold` (mặc định: `0.5`): Điểm tin cậy tối thiểu để một vùng được coi là mặt người.
   - `min_face_size` (mặc định: `40px`): Kích thước cạnh nhỏ nhất $\min(w, h)$ của bounding box.
2. **Trường hợp khuôn mặt bị bỏ sót (False Negative):**
   Nếu trong ảnh xuất hiện người thứ hai nhưng:
   - Người đó đứng quá xa camera khiến kích thước khuôn mặt nhỏ hơn 40 pixel;
   - Khuôn mặt bị che khuất nghiêm trọng (quá 70%), quay góc nghiêng quá lớn ($> 90^\circ$), hoặc bị quá tối/quá mờ;
   Khi đó, mô hình detector không thể phát hiện người thứ hai và chỉ trả về 1 khuôn mặt của người đứng trước. Trong tình huống này, hệ thống sẽ coi bức ảnh là ảnh 1 người hợp lệ.
3. **Khuyến cáo cho đội ngũ ứng dụng Client (Mobile/Web):**
   - Ứng dụng phía Client nên hướng dẫn người dùng giữ khoảng cách phù hợp ($0.5\text{m} - 1.5\text{m}$), chụp ảnh trên phông nền đơn sắc và hạn chế tối đa việc có người khác đứng trong khung hình camera.
   - Có thể tích hợp thêm endpoint `/api/v1/faces/validate` trước khi gửi lệnh đăng ký chính thức để kiểm tra trước các tiêu chí về độ mờ, góc nghiêng và ánh sáng.

---

## H. TÌNH TRẠNG GIT VÀ TÓM TẮT THAY ĐỔI (GIT & CHANGE SUMMARY)

- **Nhánh Git hiện tại (Branch):** `feature/matching-512d-192d`
- **Commit HEAD:** `514a688eade2d3eef2cd1066eadae0ad66a7a277` (`Merge pull request #18 from NHuyyi/revert-14-feature/image-quality-check`)
- **Tình trạng Working Tree:** Toàn bộ các thay đổi nằm ở trạng thái **chưa commit (unstaged changes)**, hoàn toàn tuân thủ yêu cầu không tự ý commit hay push mã nguồn lên repository.

```text
Changes not staged for commit:
	modified:   app/engine/__init__.py
	modified:   app/engine/engine.py
	modified:   app/main.py
	modified:   compare_old_vs_new.py
	modified:   scripts/evaluate.py
	modified:   tests/test_api.py
	modified:   tests/test_core.py

no changes added to commit (use "git add" and/or "git commit -a")
```

---

## I. CẨM NANG BẢO VỆ ĐỒ ÁN TRƯỚC MENTOR (MENTOR PRESENTATION NOTES)

### 1. Thuyết trình ngắn gọn 1 phút (The 1-Minute Elevator Pitch)
> *"Thưa Mentor, trong hệ thống nhận diện sinh viên, việc ghi nhận chính xác duy nhất một danh tính là yếu tố sống còn. Trước đây, hệ thống gặp lỗi khi nhận ảnh có nhiều người: hàm `_pick_main()` âm thầm chọn khuôn mặt có diện tích $\times$ điểm tin cậy lớn nhất và vẫn trả về HTTP 200, dẫn đến nguy cơ gán nhầm khuôn mặt người khác cho sinh viên đăng ký.  
> Em đã giải quyết triệt để lỗi này bằng giải pháp phòng thủ 2 lớp (Defense-in-Depth):  
> Thứ nhất, tại tầng Core Engine, em định nghĩa ngoại lệ `MultipleFacesError` và chặn đứng luồng xử lý ngay sau bước phát hiện — trước khi chạy thuật toán căn chỉnh Umeyama và mô hình ArcFace, giúp tiết kiệm tài nguyên tính toán.  
> Thứ hai, tại tầng API Gateway trong hàm `run_extract()`, em chuyển đổi ngoại lệ này thành mã lỗi HTTP 422 kèm số lượng mặt cụ thể, đồng thời bổ sung lớp kiểm tra dự phòng `face_count`.  
> Kết quả: 100% các endpoint đăng ký, đối sánh và nhận diện đều từ chối ảnh nhiều mặt, cơ sở dữ liệu được bảo vệ toàn vẹn và toàn bộ 149 test tự động đều vượt qua thành công."*

---

### 2. Top 5 câu hỏi kỹ thuật hóc búa Mentor có thể hỏi và câu trả lời gợi ý

#### **Câu hỏi 1: Tại sao em lại chặn lỗi ở cả hai tầng (Core Engine và API Layer) mà không chỉ chặn ở API Layer?**
- **Trả lời:**  
  *"Việc triển khai bảo vệ 2 lớp tuân thủ nguyên lý Defense-in-Depth và Fail-Fast trong thiết kế phần mềm.  
  Nếu chỉ chặn ở API Layer, Core Engine vẫn thực hiện căn chỉnh affine và suy luận mạng ArcFace 512D rất nặng cho khuôn mặt lớn nhất rồi mới bị API vứt bỏ — gây lãng phí tài nguyên CPU vô ích. Hơn nữa, nếu có script nội bộ hoặc batch job gọi trực tiếp `FaceEngine.extract()` ngoài môi trường HTTP thì vẫn sẽ bị lọt lỗi.  
  Ngược lại, nếu chỉ chặn ở Core Engine mà không có lớp phòng vệ tại `run_extract()`, khi ai đó truyền một Fake Engine hoặc Engine mở rộng của bên thứ ba vào ứng dụng, tầng API sẽ mất khả năng kiểm soát. Việc kết hợp cả hai đảm bảo hệ thống an toàn ở mức tối đa."*

#### **Câu hỏi 2: Tại sao em chọn mã lỗi HTTP 422 mà không phải là HTTP 400 Bad Request?**
- **Trả lời:**  
  *"Theo chuẩn RFC 9110 và thông lệ RESTful:  
  Mã **HTTP 400 Bad Request** dành cho lỗi cú pháp yêu cầu (Malformed Syntax), chẳng hạn như file tải lên không phải là ảnh, file rỗng, hoặc hỏng header byte.  
  Mã **HTTP 422 Unprocessable Entity** dùng khi cú pháp request hoàn toàn đúng (file ảnh JPEG/PNG hợp lệ, server đọc và giải mã thành ma trận pixel thành công) nhưng ngữ nghĩa dữ liệu (Semantic Content) không đáp ứng quy tắc nghiệp vụ (ảnh có 2 khuôn mặt thay vì 1). Do đó, HTTP 422 là mã trạng thái chuẩn xác nhất về mặt kỹ thuật."*

#### **Câu hỏi 3: Nếu ảnh chụp một người nhưng có poster quảng cáo hoặc người đi bộ ở xa phía sau thì hệ thống xử lý ra sao?**
- **Trả lời:**  
  *"Hệ thống đã có cơ chế lọc nhiễu kích thước thông qua tham số `min_face_size = 40px` trong `FaceEngine._detect_upright()`. Những khuôn mặt hoặc chi tiết giả mạo ở quá xa có cạnh nhỏ hơn 40 pixel sẽ tự động bị loại bỏ khỏi danh sách trước khi kiểm tra số lượng mặt. Chỉ những khuôn mặt rõ ràng, có cạnh $\ge 40\text{px}$ và độ tin cậy $\ge 0.5$ mới được tính vào `len(faces)`. Do đó, người ở hậu cảnh quá xa sẽ không làm ảnh hưởng đến việc nhận diện người chụp chính."*

#### **Câu hỏi 4: Khi ảnh bị từ chối ở endpoint đăng ký `/v1/faces`, làm sao em chứng minh được cơ sở dữ liệu không bị ghi đè hay sinh bản ghi rác?**
- **Trả lời:**  
  *"Trong hàm `enroll()` của `app/main.py`, lệnh gọi `r = run_extract(eng, ...)` được thực thi ở dòng đầu tiên, trong khi lệnh lưu dữ liệu `rec = db.add(...)` nằm ở dòng tiếp theo. Khi phát hiện nhiều khuôn mặt, `run_extract()` kích hoạt `HTTPException(422)` và ngắt luồng thực thi ngay lập tức, hàm `db.add()` hoàn toàn không bao giờ được gọi tới. Em đã chứng minh điều này qua test case `test_enroll_multi_face_rejected_and_no_db_record` trong `tests/test_api.py`, so sánh độ dài danh sách `db.list()` trước và sau khi gửi request bị lỗi, xác nhận số lượng bản ghi không đổi 100%."*

#### **Câu hỏi 5: Nếu người dùng gửi ảnh bị nghiêng hoặc chụp ngược đầu thì thuật toán đếm mặt có bị đếm trùng hoặc sai không?**
- **Trả lời:**  
  *"Không bị đếm trùng. Phương thức `FaceEngine._detect_upright()` duyệt tuần tự qua danh sách các góc xoay 0°, 90°, 180°, 270°. Tại mỗi góc quay, nó tạo ra một ảnh ứng viên `cand` độc lập xoay từ ảnh gốc. Ngay ở góc quay đầu tiên phát hiện được ít nhất một khuôn mặt hợp lệ, hàm sẽ lập tức `return cand, faces, angle` và thoát khỏi vòng lặp xoay. Do đó, detector chỉ chạy trên một hướng ảnh duy nhất và đếm chính xác số lượng mặt tại góc đứng thẳng đó, không bao giờ cộng dồn số mặt giữa các góc xoay."*

---

### 3. Các khái niệm kỹ thuật cốt lõi cần nắm vững (Key Technical Concepts)

1. **Fail-Fast Principle:** Triết lý thiết kế dừng chuỗi xử lý ngay khi phát hiện điều kiện tiên quyết không thỏa mãn, giúp tiết kiệm tài nguyên (CPU, RAM) và ngăn ngừa lỗi lan truyền sâu vào hệ thống.
2. **Defense-in-Depth (Phòng thủ đa tầng):** Áp dụng xác thực dữ liệu ở nhiều tầng kiến trúc (Domain/Core Engine $\rightarrow$ Controller/API Layer) thay vì phụ thuộc duy nhất vào một điểm kiểm tra.
3. **Umeyama Similarity Transformation:** Thuật toán tính ma trận biến đổi afin 2D (tịnh tiến, quay, co giãn) từ 5 điểm landmark mắt-mũi-miệng sang toạ độ khuôn mẫu ArcFace ($112 \times 112$ pixel).
4. **ArcFace Embedding (512D Hypersphere):** Mô hình mạng nơ-ron tích chập (ResNet50) ánh xạ khuôn mặt người thành một vector 512 chiều nằm trên mặt cầu đơn vị ($L_2\text{-norm} = 1.0$), phục vụ so khớp bằng khoảng cách Cosine.
5. **Idempotency & Database Atomicity:** Đảm bảo một thao tác API bị lỗi không để lại bất kỳ tác dụng phụ (side-effect) hay rác dữ liệu nào trong cơ sở dữ liệu.
