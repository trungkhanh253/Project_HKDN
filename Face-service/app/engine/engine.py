"""Pipeline: ảnh -> (EXIF + tự xoay) -> RetinaFace -> căn thẳng -> ArcFace 512-d."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional

import cv2
import numpy as np

from ..config import Settings
from .align import align_face, roll_angle_degrees
from .arcface import ArcFaceRecognizer
from .mbf import MbfRecognizer
from .mobilefacenet import MOBILEFACENET_DIM, MobileFaceNetRecognizer
from .retinaface import RetinaFaceDetector
from .scrfd import ScrfdDetector
from .types import DetectedFace

# Thử lần lượt các hướng xoay nếu không thấy mặt (ảnh chụp ngang/ngược, mất EXIF)
_ROTATIONS = [
    (0, None),
    (90, cv2.ROTATE_90_CLOCKWISE),
    (180, cv2.ROTATE_180),
    (270, cv2.ROTATE_90_COUNTERCLOCKWISE),
]


SUPPORTED_DETECTORS = ("retinaface", "scrfd")


def normalize_detector_name(name: Optional[str], default: str = "retinaface") -> str:
    """Chuẩn hóa và xác thực tên detector; chỉ chấp nhận retinaface hoặc scrfd."""
    raw = default if name is None else name
    key = raw.strip().lower() if isinstance(raw, str) else ""
    if key not in SUPPORTED_DETECTORS:
        supported = ", ".join(SUPPORTED_DETECTORS)
        raise ValueError(f"Unsupported detector: '{name}'. Supported values: {supported}")
    return key


class NoFaceError(Exception):
    pass


class MultipleFacesError(Exception):
    def __init__(self, count: int, message: Optional[str] = None):
        self.count = count
        super().__init__(message or f"Ảnh có nhiều hơn một khuôn mặt (phát hiện {count} khuôn mặt). Vui lòng chỉ chụp đúng một người.")


@dataclass
class FaceResult:
    embedding: np.ndarray       # (512,) float32, L2-normalized
    bbox: List[float]           # ảnh sau EXIF + xoay thử, trước crop/alignment
    landmarks: List[List[float]]
    det_score: float
    face_count: int
    rotation_applied: int       # 0/90/180/270 chiều kim đồng hồ, sau EXIF
    roll_degrees: float         # góc đường nối hai mắt trước alignment, sau xoay thử
    aligned: Optional[np.ndarray] = None  # ảnh mặt 112x112 (BGR)
    embedding_192: Optional[np.ndarray] = None  # (192,) float32, L2-normalized từ MobileFaceNet
    detector_name: str = "retinaface"
    model_name: str = "r50"
    pose_warnings: tuple[dict, ...] = ()


class FaceEngine:
    def __init__(self, settings: Settings):
        self.s = settings
        self.providers = [p.strip() for p in settings.providers.split(",") if p.strip()]
        d = settings.models_dir
        self._detectors = {}

        # Khởi tạo detector mặc định (retinaface hoặc scrfd)
        self.detector = self._init_detector(settings.detector_backend)

        # Bộ trích xuất ArcFace (512 chiều, mặc định R50)
        self.recognizer = ArcFaceRecognizer(os.path.join(d, settings.arcface_model), self.providers)
        self._recognizers = {"r50": self.recognizer}

        # Bộ trích xuất MBF (512 chiều, tùy chọn độc lập)
        mbf_file = os.path.join(d, getattr(settings, "arcface_mbf_model", "w600k_mbf.onnx"))
        if os.path.exists(mbf_file):
            self._recognizers["mbf"] = MbfRecognizer(mbf_file, self.providers)

        # Bộ trích xuất MobileFaceNet (192 chiều)
        mfn_file = os.path.join(d, getattr(settings, "mobilefacenet_model", "mobile_face_net.tflite"))
        if os.path.exists(mfn_file):
            self.mobilefacenet = MobileFaceNetRecognizer(mfn_file)
        else:
            self.mobilefacenet = None

    def _init_detector(self, name: Optional[str]):
        key = normalize_detector_name(name, default=getattr(self.s, "detector_backend", "retinaface"))
        if key in self._detectors:
            return self._detectors[key]
        d = self.s.models_dir
        if key == "scrfd":
            det = ScrfdDetector(os.path.join(d, self.s.scrfd_model), self.providers,
                                self.s.det_score_threshold, self.s.det_nms_threshold,
                                self.s.det_input_size)
        else:
            det = RetinaFaceDetector(os.path.join(d, self.s.retinaface_model), self.providers,
                                     self.s.det_score_threshold, self.s.det_nms_threshold,
                                     self.s.det_input_size)
        self._detectors[key] = det
        return det

    def _init_recognizer(self, name: Optional[str] = None):
        key = (name or "r50").strip().lower()
        if key not in ("r50", "mbf"):
            raise ValueError(f"Model 512D không được hỗ trợ: '{name}'. Chỉ hỗ trợ 'r50' hoặc 'mbf'.")
        if key == "r50":
            rec = getattr(self, "recognizer", None)
            if rec is not None:
                return rec
        recs = getattr(self, "_recognizers", None)
        if recs is None:
            recs = {}
            self._recognizers = recs
        if key in recs:
            return recs[key]
        d = self.s.models_dir
        providers = getattr(self, "providers", None) or [
            p.strip() for p in self.s.providers.split(",") if p.strip()
        ]
        if key == "mbf":
            mbf_path = os.path.join(d, getattr(self.s, "arcface_mbf_model", "w600k_mbf.onnx"))
            rec = MbfRecognizer(mbf_path, providers)
        else:
            rec = ArcFaceRecognizer(os.path.join(d, self.s.arcface_model), providers)
        recs[key] = rec
        return rec

    # -- phát hiện + xoay thẳng ảnh -----------------------------------------------------
    def _detect_upright(self, img: np.ndarray, detector=None, strict: bool = False) -> tuple[np.ndarray, List[DetectedFace], int]:
        """First size-valid orientation, clockwise relative to EXIF-decoded pixels.

        Detect on each rotated candidate, so boxes/landmarks already refer to
        that candidate. Each rotation starts from img, never the last candidate.
        """
        det = detector or getattr(self, "detector", None)
        if det is None:
            det = self._init_detector(self.s.detector_backend)

        for angle, code in _ROTATIONS:
            cand = img if code is None else cv2.rotate(img, code)
            faces = [f for f in det.detect(cand) if strict or f.size >= self.s.min_face_size]
            if faces:
                return cand, faces, angle
        raise NoFaceError("Không phát hiện được khuôn mặt hợp lệ trong ảnh")

    @staticmethod
    def _pick_main(faces: List[DetectedFace]) -> DetectedFace:
        if len(faces) > 1:
            raise MultipleFacesError(len(faces))
        if not faces:
            raise NoFaceError("Không phát hiện được khuôn mặt hợp lệ trong ảnh")
        return faces[0]

    def extract(self, img_bgr: np.ndarray, keep_aligned: bool = False,
                detector_backend: Optional[str] = None,
                extract_192: bool = False,
                model_name: Optional[str] = None, validate=None) -> FaceResult:
        rec_key = (model_name or "r50").strip().lower()
        rec = self._init_recognizer(rec_key)
        default_det = getattr(self.s, "detector_backend", "retinaface")
        det_name = normalize_detector_name(detector_backend, default=default_det)
        det = self._init_detector(det_name) if detector_backend is not None else getattr(self, "detector", None)

        upright, faces, angle = self._detect_upright(img_bgr, detector=det, strict=validate is not None)
        if len(faces) > 1:
            raise MultipleFacesError(len(faces))
        face = faces[0]
        aligned = align_face(upright, face.kps, 112)
        if validate is not None:
            validate(upright, face, aligned)
        emb = rec.embed(aligned)

        emb_192 = None
        if extract_192 and getattr(self, "mobilefacenet", None) is not None:
            emb_192 = self.mobilefacenet.embed(aligned)

        return FaceResult(
            embedding=emb,
            bbox=[float(x) for x in face.bbox],
            landmarks=[[float(x), float(y)] for x, y in face.kps],
            det_score=face.score,
            face_count=len(faces),
            rotation_applied=angle,
            roll_degrees=roll_angle_degrees(face.kps),
            aligned=aligned if keep_aligned else None,
            embedding_192=emb_192,
            detector_name=det_name,
            model_name=rec_key,
        )

    def extract_both(self, img_bgr: np.ndarray, detector_backend: Optional[str] = None,
                     keep_aligned: bool = False) -> FaceResult:
        """Trích xuất đồng thời cả 2 vector 512 (ArcFace) và 192 (MobileFaceNet)."""
        return self.extract(img_bgr, keep_aligned=keep_aligned, detector_backend=detector_backend, extract_192=True)
