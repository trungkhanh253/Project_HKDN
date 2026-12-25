"""Quality gates for decoded uint8 BGR images, before ArcFace inference."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import logging
from time import perf_counter

import cv2
import numpy as np

from ..engine.types import DetectedFace


from ..config import Settings
from ..engine.image import PixelLimitError, decode_image
from .policy import measure, classify, no_face_code
from ..catalog import INPUT, FACE, FLAGS
from .measurements import preflight, input_checks, invalid_face, native_checks, crop, portrait_crop, detail_ratio
from .geometry import YAW_EPSILON
from .decision import primary, mild_signal, cover_reason, gaze_advisory, suggestion
from .registry import core_checks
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

def failure(name, checks=(), completed=()):
    code, rule = {**INPUT, **FACE, **FLAGS}[name]
    row = dict(name=name, code=code, value=None, passed=False, rule=rule)
    return dict(passed=False, code=code, reasons=[code], checks=[*checks, row],
                face=None, aligned=None, completed=completed)


def validate_face_quality(data: bytes, detector, cfg=None, models=None, profile="QUALITY_ONLY",
                          filename=None, mime=None) -> dict[str, Any]:
    from .detection import detect_face
    cfg = cfg or _cfg
    if not data or len(data) > cfg.max_upload_mb * 1024**2:
        return failure("upload" if data else "decode", completed=["file"])
    start = perf_counter()
    issue = preflight(data, filename, mime, cfg)
    if issue:
        return failure(issue, completed=["file", "upload"])
    try:
        img = decode_image(data, cfg.max_pixels)
    except PixelLimitError:
        return failure("pixels", completed=["file", "upload"])
    except ValueError:
        return failure("decode", completed=["file", "upload"])
    decoded = perf_counter()
    completed = list(INPUT)
    if "opaque" in cfg.extra_checks:
        completed.append("opaque")
    checks = []
    for row in input_checks(img, cfg):
        checks.append(row)
        if cfg.fail_fast and not row["passed"]:
            break
    reasons = [c["code"] for c in checks if not c["passed"]]
    if reasons:
        return dict(passed=False, code=reasons[0], reasons=reasons, checks=checks,
                    face=None, aligned=None, completed=completed)
    try:
        faces = detect_face(img, detector)
    except ImageQualityError:
        result = failure("detection", checks, completed)
        code = no_face_code(img, cfg, models, profile)
        result["code"] = result["checks"][-1]["code"] = code
        result["reasons"] = [code]
        return result
    completed.append("detection")
    if len(faces) != 1:
        return failure("count", checks, completed)
    completed.append("count")
    detected = perf_counter()
    result = assess_face(img, faces[0], cfg, models or {}, profile)
    logging.getLogger(__name__).debug("decode_ms=%.2f detect_ms=%.2f assess_ms=%.2f",
                                      1000*(decoded-start), 1000*(detected-decoded),
                                      1000*(perf_counter()-detected))
    result["checks"] = checks + result["checks"]
    result["completed"] = completed + result.get("completed", [])
    return result


def pose_warnings(result):
    return [row for row in result.get("warnings", ()) if row["name"] in {"yaw", "min_area", "gaze"}]


def assess_face(img: np.ndarray, face: DetectedFace, cfg: Settings, models: dict, profile: str,
                aligned: np.ndarray | None = None) -> dict[str, Any]:
    issue = invalid_face(face, img)
    if issue:
        return failure(issue, completed=["bbox"] if issue == "landmarks" else [])
    completed = ["bbox", "landmarks"]
    kps: np.ndarray = np.asarray(face.kps, dtype=np.float32)          # (5,2)
    bbox: np.ndarray = np.asarray(face.bbox, dtype=np.float32)        # (4,)
    det_score: float = float(face.score)

    # --- Bước 4-7: gom tất cả check, không dừng giữa chừng ---
    all_checks: list[dict[str, Any]] = []

    # 4. Kích thước
    all_checks.extend(check_face_size(bbox, kps, det_score, cfg))

    # 5. Tư thế
    pose_checks = check_face_pose(kps, cfg)
    all_checks.extend(pose_checks)

    standards = core_checks(cfg)
    for check, standard in zip(all_checks, standards):
        check["rule"] = standard["rule"]

    # Trích pose values để đưa vào face dict
    pose_vals: dict[str, Any] = {}
    for pc in pose_checks:
        if pc["name"] == "roll":
            pose_vals["roll_deg"] = pc["value"]
        elif pc["name"] == "yaw":
            pose_vals["yaw_deg"] = pc["value"]
        elif pc["name"] == "pitch":
            pose_vals["pitch_ratio"] = pc["value"]

    if any(c["value"] is None for c in pose_checks) or np.linalg.matrix_rank(kps - kps[0]) < 2:
        result = failure("landmarks", all_checks, ["bbox"])
        result["reasons"] = [c["code"] for c in result["checks"] if not c["passed"]]
        return result
    if cfg.fail_fast:
        for i, row in enumerate(all_checks):
            if not row["passed"]:
                return dict(passed=False, code=row["code"], reasons=[row["code"]], checks=all_checks[:i+1],
                            face=None, aligned=None, completed=completed)
    # 6. Align mặt → ảnh 112x112
    try:
        if aligned is None:
            aligned = align_face(img, kps, size=112)
    except Exception:
        aligned = None

    # 7. Chỉ đo trên mặt đã căn chỉnh.
    if (not isinstance(aligned, np.ndarray) or aligned.shape != (112,112,3)
            or aligned.dtype != np.uint8):
        return failure("alignment", all_checks, completed)
    completed.append("alignment")
    values = (check_blur(aligned, threshold=0.), check_brightness(aligned, minimum=0., maximum=255.))
    for spec, value in zip(standards[6:], values):
        passed = spec["min"] <= value <= spec.get("max", float("inf"))
        all_checks.append(dict(name=spec["name"], passed=passed, value=value,
                               rule=spec["rule"], code=spec["code"]))

    detail = None
    if cfg.min_detail_ratio:
        detail = detail_ratio(aligned)
        blur = next(row for row in all_checks if row["name"] == "blur")
        blur["passed"] = blur["passed"] and detail >= cfg.min_detail_ratio

    def proceed():
        return not cfg.fail_fast or all(c["passed"] for c in all_checks)

    if proceed():
        all_checks.extend(measure(img, bbox, aligned, cfg))
    warnings = []
    area = next((c for c in all_checks if c["name"] == "min_area"), None)
    if area and area["passed"] and area["value"] < cfg.face_area_warning_ratio:
        warnings.append(dict(name="min_area", code="FACE_TOO_FAR_WARNING", severity="WARNING",
                             value=area["value"], message="Khuôn mặt hơi xa camera.",
                             suggestion="Vui lòng lại gần hơn để tăng độ chính xác."))
    yaw = pose_vals["yaw_deg"]
    if cfg.yaw_warning_deg + YAW_EPSILON < abs(yaw) <= cfg.max_yaw_deg + YAW_EPSILON:
        warnings.append(dict(name="yaw", code="POSE_YAW_WARNING", severity="WARNING", value=yaw,
                             message="Vui lòng nhìn thẳng hơn để tăng độ chính xác.",
                             suggestion="Không cần chụp lại nếu các kiểm tra khác đều đạt."))
    if proceed():
        for row in native_checks(img, bbox, cfg):
            if row["name"] in cfg.warning_checks and not row["passed"]:
                warnings.append(row)
                continue
            all_checks.append(row)
            if not proceed():
                break
    # Do not infer expression on unsuitable inputs.
    failures = {c["code"] for c in all_checks if not c["passed"]}
    usable = not failures
    # A fully visible off-center crop still supports mask and occlusion checks.
    cover_only = cfg.quality_retake_first and failures == {"FACE_OFF_CENTER"}
    # A failed yaw check requires a new frame even on matching routes.
    if "POSE_YAW" not in failures and proceed() and (usable or not cfg.quality_retake_first or cover_only):
        context = portrait_crop(img, bbox) if ("portrait" in cfg.risks(profile) or cfg.screen_edits or cfg.screen_occlusion) else None
        classified = classify(aligned, cfg, models, profile, crop(img, bbox), context,
                              cover_only=cover_only)
        for row in classified:
            if not row["passed"] and gaze_advisory(row["name"], row["code"]):
                score = row["value"]
                warnings.append(dict(name="gaze", severity="WARNING", value=score,
                                     code="GAZE_UNCERTAIN" if score is None else "GAZE_OFF_CAMERA",
                                     message="Chưa xác định được hướng nhìn." if score is None
                                     else "Hướng mắt có thể lệch camera.",
                                     suggestion=suggestion("GAZE_OFF_CAMERA")))
            elif (row["code"] == "INCONCLUSIVE" and row["value"] is not None
                    and mild_signal(cfg, row["name"], models.get(row["name"]))):
                warnings.append(row)
            else:
                all_checks.append(row)
    if cfg.fail_fast:
        for index, check in enumerate(all_checks):
            if not check["passed"]:
                all_checks = all_checks[:index + 1]
                break
    # --- Tổng hợp kết quả ---
    reasons = [c["code"] for c in all_checks if not c["passed"]]
    passed = len(reasons) == 0
    first_code = primary(reasons)
    if cfg.screen_occlusion or failures == {"FACE_OFF_CENTER"}:
        first_code = cover_reason(reasons, first_code)
    if cfg.quality_retake_first and not usable:
        first_code = next((code for code in ("FACE_TOO_SMALL", "FACE_TOO_FAR", "BAD_BRIGHTNESS", "BLURRY",
                          "POSE_YAW", "POSE_ROLL", "POSE_PITCH") if code in reasons), first_code)

    h, w = img.shape[:2]
    x, y, right, bottom = map(float, bbox)
    ratios = {"width_ratio": (right-x)/w, "height_ratio": (bottom-y)/h,
              "center_offset_x": (x+right)/(2*w)-.5, "center_offset_y": (y+bottom)/(2*h)-.5}
    if detail is not None:
        ratios["detail_ratio"] = detail
    if cfg.extra_checks or cfg.enable_lighting_check:
        patch = crop(img, bbox)
        gray = _gray(patch)
        ratios.update(face_brightness=float(gray.mean()), native_blur=check_blur(patch, 0))
        if gray.size < h*w:
            ratios["background_brightness"] = (cv2.mean(_gray(img))[0]*h*w - float(gray.sum()))/(h*w-gray.size)
    return {
        "region_metrics": ratios,
        "completed": completed, "passed": passed, "warnings": warnings,
        "code": first_code,
        "reasons": reasons,
        "checks": all_checks,
        "face": {
            "bbox": [float(x) for x in bbox],
            "det_score": float(det_score),
            "landmarks": [[float(x), float(y)] for x, y in kps],
            "pose": pose_vals,
        },
        "aligned": aligned,
    }


# ---------------------------------------------------------------------------
def quality_config() -> list[dict[str, Any]]:
    """Legacy import for clients of the original eight measurements."""
    return core_checks(_cfg)
