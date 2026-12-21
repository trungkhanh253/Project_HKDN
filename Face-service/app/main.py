"""Face Recognition Service: RetinaFace + ArcFace (512-d) + cosine matching (NumPy)."""
from __future__ import annotations

import logging
from dataclasses import replace
from contextlib import asynccontextmanager
from typing import Any, List, Optional
from .catalog import UNSUPPORTED, MESSAGES
from .validation.registry import core_checks, registry
from .validation.decision import enrich, explain
from .validation.quality import failure

import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Security, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.security import APIKeyHeader

import base64
import cv2 as _cv2

from .config import Settings
from .db import DuplicateFaceError, FaceStore, normalize_model_name
from .engine import FaceEngine, FaceResult, MultipleFacesError, NoFaceError
from .engine.align import AlignmentError
from .engine.image import decode_image, PixelLimitError
from .validation.session import Challenges, continuous
from .validation.policy import load_classifiers
from .validation.quality import assess_face
from .matching import EMBEDDING_DIM, batch_cosine_similarity, cosine_similarity, is_match
from .schemas import (QualityConfigResponse, ValidationResponse, EmbeddingResponse, EnrollResponse, FaceInfo, FaceSummary, IdentifyCandidate,
                      IdentifyResponse, MatchResponse)
from .validation.quality import validate_face_quality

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
    classifiers = load_classifiers(cfg)
    # Both public quality routes use the same server policy. Matching keeps its own rules.
    quality_policy = replace(
        cfg, required_checks=tuple(dict.fromkeys((*cfg.risks("QUALITY_ONLY"), *cfg.risks("STRICT")))),
        profile_checks={},
        max_roll_deg=cfg.max_roll_deg if cfg.quality_max_roll is None else cfg.quality_max_roll,
        max_yaw_deg=cfg.max_yaw_deg if cfg.quality_max_yaw is None else cfg.quality_max_yaw,
    )
    quality_rows = registry(quality_policy, classifiers, "STRICT")
    for row in quality_rows:
        row.pop("profiles", None)
    challenges = Challenges(cfg.session_ttl, cfg.session_limit)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = cfg
        app.state.engine = engine or FaceEngine(cfg)
        app.state.store = store or FaceStore(cfg.db_path, cfg.vector_ttl_seconds)
        log.info("Service sẵn sàng (detector=%s)", cfg.detector_backend)
        yield

    app = FastAPI(title="Face Recognition Service", version="1.0.0", lifespan=lifespan, docs_url=None)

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
        data = await file.read(cfg.max_upload_mb * 1024 * 1024 + 1)
        if not data:
            raise HTTPException(400, "File ảnh rỗng")
        if len(data) > cfg.max_upload_mb * 1024 * 1024:
            raise HTTPException(413, f"Ảnh vượt quá {cfg.max_upload_mb} MB")
        try:
            return decode_image(data, cfg.max_pixels)
        except PixelLimitError as e:
            raise HTTPException(413, "IMAGE_TOO_LARGE") from e
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    def run_extract(eng, img: np.ndarray, detector: Optional[str] = None, extract_192: bool = False,
                    model: Optional[str] = None, profile: str = "VERIFICATION") -> FaceResult:
        def validate(upright, face, aligned):
            policy = replace(cfg, active_required=False, quality_retake_first=False, min_detail_ratio=0)
            if profile == "ACTIVE":
                policy = replace(policy,
                                 required_checks=(*cfg.required_checks,
                                                  "liveness" if "liveness" in classifiers else "spoof"))
            result = assess_face(upright, face, policy, classifiers,
                                 "VERIFICATION" if profile == "ACTIVE" else profile, aligned)
            if not result["passed"]:
                raise HTTPException(_HTTP_STATUS.get(result["code"], 422), result["code"])

        enforce = (profile == "ACTIVE" or cfg.enforce_quality or cfg.enable_position_check
                   or cfg.enable_lighting_check or cfg.required_checks or cfg.profile_checks.get(profile))
        model_key = (model or "r50").strip().lower()
        if model_key not in ("r50", "mbf"):
            raise HTTPException(422, f"Model 512D không được hỗ trợ: '{model}'. Chỉ hỗ trợ 'r50' hoặc 'mbf'.")
        try:
            try:
                kwargs = {"validate": validate} if enforce else {}
                res = eng.extract(img, detector_backend=detector, extract_192=extract_192,
                                  model_name=model_key, **kwargs)
            except TypeError:
                if enforce:
                    raise HTTPException(503, "VALIDATION_UNAVAILABLE")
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
        r = run_extract(eng, await read_image(file, c), model=model, profile="ENROLLMENT")
        model_key = getattr(r, "model_name", normalize_model_name(model))
        try:
            threshold = _threshold_for_model(c, model_key, None) if c.duplicate_check else None
            rec = db.add(r.embedding, label, r.det_score, model=model_key, duplicate_threshold=threshold)
        except DuplicateFaceError as exc:
            raise HTTPException(409, "DUPLICATE_FACE") from exc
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
        thr = _threshold_for_model(c, ref.model, None)
        sim = cosine_similarity(ref.embedding, r.embedding)
        ok = is_match(sim, thr)
        return MatchResponse(result=_result_text(ok), match=int(ok), similarity=sim, distance=1 - sim,
                             threshold=thr, reference_id=face_id, face_b=_info(r), model=ref.model)

    @app.post("/v1/compare", response_model=MatchResponse, dependencies=[Depends(check_key)])
    async def compare(file_a: UploadFile = File(...), file_b: UploadFile = File(...),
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
        thr = _threshold_for_model(c, ma, None)
        sim = cosine_similarity(ra.embedding, rb.embedding)
        ok = is_match(sim, thr)
        return MatchResponse(result=_result_text(ok), match=int(ok), similarity=sim, distance=1 - sim,
                             threshold=thr, face_a=_info(ra), face_b=_info(rb), model=ma)

    @app.post("/v1/identify", response_model=IdentifyResponse, dependencies=[Depends(check_key)])
    async def identify(file: UploadFile = File(...), top_k: int = Form(5),
                       model: Optional[str] = Form(None, description="r50 (mặc định) hoặc mbf"),
                       eng=Depends(get_engine), db: FaceStore = Depends(get_store), c: Settings = Depends(get_cfg)):
        """1:N – tìm các vector giống nhất trong DB cùng model (1 phép nhân ma trận NumPy)."""
        try:
            model_key = normalize_model_name(model)
        except ValueError as e:
            raise HTTPException(422, str(e))
        r = run_extract(eng, await read_image(file, c), model=model_key, profile="IDENTIFICATION")
        actual_model = getattr(r, "model_name", model_key)
        thr = _threshold_for_model(c, actual_model, None)
        meta, mat = db.gallery(model=actual_model)
        sims = batch_cosine_similarity(r.embedding, mat)
        ranking = np.argsort(-sims)
        if (c.similarity_margin and len(ranking) > 1 and sims[ranking[0]] >= thr
                and sims[ranking[0]] - sims[ranking[1]] < c.similarity_margin):
            raise HTTPException(409, "AMBIGUOUS_MATCH")
        order = ranking[:max(1, min(top_k, 50))]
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
        "NO_FACE":        "Không phát hiện khuôn mặt người. Vui lòng chụp đúng một người.",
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

    _MESSAGES.update({
        "FACE_CROPPED": "Đưa toàn bộ khuôn mặt vào khung hình.",
        "FACE_OFF_CENTER": "Đưa mặt vào giữa khung hình.",
        "FACE_TOO_CLOSE": "Hãy lùi xa camera.",
        "UNEVEN_LIGHTING": "Điều chỉnh ánh sáng hai bên mặt.",
        "HEAVY_MAKEUP": "Lớp trang điểm có thể che đặc điểm khuôn mặt. Vui lòng chụp lại với khuôn mặt tự nhiên.",
        "MODEL_UNAVAILABLE": "Chưa có mô hình bắt buộc.",
        "MODEL_ERROR": "Không thể chạy mô hình.",
        "INCONCLUSIVE": "Cần xác minh bổ sung.",
    })
    _MESSAGES = {**MESSAGES, **_MESSAGES}
    _HTTP_STATUS: dict[str, int] = {
        "MISSING_FILE": 422, "UNSUPPORTED_FORMAT": 415, "INVALID_FILE_TYPE": 415,
        "MODEL_UNAVAILABLE": 503, "MODEL_ERROR": 503,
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
        if not checks or checks[0]["code"] in _EARLY_FAIL_CODES or checks[-1]["name"] == "detection":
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
        reasons.sort(key=lambda code: code != result["code"])

        payload: dict = {
            "success": result["passed"],
            "code":    result["code"],
            "message": _MESSAGES.get(result["code"], result["code"]),
            "reasons": reasons,
            "metrics": _build_metrics(checks),
        }
        if "FACE_OFF_CENTER" in reasons and payload["metrics"] is not None:
            region = result["region_metrics"]
            payload["metrics"].update(
                center_offset_x=region["center_offset_x"],
                center_offset_y=region["center_offset_y"],
                offset=next(c["value"] for c in checks if c["name"] == "offset"),
                max_face_center_offset=quality_policy.max_face_center_offset,
            )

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

    @app.get("/api/v1/faces/quality-config", summary="Xem tiêu chuẩn kiểm tra khuôn mặt",
             response_model=QualityConfigResponse, dependencies=[Depends(check_key)])
    def quality_config():
        """checks giữ 8 phép đo cũ. all_checks liệt kê điều kiện, đơn vị và trạng thái model."""
        c, rows = quality_policy, quality_rows
        return {
            "validation": validation_config(),
            "max_upload_mb": c.max_upload_mb,
            "allow_debug": c.allow_debug,
            "classifier_thresholds": {
                key: {"low": model.low, "high": model.high}
                for key, model in classifiers.items()
            },
            "checks": core_checks(c),
            "all_checks": rows,
            "profile": "STRICT", "version": "2.0",
            "unsupported_codes": UNSUPPORTED,
            "unsupported": {key:"NOT_SUPPORTED" for key in UNSUPPORTED},
            "ready": all(x["supported"] for x in rows if x["required"]),

        }

    @app.post("/api/v1/faces/liveness/start", include_in_schema=False, dependencies=[Depends(check_key)])
    def begin_challenge():
        if not {"liveness", "spoof"}.intersection(classifiers):
            raise HTTPException(503, "MODEL_UNAVAILABLE")
        try:
            token, direction = challenges.begin()
        except OverflowError:
            raise HTTPException(429, "SESSION_LIMIT")
        return dict(session_id=token, expires_in=cfg.session_ttl,
                    frames=["center", "image_left" if direction < 0 else "image_right", "center"])

    @app.post("/api/v1/faces/liveness", include_in_schema=False, dependencies=[Depends(check_key)])
    async def complete_challenge(session_id: str = Form(...), frames: List[UploadFile] = File(...),
                                 eng=Depends(get_engine)):
        direction = challenges.consume(session_id)
        if direction is None:
            raise HTTPException(410, "LIVENESS_SESSION_EXPIRED")
        if len(frames) != 3:
            raise HTTPException(422, "INCONCLUSIVE")
        vectors, offsets = [], []
        for frame in frames:
            result = run_extract(eng, await read_image(frame, cfg), profile="ACTIVE")
            points = np.asarray(result.landmarks)
            eyes = points[1] - points[0]
            if np.linalg.norm(eyes) == 0:
                raise HTTPException(422, "INCONCLUSIVE")
            delta = points[2] - points[:2].mean(axis=0)
            offsets.append(float(delta @ eyes / (eyes @ eyes)))
            vectors.append(result.embedding)
        if not continuous(vectors, offsets, direction, cfg.match_threshold, cfg.turn_ratio):
            raise HTTPException(422, "LIVENESS_FAILED")
        return {"code": "CHALLENGE_PASSED", "identity_verified": False}

    @app.get("/api/v1/faces/validation-config", include_in_schema=False, dependencies=[Depends(check_key)])
    def validation_config():
        return dict(enforce_quality=cfg.enforce_quality, max_pixels=cfg.max_pixels,
                    position=cfg.enable_position_check, lighting=cfg.enable_lighting_check,
                    area=[cfg.min_face_area_ratio, cfg.max_face_area_ratio],
                    edge=cfg.min_edge_margin, offset=cfg.max_face_center_offset,
                    lighting_delta=cfg.max_lighting_difference,
                    required=quality_policy.required_checks, profiles={},
                    retake_first=quality_policy.quality_retake_first,
                    loaded=sorted(classifiers), fail_fast=cfg.fail_fast)

    @app.post("/api/v2/faces/validate", include_in_schema=False, dependencies=[Depends(check_key)])
    @app.post("/api/v1/faces/validate", summary="Kiểm tra chất lượng ảnh khuôn mặt",
              response_model=ValidationResponse,
              responses={200: {"description":"Ảnh đạt chất lượng"},
                  401: {"description":"API key không hợp lệ"},
                  **{n: {"description": description, "content":{"application/json":{
                  "examples": {code: {"value": {"success": False, "code": code, "action": a,
                  "message": _MESSAGES[code], "reasons":[code], "metrics":None}}
                  for code, a in examples}}}} for n, description, examples in [
                  (400,"Ảnh lỗi",[("INVALID_IMAGE","RETAKE")]),
                  (413,"Vượt giới hạn",[("IMAGE_TOO_LARGE","RETAKE")]),
                  (415,"Định dạng không hợp lệ",[("UNSUPPORTED_FORMAT","RETAKE")]),
                  (422,"Ảnh không đạt chất lượng",[("MULTIPLE_FACES","RETAKE"),
                                       ("BAD_BRIGHTNESS","RETAKE"),
                                       ("BLURRY","RETAKE"),("SPOOF_DETECTED","REJECT"),
                                       ("INCONCLUSIVE","REVIEW"),("LIVENESS_REQUIRED","LIVENESS_REQUIRED")]),
                  (503,"Thiếu mô hình",[("MODEL_UNAVAILABLE","RETRY")])]}},
              dependencies=[Depends(check_key)])
    def validate_face(
        request: Request,
        file: Optional[UploadFile] = File(None, description="Một ảnh JPEG, PNG, BMP hoặc WebP tĩnh."),
        detailed: bool = Form(False, description="Thêm action, states và chỉ số nâng cao."),
        return_aligned: bool = Form(False),
        debug: bool = Form(False),
        debug_q: bool = Query(False, alias="debug", include_in_schema=False),
    ):
        """Gửi một ảnh qua file. Máy chủ tự áp dụng một bộ tiêu chuẩn chung.
        Chọn detailed để xem states, errors và hướng dẫn chụp lại. debug và return_aligned
        cần máy chủ cho phép. ACCEPT chỉ xác nhận chất lượng theo cấu hình, chưa xác minh danh tính."""
        legacy_v2 = request.scope["route"].path == "/api/v2/faces/validate"
        diagnostics = cfg.allow_debug and not legacy_v2
        limit = cfg.max_upload_mb * 1024 * 1024
        if file is None:
            result = failure("file")
        else:
            result = validate_face_quality(file.file.read(limit + 1), request.app.state.engine.detector,
                                           quality_policy, classifiers, "STRICT", file.filename, file.content_type)
        payload = _build_response(result, diagnostics and (debug or debug_q),
                                  diagnostics and return_aligned)
        payload["message"] = explain(result, quality_policy, _MESSAGES)
        if detailed or legacy_v2:
            enrich(payload, result, quality_rows, "STRICT", quality_policy, _MESSAGES)
        if file is None:
            payload["detail"] = [{"loc":["body","file"], "msg":"Field required", "type":"missing"}]
        if detailed or legacy_v2:
            ValidationResponse.model_validate(payload)
        status = _HTTP_STATUS.get(result["code"], 200 if result["passed"] else 422)
        return JSONResponse(status_code=status, content=payload)

    @app.get("/docs", include_in_schema=False)
    def swagger_docs(request: Request):
        root = request.scope.get("root_path", "").rstrip("/")
        page = get_swagger_ui_html(openapi_url=f"{root}/docs/openapi.json",
                                   title=f"{app.title} - Swagger UI")
        # Hide only the static response catalog. Keep Swagger's live response table.
        style = """<style>
        #operations-default-validate_face_api_v1_faces_validate_post .responses-inner > table.responses-table,
        #operations-default-validate_face_api_v1_faces_validate_post .responses-inner > div > h4:last-child {
            display: none;
        }
        </style>"""
        return HTMLResponse(page.body.decode().replace("</head>", style + "</head>"))

    @app.get("/docs/openapi.json", include_in_schema=False)
    def swagger_schema():
        # Filter only the UI copy. SDKs still receive every response from /openapi.json.
        from copy import deepcopy
        schema = deepcopy(app.openapi())
        operation = schema["paths"]["/api/v1/faces/quality-config"]["get"]
        operation["responses"] = {"200": operation["responses"]["200"]}
        return schema

    return app


app = create_app()
