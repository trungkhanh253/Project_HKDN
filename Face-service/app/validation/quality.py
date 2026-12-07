"""Quality gates for decoded uint8 BGR images, before ArcFace inference."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import cv2
import numpy as np

from ..engine.types import DetectedFace


from ..config import Settings
from .image import validate_image
from . import geometry as _geo
from .geometry import check_face_size, check_face_pose
from ..engine.align import align_face

# Ngưỡng blur/brightness đọc từ Settings (biến môi trường) một lần, giống geometry.py.
_cfg = Settings()

MIN_BLUR_VAR: float = _cfg.min_blur_var
MIN_BRIGHTNESS: float = _cfg.min_brightness
MAX_BRIGHTNESS: float = _cfg.max_brightness

class ImageQualityError(ValueError):
    """Readable image that does not meet face or image quality requirements."""


def check_face_count(faces: Sequence[DetectedFace]) -> int:
    """Require exactly one detected face, including detections below min size."""
    count = len(faces)
    if count != 1:
        raise ImageQualityError(f"Ảnh phải có đúng 1 khuôn mặt (phát hiện {count})")
    return count


def _gray(image: np.ndarray) -> np.ndarray:
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8
            or image.ndim != 3 or image.shape[2] != 3 or image.size == 0):
        raise ImageQualityError("Ảnh phải là mảng BGR uint8 không rỗng")
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def check_blur(image: np.ndarray, threshold: float = 100.0) -> float:
    """Return Laplacian variance; reject scores below threshold (whole image)."""
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError("Ngưỡng độ mờ phải hữu hạn và >= 0")
    score = float(cv2.Laplacian(_gray(image), cv2.CV_64F).var())
    if score < threshold:
        raise ImageQualityError(f"Ảnh bị mờ (độ sắc nét {score:.2f} < {threshold:g})")
    return score


def check_brightness(image: np.ndarray, minimum: float = 40.0,
                     maximum: float = 220.0) -> float:
    """Return mean grayscale intensity; accept inclusive bounds on [0, 255]."""
    if not (0 <= minimum <= maximum <= 255):
        raise ValueError("Ngưỡng độ sáng phải thỏa 0 <= min <= max <= 255")
    score = float(cv2.mean(_gray(image))[0])
    if score < minimum:
        raise ImageQualityError(f"Ảnh quá tối (độ sáng {score:.2f} < {minimum:g})")
    if score > maximum:
        raise ImageQualityError(f"Ảnh quá sáng (độ sáng {score:.2f} > {maximum:g})")
    return score


# ---------------------------------------------------------------------------
# Điều phối tất cả kiểm tra — không gọi ArcFace, detector truyền qua tham số
# ---------------------------------------------------------------------------

def validate_face_quality(data: bytes, detector) -> dict[str, Any]:
    """Điều phối toàn bộ pipeline kiểm tra chất lượng ảnh khuôn mặt.

    Hàm trả kết quả "thô"; việc định dạng response JSON (metrics phẳng, loại trùng
    reasons, chế độ debug...) do ``build_response`` trong main.py đảm nhận.

    Parameters
    ----------
    data:     raw bytes của file ảnh upload
    detector: instance detector (RetinaFaceDetector / ScrfdDetector) — không tải mô hình mới

    Returns
    -------
    dict với các khoá:
      "passed"  : bool
      "code"    : "OK" hoặc mã lỗi đầu tiên
      "reasons" : list mã của mọi check trượt (có thể trùng, theo thứ tự check)
      "checks"  : list tất cả check dict {name, passed, value, rule, code}
                  (8 check, hoặc 1 entry khi fail sớm)
      "face"    : dict bbox/det_score/landmarks/pose hoặc None nếu fail sớm
      "aligned" : np.ndarray 112x112 BGR hoặc None
    """
    # Trả về sớm khi ảnh không decode được hoặc không tìm thấy mặt
    def _early_fail(code: str, message: str) -> dict[str, Any]:
        return {
            "passed": False,
            "code": code,
            "reasons": [code],
            "checks": [{"name": code.lower(), "passed": False,
                        "value": None, "rule": message, "code": code}],
            "face": None,
            "aligned": None,
        }

    # --- Bước 1: decode ảnh ---
    try:
        img = validate_image(data)
    except ValueError as exc:
        return _early_fail("INVALID_IMAGE", str(exc))

    # --- Bước 2: phát hiện mặt ---
    # Import cục bộ để tránh circular import (detection.py → quality.py → detection.py)
    from .detection import detect_face  # noqa: PLC0415
    try:
        faces = detect_face(img, detector)
    except ImageQualityError as exc:
        return _early_fail("NO_FACE", str(exc))

    # --- Bước 3: đếm mặt ---
    try:
        check_face_count(faces)
    except ImageQualityError as exc:
        # detect_face đã báo NO_FACE khi rỗng → tới đây chắc chắn là >1 mặt.
        return _early_fail("MULTIPLE_FACES", str(exc))

    face = faces[0]
    kps: np.ndarray = face.kps          # (5,2)
    bbox: np.ndarray = face.bbox        # (4,)
    det_score: float = face.score

    # --- Bước 4-7: gom tất cả check, không dừng giữa chừng ---
    all_checks: list[dict[str, Any]] = []

    # 4. Kích thước
    all_checks.extend(check_face_size(bbox, kps, det_score))

    # 5. Tư thế
    pose_checks = check_face_pose(kps)
    all_checks.extend(pose_checks)

    # Trích pose values để đưa vào face dict
    pose_vals: dict[str, Any] = {}
    for pc in pose_checks:
        if pc["name"] == "roll":
            pose_vals["roll_deg"] = pc["value"]
        elif pc["name"] == "yaw":
            pose_vals["yaw_deg"] = pc["value"]
        elif pc["name"] == "pitch":
            pose_vals["pitch_ratio"] = pc["value"]

    # 6. Align mặt → ảnh 112x112
    try:
        aligned = align_face(img, kps, size=112)
    except Exception:
        aligned = None

    # 7. Blur + Brightness trên ảnh aligned (hoặc ảnh gốc nếu align lỗi)
    check_img = aligned if aligned is not None else img
    # Lấy giá trị thật bằng ngưỡng "không bao giờ fail", rồi tự so với ngưỡng cấu hình
    # (MIN_BLUR_VAR, MIN_BRIGHTNESS, MAX_BRIGHTNESS) → giá trị chính xác, không parse message lỗi.
    blur_min, bright_min, bright_max = MIN_BLUR_VAR, MIN_BRIGHTNESS, MAX_BRIGHTNESS
    blur_val = check_blur(check_img, threshold=0.0)
    bright_val = check_brightness(check_img, minimum=0.0, maximum=255.0)
    all_checks.append({
        "name": "blur", "passed": blur_val >= blur_min, "value": blur_val,
        "rule": _blur_rule(), "code": "BLURRY",
    })
    all_checks.append({
        "name": "brightness", "passed": bright_min <= bright_val <= bright_max,
        "value": bright_val, "rule": _brightness_rule(),
        "code": "BAD_BRIGHTNESS",
    })

    # --- Tổng hợp kết quả ---
    reasons = [c["code"] for c in all_checks if not c["passed"]]
    passed = len(reasons) == 0
    first_code = reasons[0] if reasons else "OK"

    return {
        "passed": passed,
        "code": first_code,
        "reasons": reasons,
        "checks": all_checks,
        "face": {
            "bbox": [float(x) for x in bbox],
            "det_score": det_score,
            "landmarks": [[float(x), float(y)] for x, y in kps],
            "pose": pose_vals,
        },
        "aligned": aligned,
    }


# ---------------------------------------------------------------------------
# Tiêu chuẩn của 8 check — phục vụ GET /api/v1/faces/quality-config
# ---------------------------------------------------------------------------

def _blur_rule() -> str:
    return f">= {MIN_BLUR_VAR:g} (Laplacian var)"


def _brightness_rule() -> str:
    return f"{MIN_BRIGHTNESS:g} <= brightness <= {MAX_BRIGHTNESS:g}"


def quality_config() -> list[dict[str, Any]]:
    """Ngưỡng và rule của 8 check theo đúng thứ tự pipeline.

    Chuỗi ``rule`` trùng khớp với chuỗi trong từng check của validate_face_quality
    (geometry.py định dạng rule nội tuyến nên ở đây dựng lại cùng định dạng).
    ``metric`` là key tương ứng trong ``metrics`` của response.
    """
    return [
        {"name": "face_min_side", "metric": "face_size", "code": "FACE_TOO_SMALL",
         "min": _geo.MIN_FACE_PX, "max": None, "unit": "px",
         "rule": f">= {_geo.MIN_FACE_PX} px",
         "description": "Cạnh ngắn nhất của bbox khuôn mặt."},
        {"name": "eye_distance", "metric": "eye_dist", "code": "FACE_TOO_SMALL",
         "min": _geo.MIN_EYE_DIST_PX, "max": None, "unit": "px",
         "rule": f">= {_geo.MIN_EYE_DIST_PX} px",
         "description": "Khoảng cách giữa hai mắt."},
        {"name": "det_score", "metric": "det_score", "code": "LOW_DET_SCORE",
         "min": _geo.MIN_DET_SCORE, "max": None, "unit": None,
         "rule": f">= {_geo.MIN_DET_SCORE}",
         "description": "Độ tin cậy của detector."},
        {"name": "roll", "metric": "roll", "code": "POSE_ROLL",
         "min": -_geo.MAX_ROLL_DEG, "max": _geo.MAX_ROLL_DEG, "unit": "deg",
         "rule": f"|roll| <= {_geo.MAX_ROLL_DEG}°",
         "description": "Góc nghiêng đầu, tính từ đường nối hai mắt."},
        {"name": "yaw", "metric": "yaw", "code": "POSE_YAW",
         "min": -_geo.MAX_YAW_DEG, "max": _geo.MAX_YAW_DEG, "unit": "deg",
         "rule": f"|yaw| <= {_geo.MAX_YAW_DEG}°",
         "description": "Góc quay ngang, ước tính từ độ lệch ngang của mũi so với trung điểm hai mắt."},
        {"name": "pitch", "metric": "pitch", "code": "POSE_PITCH",
         "min": _geo.MIN_PITCH_RATIO, "max": _geo.MAX_PITCH_RATIO, "unit": "ratio",
         "rule": f"{_geo.MIN_PITCH_RATIO} <= pitch <= {_geo.MAX_PITCH_RATIO}",
         "description": ("Tỉ lệ khoảng cách dọc (đường nối hai mắt → mũi) / (đường nối hai mắt → miệng). "
                         "≈ 0.5 khi mũi nằm giữa đường nối hai mắt và miệng; "
                         "nhỏ hơn: ngửa mặt, lớn hơn: cúi mặt.")},
        {"name": "blur", "metric": "blur", "code": "BLURRY",
         "min": MIN_BLUR_VAR, "max": None, "unit": None,
         "rule": _blur_rule(),
         "description": "Phương sai Laplacian của ảnh xám đã align; càng lớn càng sắc nét."},
        {"name": "brightness", "metric": "brightness", "code": "BAD_BRIGHTNESS",
         "min": MIN_BRIGHTNESS, "max": MAX_BRIGHTNESS, "unit": None,
         "rule": _brightness_rule(),
         "description": "Độ sáng trung bình ảnh xám đã align, thang [0, 255]."},
    ]
