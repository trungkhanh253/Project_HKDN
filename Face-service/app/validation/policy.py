"""Server-owned quality policy. Optional classifiers consume aligned RGB faces."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import math

import cv2
import numpy as np
import onnxruntime as ort

from ..config import Settings

from time import perf_counter
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
import logging
from ..catalog import RISK
from .models import builtins, Shared
from .decision import mild_signal, gaze_advisory

CODES = {k: v[0] for k, v in RISK.items()}


def measure(image: np.ndarray, bbox: np.ndarray, aligned: np.ndarray, cfg: Settings) -> list[dict]:
    h, w = image.shape[:2]
    x, y, right, bottom = map(float, bbox)
    area = (right - x) * (bottom - y) / (w * h)
    offset = max(abs(x + right - w) / w, abs(y + bottom - h) / h) / 2
    edge = min(x / w, y / h, 1 - right / w, 1 - bottom / h)
    checks = []

    def record(name: str, code: str, value: float, limit: float, lower: bool) -> None:
        passed = value >= limit if lower else value <= limit
        checks.append(dict(name=name, code=code, value=value, passed=passed,
                           rule=f"{'>=' if lower else '<='} {limit}"))

    if cfg.enable_position_check:
        record("edge", "FACE_CROPPED", edge, cfg.min_edge_margin, True)
        record("min_area", "FACE_TOO_FAR", area, cfg.min_face_area_ratio, True)
        record("max_area", "FACE_TOO_CLOSE", area, cfg.max_face_area_ratio, False)
        record("offset", "FACE_OFF_CENTER", offset, cfg.max_face_center_offset, False)
    if cfg.enable_lighting_check:
        gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
        # Symmetric interior regions exclude most of the warp border.
        left, right_half = np.hsplit(gray[30:94, 20:92], 2)
        delta = float(abs(left.mean() - right_half.mean()))
        record("light_delta", "UNEVEN_LIGHTING", delta, cfg.max_lighting_difference, False)
    return checks


@dataclass
class Classifier:
    session: ort.InferenceSession
    low: float
    high: float
    size: tuple[int, int] = (112,112)
    color: str = "RGB"
    mean: tuple = (0,0,0)
    scale: tuple = (255,255,255)

    def score(self, aligned: np.ndarray) -> float:
        image = cv2.resize(aligned, self.size)
        if self.color == "RGB":
            image = image[:,:,::-1]
        tensor = ((image.astype(np.float32) - np.asarray(self.mean, np.float32)) /
                  np.asarray(self.scale, np.float32)).transpose(2,0,1)[None]
        outputs = self.session.run(None, {self.session.get_inputs()[0].name: tensor})
        if len(outputs) != 1:
            raise ValueError("Expected one risk output")
        value = float(outputs[0].item())
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Invalid risk probability")
        return value


def load_classifiers(cfg: Settings) -> dict[str, Classifier]:
    if not cfg.classifier_manifest:
        return builtins(cfg)
    manifest = json.loads(Path(cfg.classifier_manifest).read_text(encoding="utf8"))
    if not manifest:
        raise ValueError("Empty classifier manifest")
    loaded = builtins(cfg)
    for key, spec in manifest.items():
        low, high = float(spec["low"]), float(spec["high"])
        if key in loaded or key not in CODES or not 0 <= low <= high <= 1:
            raise ValueError("Invalid classifier policy")
        path = Path(cfg.models_dir) / spec["file"]
        if not path.is_file():
            continue
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
            raise ValueError("Classifier checksum mismatch")
        try:
            session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        except Exception:
            logging.getLogger(__name__).error("Cannot load classifier %s", key)
            continue
        w, h = spec.get("size", (112,112))
        color = spec.get("color", "RGB")
        mean, scale = spec.get("mean", [0]*3), spec.get("scale", [255]*3)
        if (not all(type(x) is int and 0 < x <= 2048 for x in (w,h)) or color not in ("RGB","BGR")
                or len(mean) != 3 or len(scale) != 3 or not np.isfinite([mean,scale]).all()
                or min(scale) <= 0 or len(session.get_inputs()) != 1 or len(session.get_outputs()) != 1):
            raise ValueError("Invalid ONNX preprocessing")
        inp = session.get_inputs()[0]
        if (inp.type != "tensor(float)" or len(inp.shape) != 4 or
                any(isinstance(d,int) and d != e for d,e in zip(inp.shape, [1,3,h,w]))):
            raise ValueError("Expected NCHW float32 model")
        loaded[key] = Classifier(session, low, high, (w,h), color, tuple(mean), tuple(scale))
    return loaded


_workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="quality")
_capacity = BoundedSemaphore(4)


def timed_inference(fn, image, milliseconds):
    # An expired native call can keep running. Bound both live tasks and queued image references.
    if not _capacity.acquire(blocking=False):
        raise RuntimeError("Quality inference busy")
    try:
        task = _workers.submit(fn, image)
    except Exception:
        _capacity.release()
        raise
    task.add_done_callback(lambda _: _capacity.release())
    return task.result(timeout=milliseconds/1000)


def no_face_code(img, cfg, models, profile):
    model = (models or {}).get("portrait")
    if isinstance(model, Shared) and "portrait" in cfg.risks(profile):
        try:
            scores = timed_inference(model.runner, img, cfg.inference_timeout_ms)
            if scores.get("subtype") in {"ANIMAL_DETECTED", "CARTOON_DETECTED", "STATUE_DETECTED"}:
                return scores["subtype"]
        except Exception:
            logging.getLogger(__name__).debug("No-face classification failed", exc_info=True)
    return "NO_FACE"


def classify(aligned: np.ndarray, cfg: Settings, models: dict[str, Classifier],
             profile: str, native=None, context=None, *, cover_only=False) -> list[dict]:
    checks = []
    cache = {}
    for name in cfg.risks(profile):
        if cover_only and name not in {"mask", "occlusion"}:
            continue
        code, value, passed, rule = "MODEL_UNAVAILABLE", None, False, "required"
        model = models.get(name)
        if model is not None:
            try:
                start = perf_counter()
                if isinstance(model, Shared):
                    if model.runner not in cache:
                        cache[model.runner] = None
                        region = native if native is not None else aligned
                        if context is not None and (name == "portrait" or (name == "occlusion" and cfg.screen_occlusion) or
                                (cfg.screen_edits and name in {"composite", "manipulation", "synthetic"})):
                            region = context
                        scores = timed_inference(model.runner, region, cfg.inference_timeout_ms)
                        if (perf_counter() - start)*1000 <= cfg.inference_timeout_ms:
                            cache[model.runner] = scores
                    scores = cache[model.runner]
                    if scores is None:
                        raise RuntimeError("Inference failed")
                    if name not in scores:
                        raise LookupError("No reliable landmarks")
                    value = scores[name]
                    if name == "composite" and cfg.screen_edits and native is not None:
                        from .portrait import split_seam
                        if split_seam(native) >= .50:
                            value = max(value, model.high)
                else:
                    value = timed_inference(model.score, aligned, cfg.inference_timeout_ms)
                if (perf_counter() - start)*1000 > cfg.inference_timeout_ms or not 0 <= value <= 1:
                    raise ValueError("Invalid inference")
                logging.getLogger(__name__).debug("check=%s ms=%.2f", name, (perf_counter()-start)*1000)
                passed = bool(value < model.low)
                rule = f"< {model.low}, reject >= {model.high}" if name != "portrait" else f"< {model.low}, review >= {model.high}"
                code = CODES[name] if passed or value >= model.high else "INCONCLUSIVE"
                if name == "occlusion" and cfg.screen_occlusion and isinstance(model, Shared) and value >= model.high:
                    code = scores.get("cover_type", code)
                elif name == "occlusion" and cfg.screen_occlusion and native is not None:
                    from .portrait import lower_face_barrier
                    if lower_face_barrier(native):
                        code, passed = "FACE_OCCLUDED", False
                        rule = "lower face must be visible"
            except LookupError:
                code = "INCONCLUSIVE"
            except Exception:
                value, code = None, "MODEL_ERROR"
        if name == "gaze" and value is not None:
            rule = f"warning >= {model.low}"
        checks.append(dict(name=name, code=code, value=value, passed=passed, rule=rule))
        advisory = gaze_advisory(name, code) or (
            code == "INCONCLUSIVE" and value is not None and mild_signal(cfg, name, model))
        if not passed and cfg.fail_fast and not advisory:
            break
    # A painted face can also trigger the mask detector. Only qualify an existing
    # rejection, never use this secondary signal to accept or verify a face.
    portrait = models.get("portrait")
    if (cfg.quality_retake_first and isinstance(portrait, Shared)
            and any(c["code"] == "PORTRAIT_REVIEW" and not c["passed"] for c in checks)):
        evidence = cache.get(portrait.runner) or {}
        if evidence.get("paint", 0) > .5:
            for row in checks:
                if row["code"] == "MASK_DETECTED" and not row["passed"]:
                    row["code"] = "FACE_COVER_OR_PAINT"
    if cfg.screen_occlusion:
        failed = {c["name"]: c for c in checks if not c["passed"]}
        mask = failed.get("mask")
        cover = failed.get("occlusion", {}).get("code")
        if (mask and mask["code"] == "MASK_DETECTED" and cover != "MASK_DETECTED"
                and cover not in (None, "INCONCLUSIVE", "MODEL_ERROR", "MODEL_UNAVAILABLE")):
            mask["code"] = "FACE_OCCLUDED"
    if isinstance(portrait, Shared):
        category = (cache.get(portrait.runner) or {}).get("subtype")
        for row in checks:
            if category and row["code"] == "PORTRAIT_REVIEW" and not row["passed"]:
                row["code"] = category
    return checks
