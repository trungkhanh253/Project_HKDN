"""Face Recognition Service: RetinaFace + ArcFace (512-d) + cosine matching (NumPy)."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any, List, Optional

import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Security, UploadFile
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

import base64
import cv2 as _cv2

from .config import Settings
from .db import FaceStore, normalize_model_name
from .engine import FaceEngine, FaceResult, MultipleFacesError, NoFaceError
from .engine.align import AlignmentError
from .engine.image import decode_image
from .matching import EMBEDDING_DIM, batch_cosine_similarity, cosine_similarity, is_match
from .schemas import (EmbeddingResponse, EnrollResponse, FaceInfo, FaceSummary, IdentifyCandidate,
                      IdentifyResponse, MatchResponse)
from .validation.quality import quality_config, validate_face_quality

log = logging.getLogger("face-service")


# ---------------------------------------------------------------------------
# /api/v1/faces/validate — định dạng response
# ---------------------------------------------------------------------------

_MESSAGES: dict[str, str] = {
    "OK":               "Ảnh đạt yêu cầu chất lượng khuôn mặt.",
    "INVALID_IMAGE":    "Không đọc được ảnh. Vui lòng gửi file JPEG hoặc PNG hợp lệ.",
    "IMAGE_TOO_LARGE":  "Ảnh vượt quá dung lượng cho phép.",
    "NO_FACE":          "Không phát hiện khuôn mặt trong ảnh.",
    "MULTIPLE_FACES":   "Ảnh có nhiều hơn một khuôn mặt. Vui lòng chụp đúng một người.",
    "FACE_TOO_SMALL":   "Khuôn mặt quá nhỏ hoặc quá xa camera.",
    "LOW_DET_SCORE":    "Độ tin cậy phát hiện khuôn mặt quá thấp.",
    "POSE_ROLL":        "Ảnh bị nghiêng quá nhiều. Vui lòng giữ đầu thẳng.",
    "POSE_YAW":         "Khuôn mặt quay ngang quá nhiều. Vui lòng nhìn thẳng vào camera.",
    "POSE_PITCH":       "Khuôn mặt ngửa hoặc cúi quá nhiều. Vui lòng nhìn thẳng vào camera.",
    "BLURRY":           "Ảnh bị mờ. Vui lòng chụp lại trong điều kiện ánh sáng tốt hơn.",
    "BAD_BRIGHTNESS":   "Ảnh quá tối hoặc quá sáng. Vui lòng điều chỉnh ánh sáng.",
}

# Mã lỗi có HTTP status riêng; lỗi chất lượng khác → 422, đạt → 200.
_QUALITY_FAIL_STATUS: dict[str, int] = {
    "INVALID_IMAGE":  400,
    "IMAGE_TOO_LARGE": 413,
}

# Tên check (do validate_face_quality trả) → key trong "metrics", theo thứ tự pipeline.
_METRIC_KEYS: dict[str, str] = {
    "face_min_side": "face_size",
    "eye_distance":  "eye_dist",
    "det_score":     "det_score",
    "roll":          "roll",
    "yaw":           "yaw",
    "pitch":         "pitch",
    "blur":          "blur",
    "brightness":    "brightness",
}


def _early_fail_result(code: str, rule: str) -> dict[str, Any]:
    """Kết quả cùng dạng validate_face_quality cho lỗi bắt trước pipeline (rỗng/quá lớn)."""
    return {
        "passed": False, "code": code, "reasons": [code],
        "checks": [{"name": code.lower(), "passed": False, "value": None, "rule": rule, "code": code}],
        "face": None, "aligned": None,
    }


def _round(v: Any, ndigits: int) -> Optional[float]:
    """Làm tròn số; None/NaN/inf → None (JSON-safe)."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, ndigits) if np.isfinite(f) else None


def build_response(result: dict[str, Any], debug: bool = False,
                   return_aligned: bool = False) -> JSONResponse:
    code: str = result["code"]
    passed: bool = bool(result["passed"])
    face = result.get("face")

    metrics: Optional[dict[str, Optional[float]]] = None
    if face is not None:
        values = {c["name"]: c["value"] for c in result["checks"]}
        metrics = {key: _round(values.get(name), 2) for name, key in _METRIC_KEYS.items()}

    content: dict[str, Any] = {
        "success": passed,
        "code": code,
        "message": _MESSAGES.get(code, code),
        "reasons": list(dict.fromkeys(result["reasons"])),
        "metrics": metrics,
    }

    if debug:
        content["face"] = None if face is None else {
            "bbox": [_round(x, 1) for x in face["bbox"]],
            "det_score": _round(face["det_score"], 1),
            "landmarks": [[_round(x, 1), _round(y, 1)] for x, y in face["landmarks"]],
        }
        content["checks"] = result["checks"]

    aligned = result.get("aligned")
    if return_aligned and aligned is not None:
        ok, buf = _cv2.imencode(".jpg", aligned)
        if ok:
            content["aligned_jpeg_b64"] = base64.b64encode(buf.tobytes()).decode()

    status = _QUALITY_FAIL_STATUS.get(code, 200 if passed else 422)
    return JSONResponse(status_code=status, content=content)


def _result_text(matched: bool) -> str:
    return "Match" if matched else "0 Match"


def _threshold_for_model(c: Settings, model_key: str, override: Optional[float]) -> float:
    if override is not None:
        return override
    if model_key == "mbf":
        return float(getattr(c, "mbf_match_threshold", c.match_threshold))
    return float(c.match_threshold)


def _info(r: FaceResult) -> FaceInfo:
    return FaceInfo(bbox=r.bbox, landmarks=r.landmarks, det_score=r.det_score, face_count=r.face_count,
                    rotation_applied=r.rotation_applied, roll_degrees=r.roll_degrees)


def create_app(settings: Optional[Settings] = None, engine=None, store: Optional[FaceStore] = None) -> FastAPI:
    """`engine`/`store` có thể được truyền vào để test mà không cần model ONNX."""
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = cfg
        app.state.engine = engine or FaceEngine(cfg)
        app.state.store = store or FaceStore(cfg.db_path, cfg.vector_ttl_seconds)
        log.info("Service sẵn sàng (detector=%s)", cfg.detector_backend)
        yield

    app = FastAPI(title="Face Recognition Service", version="1.0.0", lifespan=lifespan)

    # ---- dependencies -------------------------------------------------------------
    api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def check_key(request: Request, key_header: Optional[str] = Security(api_key_header)):
        key = request.app.state.settings.api_key
        if key and key_header != key:
            raise HTTPException(401, "API key không hợp lệ")

    def get_engine(request: Request):
        return request.app.state.engine

    def get_store(request: Request) -> FaceStore:
        return request.app.state.store

    def get_cfg(request: Request) -> Settings:
        return request.app.state.settings

    async def read_image(file: UploadFile, cfg: Settings) -> np.ndarray:
        data = await file.read()
        if not data:
            raise HTTPException(400, "File ảnh rỗng")
        if len(data) > cfg.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"Ảnh vượt quá {cfg.max_upload_mb} MB")
        try:
            return decode_image(data)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    def run_extract(eng, img: np.ndarray, detector: Optional[str] = None, extract_192: bool = False,
                    model: Optional[str] = None) -> FaceResult:
        model_key = (model or "r50").strip().lower()
        if model_key not in ("r50", "mbf"):
            raise HTTPException(422, f"Model 512D không được hỗ trợ: '{model}'. Chỉ hỗ trợ 'r50' hoặc 'mbf'.")
        try:
            try:
                res = eng.extract(img, detector_backend=detector, extract_192=extract_192, model_name=model_key)
            except TypeError:
                if model_key != "r50":
                    raise HTTPException(422, f"Engine hiện tại chưa hỗ trợ lựa chọn model '{model_key}'.")
                try:
                    res = eng.extract(img, detector_backend=detector, extract_192=extract_192)
                except TypeError:
                    res = eng.extract(img)
        except (NoFaceError, AlignmentError, MultipleFacesError, ValueError, FileNotFoundError) as e:
            raise HTTPException(422, str(e))

        if getattr(res, "face_count", 1) > 1:
            raise HTTPException(422, f"Ảnh có nhiều hơn một khuôn mặt (phát hiện {res.face_count} khuôn mặt). Vui lòng chỉ chụp đúng một người.")
        if getattr(res, "face_count", 1) == 0:
            raise HTTPException(422, "Không phát hiện được khuôn mặt hợp lệ trong ảnh")
        return res

    # ---- endpoints ----------------------------------------------------------------
    @app.get("/health")
    def health(request: Request):
        return {"status": "ok", "dim": EMBEDDING_DIM, "detector": cfg.detector_backend,
                "threshold": cfg.match_threshold, "stored_vectors": request.app.state.store.count()}

    @app.post("/v1/embeddings", response_model=EmbeddingResponse, dependencies=[Depends(check_key)])
    async def embeddings(
        file: UploadFile = File(...),
        detector: Optional[str] = Query(None, description="retinaface hoặc scrfd"),
        include_192: bool = Query(True, description="Có xuất kèm vector 192 chiều không"),
        model: Optional[str] = Query(None, description="r50 (mặc định) hoặc mbf"),
        eng=Depends(get_engine),
        c: Settings = Depends(get_cfg),
    ):
        """ -> xuất vector 512 (ArcFace R50 hoặc MBF) và 192 (MobileFaceNet) cho RetinaFace / SCRFD."""
        r = run_extract(eng, await read_image(file, c), detector=detector, extract_192=include_192, model=model)
        v192 = r.embedding_192.tolist() if getattr(r, "embedding_192", None) is not None else None
        return EmbeddingResponse(
            dim=EMBEDDING_DIM,
            embedding=r.embedding.tolist(),
            face=_info(r),
            dim_192=192 if v192 is not None else None,
            embedding_192=v192,
            detector=getattr(r, "detector_name", c.detector_backend),
            model=getattr(r, "model_name", (model or "r50").strip().lower()),
        )

    @app.post("/v1/faces", response_model=EnrollResponse, dependencies=[Depends(check_key)])
    async def enroll(file: UploadFile = File(...), label: Optional[str] = Form(None),
                     return_embedding: bool = Form(False),
                     model: Optional[str] = Form(None, description="r50 (mặc định) hoặc mbf"),
                     eng=Depends(get_engine),
                     db: FaceStore = Depends(get_store), c: Settings = Depends(get_cfg)):
        """Bước 1: nhận ảnh người thứ nhất, sinh vector 512-d và lưu vào DB theo model."""
        r = run_extract(eng, await read_image(file, c), model=model)
        model_key = getattr(r, "model_name", normalize_model_name(model))
        try:
            rec = db.add(r.embedding, label, r.det_score, model=model_key)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return EnrollResponse(id=rec.id, label=label, dim=EMBEDDING_DIM,
                              embedding=r.embedding.tolist() if return_embedding else None,
                              face=_info(r), model=rec.model)

    @app.get("/v1/faces", response_model=List[FaceSummary], dependencies=[Depends(check_key)])
    def list_faces(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
                   model: Optional[str] = Query(None, description="Lọc theo model: r50 hoặc mbf"),
                   db: FaceStore = Depends(get_store)):
        try:
            model_key = normalize_model_name(model) if model is not None else None
        except ValueError as e:
            raise HTTPException(422, str(e))
        return [FaceSummary(id=x.id, label=x.label, det_score=x.det_score, created_at=x.created_at, model=x.model)
                for x in db.list(limit, offset, model=model_key)]

    @app.delete("/v1/faces/{face_id}", dependencies=[Depends(check_key)])
    def delete_face(face_id: str, db: FaceStore = Depends(get_store)):
        if not db.delete(face_id):
            raise HTTPException(404, "Không tìm thấy face_id")
        return {"deleted": face_id}

    @app.post("/v1/faces/{face_id}/match", response_model=MatchResponse, dependencies=[Depends(check_key)])
    async def match_with_stored(face_id: str, file: UploadFile = File(...),
                                threshold: Optional[float] = Form(None, description="Ngưỡng (mặc định theo model)"),
                                model: Optional[str] = Form(None, description="r50 (mặc định) hoặc mbf"),
                                eng=Depends(get_engine), db: FaceStore = Depends(get_store),
                                c: Settings = Depends(get_cfg)):
        """Bước 2: ảnh người thứ hai -> vector 512-d -> so khớp cùng model với vector đã lưu (face_id)."""
        try:
            query_model = normalize_model_name(model)
        except ValueError as e:
            raise HTTPException(422, str(e))
        ref = db.get(face_id)
        if ref is None:
            raise HTTPException(404, "Không tìm thấy face_id (có thể đã hết hạn)")
        if ref.model != query_model:
            raise HTTPException(
                422,
                f"Model không khớp: bản ghi '{face_id}' thuộc model '{ref.model}', "
                f"nhưng truy vấn đang dùng model '{query_model}'. Không được so khớp chéo model.",
            )
        r = run_extract(eng, await read_image(file, c), model=query_model)
        actual_model = getattr(r, "model_name", query_model)
        if actual_model != ref.model:
            raise HTTPException(
                422,
                f"Model không khớp: bản ghi '{face_id}' thuộc model '{ref.model}', nhận '{actual_model}'.",
            )
        thr = _threshold_for_model(c, ref.model, threshold)
        sim = cosine_similarity(ref.embedding, r.embedding)
        ok = is_match(sim, thr)
        return MatchResponse(result=_result_text(ok), match=int(ok), similarity=sim, distance=1 - sim,
                             threshold=thr, reference_id=face_id, face_b=_info(r), model=ref.model)

    @app.post("/v1/compare", response_model=MatchResponse, dependencies=[Depends(check_key)])
    async def compare(file_a: UploadFile = File(...), file_b: UploadFile = File(...),
                      threshold: Optional[float] = Form(None, description="Ngưỡng so khớp (mặc định theo model)"),
                      model: Optional[str] = Form(None, description="r50 (mặc định) hoặc mbf"),
                      eng=Depends(get_engine), c: Settings = Depends(get_cfg)):
        """So khớp trực tiếp 2 ảnh cùng model, không lưu DB."""
        try:
            model_key = normalize_model_name(model)
        except ValueError as e:
            raise HTTPException(422, str(e))
        ra = run_extract(eng, await read_image(file_a, c), model=model_key)
        rb = run_extract(eng, await read_image(file_b, c), model=model_key)
        ma = getattr(ra, "model_name", model_key)
        mb = getattr(rb, "model_name", model_key)
        if ma != mb:
            raise HTTPException(422, f"Model không khớp giữa 2 ảnh: '{ma}' vs '{mb}'.")
        thr = _threshold_for_model(c, ma, threshold)
        sim = cosine_similarity(ra.embedding, rb.embedding)
        ok = is_match(sim, thr)
        return MatchResponse(result=_result_text(ok), match=int(ok), similarity=sim, distance=1 - sim,
                             threshold=thr, face_a=_info(ra), face_b=_info(rb), model=ma)

    @app.post("/v1/identify", response_model=IdentifyResponse, dependencies=[Depends(check_key)])
    async def identify(file: UploadFile = File(...), top_k: int = Form(5),
                       threshold: Optional[float] = Form(None, description="Ngưỡng so khớp (mặc định theo model)"),
                       model: Optional[str] = Form(None, description="r50 (mặc định) hoặc mbf"),
                       eng=Depends(get_engine), db: FaceStore = Depends(get_store), c: Settings = Depends(get_cfg)):
        """1:N – tìm các vector giống nhất trong DB cùng model (1 phép nhân ma trận NumPy)."""
        try:
            model_key = normalize_model_name(model)
        except ValueError as e:
            raise HTTPException(422, str(e))
        r = run_extract(eng, await read_image(file, c), model=model_key)
        actual_model = getattr(r, "model_name", model_key)
        thr = _threshold_for_model(c, actual_model, threshold)
        meta, mat = db.gallery(model=actual_model)
        sims = batch_cosine_similarity(r.embedding, mat)
        order = np.argsort(-sims)[:max(1, min(top_k, 50))]
        cands = [IdentifyCandidate(id=meta[i][0], label=meta[i][1], similarity=float(sims[i]),
                                   match=int(is_match(float(sims[i]), thr))) for i in order]
        ok = bool(cands and cands[0].match)
        return IdentifyResponse(result=_result_text(ok), match=int(ok), threshold=thr, candidates=cands,
                                face=_info(r), model=actual_model)

    @app.exception_handler(Exception)
    async def unhandled(_, exc: Exception):
        log.exception("Lỗi không mong đợi")
        return JSONResponse(status_code=500, content={"detail": "Lỗi nội bộ của service"})

    # ---- /api/v1/faces/validate và /api/v1/faces/quality-config -------------------

    _MESSAGES: dict[str, str] = {
        "OK":             "Ảnh đạt yêu cầu chất lượng khuôn mặt.",
        "INVALID_IMAGE":  "Không đọc được ảnh. Vui lòng gửi file JPEG hoặc PNG hợp lệ.",
        "IMAGE_TOO_LARGE":"Ảnh vượt quá dung lượng cho phép.",
        "NO_FACE":        "Không phát hiện khuôn mặt trong ảnh.",
        "MULTIPLE_FACES": "Ảnh có nhiều hơn một khuôn mặt. Vui lòng chụp đúng một người.",
        "FACE_TOO_SMALL": "Khuôn mặt quá nhỏ hoặc quá xa camera.",
        "LOW_DET_SCORE":  "Độ tin cậy phát hiện khuôn mặt quá thấp.",
        "POSE_ROLL":      "Ảnh bị nghiêng quá nhiều. Vui lòng giữ đầu thẳng.",
        "POSE_YAW":       "Khuôn mặt quay ngang quá nhiều. Vui lòng nhìn thẳng vào camera.",
        "POSE_PITCH":     "Khuôn mặt ngửa hoặc cúi quá nhiều. Vui lòng nhìn thẳng vào camera.",
        "BLURRY":         "Ảnh bị mờ. Vui lòng chụp lại trong điều kiện ánh sáng tốt hơn.",
        "BAD_BRIGHTNESS": "Ảnh quá tối hoặc quá sáng. Vui lòng điều chỉnh ánh sáng.",
    }

    _EARLY_FAIL_CODES = {"INVALID_IMAGE", "IMAGE_TOO_LARGE", "NO_FACE", "MULTIPLE_FACES"}

    _HTTP_STATUS: dict[str, int] = {
        "INVALID_IMAGE":   400,
        "IMAGE_TOO_LARGE": 413,
    }

    # Tên check trong pipeline → key trong metrics
    _METRIC_KEY: dict[str, str] = {
        "face_min_side": "face_size",
        "eye_distance":  "eye_dist",
        "det_score":     "det_score",
        "roll":          "roll",
        "yaw":           "yaw",
        "pitch":         "pitch",
        "blur":          "blur",
        "brightness":    "brightness",
    }

    def _r2(v: Optional[float]) -> Optional[float]:
        return round(v, 2) if v is not None else None

    def _r1(v: Optional[float]) -> Optional[float]:
        return round(v, 1) if v is not None else None

    def _dedup(codes: list[str]) -> list[str]:
        """Loại trùng lặp, giữ thứ tự xuất hiện đầu tiên."""
        seen: set[str] = set()
        out: list[str] = []
        for c in codes:
            if c not in seen:
                seen.add(c)
                out.append(c)
        return out

    def _build_metrics(checks: list[dict]) -> Optional[dict]:
        """Dict phẳng {metric_key: value làm tròn 2dp}.
        Trả None khi fail sớm (checks rỗng hoặc chỉ có 1 entry fail sớm).
        """
        if not checks or checks[0]["code"] in _EARLY_FAIL_CODES:
            return None
        m: dict = {v: None for v in _METRIC_KEY.values()}
        for c in checks:
            key = _METRIC_KEY.get(c["name"])
            if key is not None:
                m[key] = _r2(c["value"])
        return m

    def _build_response(result: dict, debug: bool, return_aligned: bool) -> dict:
        checks: list[dict] = result.get("checks", [])
        reasons = _dedup([c["code"] for c in checks if not c["passed"]])

        payload: dict = {
            "success": result["passed"],
            "code":    result["code"],
            "message": _MESSAGES.get(result["code"], result["code"]),
            "reasons": reasons,
            "metrics": _build_metrics(checks),
        }

        # aligned_jpeg_b64 — chỉ khi return_aligned và có ảnh numpy
        if return_aligned and result.get("aligned") is not None:
            ok, buf = _cv2.imencode(".jpg", result["aligned"])
            if ok:
                payload["aligned_jpeg_b64"] = base64.b64encode(buf.tobytes()).decode()

        # debug — luôn thêm face và checks khi debug=True (face=None nếu fail sớm)
        if debug:
            fd = result.get("face")
            if fd is not None:
                payload["face"] = {
                    "bbox":      [_r1(x) for x in fd["bbox"]],
                    "det_score": _r1(fd["det_score"]),
                    "landmarks": [[_r1(x), _r1(y)] for x, y in fd["landmarks"]],
                }
            else:
                payload["face"] = None
            payload["checks"] = checks

        return payload

    @app.get("/api/v1/faces/quality-config", dependencies=[Depends(check_key)])
    def quality_config(request: Request):
        c: Settings = request.app.state.settings
        return {
            "checks": [
                {"name": "face_min_side", "metric": "face_size",  "code": "FACE_TOO_SMALL",
                 "rule": f">= {c.min_face_px} px",             "min": c.min_face_px,
                 "description": "Cạnh nhỏ nhất của bbox khuôn mặt (pixel)"},
                {"name": "eye_distance",  "metric": "eye_dist",   "code": "FACE_TOO_SMALL",
                 "rule": f">= {c.min_eye_dist_px} px",         "min": c.min_eye_dist_px,
                 "description": "Khoảng cách Euclid giữa tâm 2 mắt (pixel)"},
                {"name": "det_score",     "metric": "det_score",  "code": "LOW_DET_SCORE",
                 "rule": f">= {c.min_det_score}",              "min": c.min_det_score,
                 "description": "Độ tin cậy detector khuôn mặt (0–1)"},
                {"name": "roll",          "metric": "roll",       "code": "POSE_ROLL",
                 "rule": f"|roll| <= {c.max_roll_deg}°",        "max": c.max_roll_deg,
                 "description": "Góc nghiêng đầu trái/phải (độ), ước tính từ đường nối 2 mắt"},
                {"name": "yaw",           "metric": "yaw",        "code": "POSE_YAW",
                 "rule": f"|yaw| <= {c.max_yaw_deg}°",          "max": c.max_yaw_deg,
                 "description": "Góc quay mặt sang ngang (độ), ước tính từ vị trí mũi so với 2 mắt"},
                {"name": "pitch",         "metric": "pitch",      "code": "POSE_PITCH",
                 "rule": f"{c.min_pitch_ratio} <= pitch <= {c.max_pitch_ratio}",
                 "min": c.min_pitch_ratio, "max": c.max_pitch_ratio,
                 "description": ("Tỉ lệ vị trí mũi so với miệng (sau khi bù roll). "
                                 "Nhìn thẳng: mũi nằm giữa đường nối hai mắt và miệng.")},
                {"name": "blur",          "metric": "blur",       "code": "BLURRY",
                 "rule": f">= {c.min_blur_var:g} (Laplacian var)", "min": c.min_blur_var,
                 "description": "Phương sai Laplacian trên ảnh aligned 112×112 — đo độ sắc nét"},
                {"name": "brightness",    "metric": "brightness", "code": "BAD_BRIGHTNESS",
                 "rule": f"{c.min_brightness:g} <= brightness <= {c.max_brightness:g}",
                 "min": c.min_brightness, "max": c.max_brightness,
                 "description": "Cường độ sáng trung bình (grayscale 0–255) trên ảnh aligned 112×112"},
            ]
        }

    @app.post("/api/v1/faces/validate", dependencies=[Depends(check_key)])
    def validate_face(
        request: Request,
        file: UploadFile = File(...),
        return_aligned: bool = Form(False),
        debug: bool = Form(False),
        debug_q: bool = Query(False, alias="debug", include_in_schema=False),
    ):
        _debug = debug or debug_q
        cfg_obj: Settings = request.app.state.settings
        detector = request.app.state.engine.detector

        # --- Đọc bytes (sync context — dùng file.file trực tiếp) ---
        raw: bytes = file.file.read()

        if not raw:
            result: dict = {
                "passed": False, "code": "INVALID_IMAGE",
                "checks": [{"name": "invalid_image", "passed": False, "value": None,
                             "rule": "File không được rỗng", "code": "INVALID_IMAGE"}],
                "face": None, "aligned": None,
            }
            return JSONResponse(status_code=400,
                                content=_build_response(result, _debug, return_aligned))

        if len(raw) > cfg_obj.max_upload_mb * 1024 * 1024:
            result = {
                "passed": False, "code": "IMAGE_TOO_LARGE",
                "checks": [{"name": "image_too_large", "passed": False, "value": None,
                             "rule": f"<= {cfg_obj.max_upload_mb} MB", "code": "IMAGE_TOO_LARGE"}],
                "face": None, "aligned": None,
            }
            return JSONResponse(status_code=413,
                                content=_build_response(result, _debug, return_aligned))

        # --- Pipeline kiểm tra chất lượng ---
        result = validate_face_quality(raw, detector)
        code: str = result["code"]
        passed: bool = result["passed"]
        http_status = _HTTP_STATUS.get(code, 200 if passed else 422)

        return JSONResponse(
            status_code=http_status,
            content=_build_response(result, _debug, return_aligned),
        )

    return app


app = create_app()
