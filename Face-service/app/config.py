"""Cấu hình service, đọc từ biến môi trường (xem README)."""
from __future__ import annotations

import os
import json
import math
from .catalog import LIMITS, FLAGS, RISK, MESH, PROFILES
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _flag(name: str, default: str = "0") -> bool:
    raw = _env(name, default).lower()
    if raw not in ("true", "false", "1", "0"):
        raise ValueError(name)
    return raw in ("true", "1")


@dataclass(frozen=True)
class Settings:
    session_ttl: int = field(default_factory=lambda: int(_env("LIVENESS_TTL", "60")))
    session_limit: int = field(default_factory=lambda: int(_env("LIVENESS_LIMIT", "256")))
    turn_ratio: float = field(default_factory=lambda: float(_env("LIVENESS_TURN_RATIO", "0.15")))
    max_pixels: int = field(default_factory=lambda: int(_env("MAX_IMAGE_PIXELS", "25000000")))
    enforce_quality: bool = field(default_factory=lambda: _flag("ENFORCE_QUALITY"))
    enable_position_check: bool = field(default_factory=lambda: _flag("ENABLE_POSITION_CHECK"))
    enable_lighting_check: bool = field(default_factory=lambda: _flag("ENABLE_LIGHTING_CHECK"))
    fail_fast: bool = field(default_factory=lambda: _flag("VALIDATION_FAIL_FAST"))
    allow_debug: bool = field(default_factory=lambda: _flag("ALLOW_VALIDATION_DEBUG", "1"))
    min_face_area_ratio: float = field(default_factory=lambda: float(_env("MIN_FACE_AREA_RATIO", "0.03")))
    max_face_area_ratio: float = field(default_factory=lambda: float(_env("MAX_FACE_AREA_RATIO", "0.85")))
    max_face_center_offset: float = field(default_factory=lambda: float(_env("MAX_FACE_CENTER_OFFSET", "0.25")))
    min_edge_margin: float = field(default_factory=lambda: float(_env("MIN_EDGE_MARGIN", "0.01")))
    max_lighting_difference: float = field(default_factory=lambda: float(_env("MAX_LIGHTING_DIFFERENCE", "50")))
    classifier_manifest: str = field(default_factory=lambda: _env("CLASSIFIER_MANIFEST", ""))
    required_checks: tuple[str, ...] = field(default_factory=lambda: tuple(
        s.strip() for s in _env("REQUIRED_CHECKS", "").split(",") if s.strip()))
    profile_checks: dict = field(default_factory=lambda: json.loads(_env("PROFILE_CHECKS", "{}")))
    similarity_margin: float = field(default_factory=lambda: float(_env("MIN_SIMILARITY_MARGIN", "0")))
    duplicate_check: bool = field(default_factory=lambda: _flag("ENABLE_DUPLICATE_CHECK"))

    warning_checks: tuple[str, ...] = field(default_factory=lambda: tuple(
        n.strip() for n in _env("QUALITY_WARNINGS", "").split(",") if n.strip()))
    extra_checks: tuple[str, ...] = field(default_factory=lambda: tuple(
        n for n in (*LIMITS, *FLAGS) if _flag(f"ENABLE_{n.upper()}_CHECK")))
    thresholds: dict = field(default_factory=lambda: json.loads(_env("QUALITY_THRESHOLDS", "{}")))
    mesh_path: str = field(default_factory=lambda: _env("FACE_LANDMARKER_PATH", ""))
    quality_max_roll: float | None = field(default_factory=lambda: (
        float(os.environ["QUALITY_MAX_ROLL_DEG"]) if "QUALITY_MAX_ROLL_DEG" in os.environ else None))
    quality_max_yaw: float | None = field(default_factory=lambda: (
        float(os.environ["QUALITY_MAX_YAW_DEG"]) if "QUALITY_MAX_YAW_DEG" in os.environ else None))
    quality_retake_first: bool = field(default_factory=lambda: _flag("QUALITY_RETAKE_FIRST"))
    min_detail_ratio: float = field(default_factory=lambda: float(_env("MIN_DETAIL_RATIO", "0")))
    portrait_dir: str = field(default_factory=lambda: _env("PORTRAIT_MODEL_DIR", ""))
    screen_edits: bool = field(default_factory=lambda: _flag("SCREEN_FACE_EDITS"))
    screen_occlusion: bool = field(default_factory=lambda: _flag("SCREEN_OCCLUSION"))
    portrait_low: float = field(default_factory=lambda: float(_env("PORTRAIT_REVIEW_LOW", "0.504")))
    portrait_high: float = field(default_factory=lambda: float(_env("PORTRAIT_REVIEW_HIGH", "0.507")))
    mask_dir: str = field(default_factory=lambda: _env("MASK_MODEL_DIR", ""))
    pad_path: str = field(default_factory=lambda: _env("ANTI_SPOOF_PATH", ""))
    active_required: bool = field(default_factory=lambda: _flag("REQUIRE_ACTIVE_LIVENESS"))
    inference_timeout_ms: int = field(default_factory=lambda: int(_env("QUALITY_TIMEOUT_MS", "5000")))

    def bounds(self, name):
        lo, hi = LIMITS[name][3:]
        value = self.thresholds.get(name)
        return (lo, hi) if value is None else ((value, None) if lo is not None else (None, value))

    def risks(self, profile):
        return tuple(dict.fromkeys((*self.required_checks, *self.profile_checks.get(profile, ()))))

    def __post_init__(self) -> None:
        allowed = {*PROFILES, "IDENTIFICATION"}
        if not isinstance(self.profile_checks, dict) or set(self.profile_checks) - allowed:
            raise ValueError("Invalid profile")
        for names in self.profile_checks.values():
            if not isinstance(names, list) or not all(isinstance(x, str) and x for x in names):
                raise ValueError("Invalid profile checks")
        if set(self.warning_checks) - (set(self.extra_checks) & set(LIMITS) - {"resolution","aspect"}):
            raise ValueError("Warnings require enabled native face measurements")
        if (set(self.required_checks) - set(RISK) or any(set(v) - set(RISK) for v in self.profile_checks.values())
                or set(self.extra_checks) - {*FLAGS, *LIMITS}):
            raise ValueError("Unknown check")
        if not isinstance(self.thresholds, dict) or set(self.thresholds) - {*LIMITS, *MESH, "mask", "spoof"}:
            raise ValueError("Unknown threshold")
        for name, value in self.thresholds.items():
            upper = 1 if name in RISK or name in ("shadow", "highlight") else 1e9
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not 0 < value <= upper or (name == "aspect" and value < 1)):
                raise ValueError(f"Invalid threshold {name}")
        if ((self.quality_max_roll is not None and not 0 <= self.quality_max_roll <= 180)
                or (self.quality_max_yaw is not None and not 0 <= self.quality_max_yaw <= 90)):
            raise ValueError("Invalid quality pose thresholds")
        if not 0 <= self.min_detail_ratio <= 1:
            raise ValueError("Invalid detail threshold")
        if not 0 < self.portrait_low <= self.portrait_high <= 1:
            raise ValueError("Invalid portrait screening thresholds")
        if not (self.inference_timeout_ms > 0 and self.min_face_px > 0 and 0 < self.min_eye_dist_px < math.inf
                and 0 <= self.min_det_score <= 1 and 0 <= self.max_roll_deg <= 180
                and 0 <= self.max_yaw_deg <= 90 and 0 <= self.min_pitch_ratio < self.max_pitch_ratio <= 1
                and 0 <= self.min_blur_var < math.inf and 0 <= self.min_brightness <= self.max_brightness <= 255):
            raise ValueError("Invalid base quality thresholds")
        if not (self.session_ttl > 0 and self.session_limit > 0 and 0 < self.turn_ratio < 1
                and 0 <= self.min_face_area_ratio < self.max_face_area_ratio <= 1
                and 0 <= self.max_face_center_offset <= .5 and 0 <= self.min_edge_margin < .5
                and 0 <= self.max_lighting_difference <= 255 and 0 <= self.similarity_margin <= 2
                and self.max_pixels > 0 and self.max_upload_mb >= 0):
            raise ValueError("Invalid validation limits")

    models_dir: str = field(default_factory=lambda: _env("MODELS_DIR", "models"))
    # "retinaface" (mặc định, theo yêu cầu) hoặc "scrfd" (det_10g.onnx trong gói buffalo_l)
    detector_backend: str = field(default_factory=lambda: _env("DETECTOR_BACKEND", "retinaface").lower())
    retinaface_model: str = field(default_factory=lambda: _env("RETINAFACE_MODEL", "retinaface.onnx"))
    scrfd_model: str = field(default_factory=lambda: _env("SCRFD_MODEL", "det_10g.onnx"))
    arcface_model: str = field(default_factory=lambda: _env("ARCFACE_MODEL", "w600k_r50.onnx"))
    arcface_mbf_model: str = field(default_factory=lambda: _env("ARCFACE_MBF_MODEL", "w600k_mbf.onnx"))
    mobilefacenet_model: str = field(default_factory=lambda: _env("MOBILEFACENET_MODEL", "mobile_face_net.tflite"))

    # onnxruntime providers, ví dụ "CUDAExecutionProvider,CPUExecutionProvider"
    providers: str = field(default_factory=lambda: _env("ORT_PROVIDERS", "CPUExecutionProvider"))

    det_score_threshold: float = field(default_factory=lambda: float(_env("DET_SCORE_THRESHOLD", "0.5")))
    det_nms_threshold: float = field(default_factory=lambda: float(_env("DET_NMS_THRESHOLD", "0.4")))
    det_input_size: int = field(default_factory=lambda: int(_env("DET_INPUT_SIZE", "640")))
    min_face_size: int = field(default_factory=lambda: int(_env("MIN_FACE_SIZE", "40")))

    # Ngưỡng cosine similarity cho ArcFace w600k_r50  kết quả từ file test calibration_result_512.json)
    match_threshold: float = field(default_factory=lambda: float(_env("MATCH_THRESHOLD", "0.40")))
    # Ngưỡng tạm thời cho ArcFace w600k_mbf (chưa hiệu chỉnh benchmark độc lập, không mặc định tối ưu)
    mbf_match_threshold: float = field(default_factory=lambda: float(_env("MBF_MATCH_THRESHOLD", "0.40")))

    db_path: str = field(default_factory=lambda: _env("DB_PATH", "data/faces.db"))
    # >0: tự xoá vector sau N giây (lưu "tạm thời"); 0: giữ đến khi xoá thủ công
    vector_ttl_seconds: int = field(default_factory=lambda: int(_env("VECTOR_TTL_SECONDS", "0")))

    max_upload_mb: int = field(default_factory=lambda: int(_env("MAX_UPLOAD_MB", "10")))
    api_key: str = field(default_factory=lambda: _env("API_KEY", ""))  # rỗng = không bắt buộc

    # --- Ngưỡng kiểm tra chất lượng khuôn mặt (geometry + pose) ---
    min_face_px: int = field(default_factory=lambda: int(_env("MIN_FACE_PX", "64")))
    min_eye_dist_px: float = field(default_factory=lambda: float(_env("MIN_EYE_DIST_PX", "20")))
    min_det_score: float = field(default_factory=lambda: float(_env("MIN_DET_SCORE", "0.6")))
    max_roll_deg: float = field(default_factory=lambda: float(_env("MAX_ROLL_DEG", "45")))
    max_yaw_deg: float = field(default_factory=lambda: float(_env("MAX_YAW_DEG", "30")))
    min_pitch_ratio: float = field(default_factory=lambda: float(_env("MIN_PITCH_RATIO", "0.30")))
    max_pitch_ratio: float = field(default_factory=lambda: float(_env("MAX_PITCH_RATIO", "0.72")))

    # --- Ngưỡng chất lượng ảnh (đo trên ảnh aligned 112x112) ---
    # Độ sắc nét: phương sai Laplacian của ảnh xám, đạt khi >= MIN_BLUR_VAR
    min_blur_var: float = field(default_factory=lambda: float(_env("MIN_BLUR_VAR", "100")))
    # Độ sáng: trung bình ảnh xám [0, 255], đạt khi MIN_BRIGHTNESS <= x <= MAX_BRIGHTNESS
    min_brightness: float = field(default_factory=lambda: float(_env("MIN_BRIGHTNESS", "40")))
    max_brightness: float = field(default_factory=lambda: float(_env("MAX_BRIGHTNESS", "220")))
