"""Integration tests cho POST /api/v1/faces/validate và GET /api/v1/faces/quality-config.

Không cần model ONNX thật: detector giả (FakeDetector) trả về kết quả cài sẵn theo kịch bản.
Toàn bộ pipeline validate_face_quality chạy thật; chỉ bước ONNX inference bị mock.

Schema response mặc định: {success, code, message, reasons, metrics}.
debug=true thêm {face, checks}; return_aligned=true thêm aligned_jpeg_b64.
"""
from __future__ import annotations

import base64
import io
import json
import math
from typing import List, Optional

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import FaceStore  # noqa: E402
from app.engine import FaceResult, NoFaceError  # noqa: E402
from app.engine.align import ARCFACE_TEMPLATE  # noqa: E402
from app.engine.types import DetectedFace  # noqa: E402
from app.main import build_response, create_app  # noqa: E402
from app.matching import l2_normalize  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers — tạo ảnh PNG bytes tổng hợp
# ---------------------------------------------------------------------------

TEMPLATE = ARCFACE_TEMPLATE  # (5,2) ArcFace chuẩn 112x112


def _png(value: int = 128, size: int = 160) -> bytes:
    """Ảnh màu đồng nhất BGR=value, kích thước size×size."""
    ok, buf = cv2.imencode(".png", np.full((size, size, 3), value, np.uint8))
    assert ok
    return buf.tobytes()


def _blurry_png(size: int = 160) -> bytes:
    """Ảnh hoàn toàn đồng nhất (Laplacian variance = 0 → chắc chắn BLURRY)."""
    return _png(128, size)


def _dark_png() -> bytes:
    """Ảnh tối (giá trị pixel = 5 < ngưỡng 40)."""
    return _png(5)


def _bright_png() -> bytes:
    """Ảnh sáng (giá trị pixel = 250 > ngưỡng 220)."""
    return _png(250)


def _mid_brightness_sharp_png(size: int = 160) -> bytes:
    """Ảnh sắc nét, độ sáng trung bình (~100), dùng cho ảnh PASS."""
    board = ((np.indices((size, size)).sum(axis=0) // 4 % 2) * 60 + 70).astype(np.uint8)
    bgr = cv2.cvtColor(board, cv2.COLOR_GRAY2BGR)
    ok, buf = cv2.imencode(".png", bgr)
    assert ok
    return buf.tobytes()


# ---------------------------------------------------------------------------
# Fake detector / engine — điều khiển kết quả detect() trong /validate pipeline
# ---------------------------------------------------------------------------

class FakeDetector:
    """Detector mock; faces là list[DetectedFace] trả về khi gọi detect()."""

    def __init__(self, faces: List[DetectedFace]):
        self._faces = faces

    def detect(self, image: np.ndarray) -> List[DetectedFace]:
        return list(self._faces)


def _make_face(
    bbox=(10, 10, 110, 110),
    score: float = 0.95,
    kps: Optional[np.ndarray] = None,
) -> DetectedFace:
    if kps is None:
        # Scale template vào ảnh 160×160 (template gốc 112×112, scale ~1.4)
        kps = (TEMPLATE * 1.4).astype(np.float32)
    return DetectedFace(np.array(bbox, np.float32), score, kps)


def _yaw_fail_face(score: float = 0.95) -> DetectedFace:
    kps = (TEMPLATE * 1.4).copy()
    kps[2, 0] += 25.0  # dịch mũi sang phải mạnh → yaw > 30°
    return _make_face(bbox=(10, 10, 150, 150), score=score, kps=kps.astype(np.float32))


class FakeEngineWithDetector:
    """Engine giả với app.state.engine.detector trỏ vào FakeDetector."""

    def __init__(self, detector: FakeDetector):
        self.detector = detector

    def extract(self, img, keep_aligned=False):
        m = float(img.mean())
        if m > 250:
            raise NoFaceError("none")
        rng = np.random.RandomState(int(m))
        v = l2_normalize(rng.randn(512))
        return FaceResult(v, [0.0, 0.0, 1.0, 1.0], [[0.0, 0.0]] * 5, 0.99, 1, 0, 0.0)


def _client_with_detector(faces: List[DetectedFace], settings: Optional[Settings] = None) -> TestClient:
    eng = FakeEngineWithDetector(FakeDetector(faces))
    app = create_app(settings or Settings(), eng, FaceStore(":memory:"))
    # Dùng context manager để lifespan chạy và app.state được khởi tạo
    client = TestClient(app)
    client.__enter__()
    return client


# ---------------------------------------------------------------------------
# Helpers gọi API + kiểm schema
# ---------------------------------------------------------------------------

def _post_validate(client: TestClient, data: bytes,
                   filename: str = "face.png",
                   content_type: str = "image/png",
                   return_aligned: bool = False,
                   debug: bool = False) -> tuple[int, dict]:
    files = {"file": (filename, io.BytesIO(data), content_type)}
    form = {}
    if return_aligned:
        form["return_aligned"] = "true"
    if debug:
        form["debug"] = "true"
    r = client.post("/api/v1/faces/validate", files=files, data=form)
    return r.status_code, r.json()


TOP_LEVEL_KEYS = {"success", "code", "message", "reasons", "metrics"}
METRIC_KEYS = ["face_size", "eye_dist", "det_score", "roll", "yaw", "pitch", "blur", "brightness"]
CHECK_NAMES = ["face_min_side", "eye_distance", "det_score", "roll", "yaw", "pitch", "blur", "brightness"]


def _assert_schema(body: dict, extra: frozenset = frozenset()) -> None:
    """Đúng 5 trường bắt buộc (+ extra); không còn quality/data."""
    assert set(body) == TOP_LEVEL_KEYS | set(extra), sorted(body)
    assert isinstance(body["success"], bool)
    assert isinstance(body["code"], str)
    assert isinstance(body["message"], str) and body["message"]
    assert isinstance(body["reasons"], list)


# ---------------------------------------------------------------------------
# 1. Ảnh PASS
# ---------------------------------------------------------------------------

class TestValidatePass:
    """Ảnh hợp lệ: 1 mặt, kích thước đủ, pose thẳng, sắc nét, độ sáng vừa."""

    def setup_method(self):
        client = _client_with_detector([_make_face(bbox=(10, 10, 150, 150), score=0.95)])
        self.status, self.body = _post_validate(client, _mid_brightness_sharp_png())

    def test_http_200(self):
        assert self.status == 200

    def test_schema_five_fields_only(self):
        _assert_schema(self.body)

    def test_success_ok(self):
        assert self.body["success"] is True
        assert self.body["code"] == "OK"
        assert self.body["reasons"] == []
        assert self.body["message"] == "Ảnh đạt yêu cầu chất lượng khuôn mặt."

    def test_metrics_flat_and_rounded(self):
        m = self.body["metrics"]
        assert list(m) == METRIC_KEYS
        for k, v in m.items():
            assert isinstance(v, (int, float)), f"{k}={v}"
            assert round(v, 2) == v
        assert m["face_size"] == 140.0
        assert m["det_score"] == 0.95


# ---------------------------------------------------------------------------
# 2. Trượt nhiều lỗi — code là lỗi đầu tiên, reasons giữ thứ tự check
# ---------------------------------------------------------------------------

class TestValidateMultipleFailures:
    def setup_method(self):
        # det_score 0.3 < 0.6 (check thứ 3) và yaw > 30° (check thứ 5)
        client = _client_with_detector([_yaw_fail_face(score=0.3)])
        self.status, self.body = _post_validate(client, _mid_brightness_sharp_png())

    def test_http_422(self):
        assert self.status == 422

    def test_schema(self):
        _assert_schema(self.body)

    def test_code_is_first_reason(self):
        assert self.body["success"] is False
        assert self.body["reasons"] == ["LOW_DET_SCORE", "POSE_YAW"]
        assert self.body["code"] == "LOW_DET_SCORE"
        assert self.body["message"] == "Độ tin cậy phát hiện khuôn mặt quá thấp."

    def test_metrics_present(self):
        m = self.body["metrics"]
        assert list(m) == METRIC_KEYS
        assert abs(m["yaw"]) > 30
        assert m["det_score"] == 0.3


# ---------------------------------------------------------------------------
# 3. reasons bị trùng mã (face_min_side + eye_distance → FACE_TOO_SMALL)
# ---------------------------------------------------------------------------

class TestValidateDuplicateReasons:
    def setup_method(self):
        # bbox 40×40 < 64 px và hai mắt cách ~13 px < 20 px → hai check cùng FACE_TOO_SMALL
        kps = (TEMPLATE * 0.35 + 10).astype(np.float32)
        client = _client_with_detector([_make_face(bbox=(10, 10, 50, 50), score=0.95, kps=kps)])
        self.status, self.body = _post_validate(client, _mid_brightness_sharp_png(), debug=True)

    def test_both_checks_failed_internally(self):
        checks = {c["name"]: c for c in self.body["checks"]}
        assert checks["face_min_side"]["passed"] is False
        assert checks["eye_distance"]["passed"] is False

    def test_reasons_deduplicated(self):
        reasons = self.body["reasons"]
        assert self.status == 422
        assert reasons[0] == "FACE_TOO_SMALL"
        assert reasons.count("FACE_TOO_SMALL") == 1
        assert len(reasons) == len(set(reasons))
        assert self.body["code"] == "FACE_TOO_SMALL"


# ---------------------------------------------------------------------------
# 4. Fail sớm: NO_FACE / MULTIPLE_FACES — metrics = null
# ---------------------------------------------------------------------------

class TestValidateEarlyFail:
    def test_no_face_exact_body(self):
        status, body = _post_validate(_client_with_detector([]), _png())
        assert status == 422
        assert body == {
            "success": False, "code": "NO_FACE",
            "message": "Không phát hiện khuôn mặt người. Vui lòng chụp đúng một người.",
            "reasons": ["NO_FACE"], "metrics": None,
        }

    def test_multiple_faces(self):
        faces = [_make_face(bbox=(10, 10, 80, 80)), _make_face(bbox=(90, 10, 160, 80))]
        status, body = _post_validate(_client_with_detector(faces), _png())
        assert status == 422
        _assert_schema(body)
        assert body["code"] == "MULTIPLE_FACES"
        assert body["reasons"] == ["MULTIPLE_FACES"]
        assert body["metrics"] is None


# ---------------------------------------------------------------------------
# 5. Lỗi chất lượng đơn lẻ (logic kiểm tra giữ nguyên)
# ---------------------------------------------------------------------------

class TestValidateQualityFailures:
    @staticmethod
    def _run(face, img):
        return _post_validate(_client_with_detector([face]), img)

    def test_blurry(self):
        status, body = self._run(_make_face(bbox=(10, 10, 150, 150)), _blurry_png())
        assert status == 422
        assert body["code"] == "BLURRY" and body["reasons"] == ["BLURRY"]

    def test_dark(self):
        status, body = self._run(_make_face(bbox=(10, 10, 150, 150)), _dark_png())
        assert status == 422
        # Ảnh đồng nhất: blur (check trước brightness) cũng trượt
        assert body["reasons"] == ["BLURRY", "BAD_BRIGHTNESS"]
        assert body["metrics"]["brightness"] < 40

    def test_bright(self):
        status, body = self._run(_make_face(bbox=(10, 10, 150, 150)), _bright_png())
        assert status == 422
        assert "BAD_BRIGHTNESS" in body["reasons"]
        assert body["metrics"]["brightness"] > 220

    def test_face_too_small(self):
        status, body = self._run(_make_face(bbox=(10, 10, 60, 60)), _mid_brightness_sharp_png())
        assert status == 422
        assert body["code"] == "FACE_TOO_SMALL"
        assert body["metrics"]["face_size"] == 50.0

    def test_roll(self):
        kps_base = (TEMPLATE * 1.4).copy()
        center = kps_base.mean(axis=0)
        a = math.radians(60.0)
        d = kps_base - center
        kps = np.stack([math.cos(a) * d[:, 0] - math.sin(a) * d[:, 1],
                        math.sin(a) * d[:, 0] + math.cos(a) * d[:, 1]], axis=1) + center
        status, body = self._run(_make_face(bbox=(10, 10, 150, 150), kps=kps.astype(np.float32)),
                                 _mid_brightness_sharp_png())
        assert status == 422
        assert "POSE_ROLL" in body["reasons"]
        assert body["metrics"]["roll"] == pytest.approx(60.0, abs=0.5)

    def test_unmeasurable_metric_is_null(self):
        """Hai mắt trùng nhau → yaw/pitch không đo được → null trong metrics."""
        kps = (TEMPLATE * 1.4).copy()
        kps[1] = kps[0]
        status, body = self._run(_make_face(bbox=(10, 10, 150, 150), kps=kps.astype(np.float32)),
                                 _mid_brightness_sharp_png())
        assert status == 422
        assert body["metrics"]["yaw"] is None
        assert body["metrics"]["pitch"] is None
        assert "POSE_YAW" in body["reasons"] and "POSE_PITCH" in body["reasons"]


# ---------------------------------------------------------------------------
# 6. File rỗng / lỗi (400) và quá lớn (413) — cùng schema 5 trường
# ---------------------------------------------------------------------------

class TestValidateInvalidFile:
    def setup_method(self):
        self.client = _client_with_detector([_make_face()])

    def test_empty_file_400(self):
        status, body = _post_validate(self.client, b"")
        assert status == 400
        assert body == {
            "success": False, "code": "INVALID_IMAGE",
            "message": "Không đọc được ảnh. Vui lòng gửi file JPEG hoặc PNG hợp lệ.",
            "reasons": ["INVALID_IMAGE"], "metrics": None,
        }

    @pytest.mark.parametrize("data,filename,ctype", [
        (b"\x00\x01\x02\x03corrupt", "face.png", "image/png"),
        (b"hello world", "test.txt", "text/plain"),
        (b"%PDF-1.4 fake", "fake.pdf", "application/pdf"),
    ])
    def test_garbage_400(self, data, filename, ctype):
        status, body = _post_validate(self.client, data, filename, ctype)
        assert status == 400
        _assert_schema(body)
        assert body["code"] == "INVALID_IMAGE"
        assert body["reasons"] == ["INVALID_IMAGE"]
        assert body["metrics"] is None

    def test_empty_file_debug(self):
        status, body = _post_validate(self.client, b"", debug=True)
        assert status == 400
        _assert_schema(body, frozenset({"face", "checks"}))
        assert body["face"] is None
        assert [c["code"] for c in body["checks"]] == ["INVALID_IMAGE"]


class TestValidateTooLarge:
    def test_413(self):
        client = _client_with_detector([_make_face()], Settings(max_upload_mb=0))
        status, body = _post_validate(client, _mid_brightness_sharp_png())
        assert status == 413
        assert body == {
            "success": False, "code": "IMAGE_TOO_LARGE",
            "message": "Ảnh vượt quá dung lượng cho phép.",
            "reasons": ["IMAGE_TOO_LARGE"], "metrics": None,
        }


class TestValidateMissingField:
    def test_no_file_field(self):
        r = _client_with_detector([_make_face()]).post("/api/v1/faces/validate")
        # FastAPI trả 422 Unprocessable Entity khi thiếu required field
        assert r.status_code == 422
        assert "detail" in r.json()


# ---------------------------------------------------------------------------
# 7. debug=true → thêm face + checks
# ---------------------------------------------------------------------------

class TestValidateDebug:
    def setup_method(self):
        face = _make_face(bbox=(10.12, 10.46, 150.78, 150.0), score=0.95)
        self.client = _client_with_detector([face])

    @staticmethod
    def _check_debug_body(body):
        _assert_schema(body, frozenset({"face", "checks"}))
        face = body["face"]
        assert set(face) == {"bbox", "det_score", "landmarks"}
        assert face["bbox"] == [10.1, 10.5, 150.8, 150.0]
        assert len(face["landmarks"]) == 5
        for x, y in face["landmarks"]:
            assert round(x, 1) == x and round(y, 1) == y
        checks = body["checks"]
        assert [c["name"] for c in checks] == CHECK_NAMES
        for c in checks:
            assert set(c) == {"name", "passed", "value", "rule", "code"}
            assert isinstance(c["passed"], bool)

    def test_debug_form(self):
        status, body = _post_validate(self.client, _mid_brightness_sharp_png(), debug=True)
        assert status == 200
        self._check_debug_body(body)

    def test_debug_query(self):
        files = {"file": ("face.png", io.BytesIO(_mid_brightness_sharp_png()), "image/png")}
        r = self.client.post("/api/v1/faces/validate?debug=true", files=files)
        assert r.status_code == 200
        self._check_debug_body(r.json())

    def test_debug_early_fail(self):
        status, body = _post_validate(_client_with_detector([]), _png(), debug=True)
        assert status == 422
        assert body["face"] is None
        assert [c["code"] for c in body["checks"]] == ["NO_FACE"]
        assert body["metrics"] is None


# ---------------------------------------------------------------------------
# 8. return_aligned=true → aligned_jpeg_b64 ở top-level
# ---------------------------------------------------------------------------

class TestValidateReturnAligned:
    def test_pass_returns_aligned_b64(self):
        client = _client_with_detector([_make_face(bbox=(10, 10, 150, 150), score=0.95)])
        status, body = _post_validate(client, _mid_brightness_sharp_png(), return_aligned=True)
        assert status == 200
        _assert_schema(body, frozenset({"aligned_jpeg_b64"}))
        jpg = np.frombuffer(base64.b64decode(body["aligned_jpeg_b64"]), np.uint8)
        assert cv2.imdecode(jpg, cv2.IMREAD_COLOR).shape == (112, 112, 3)

    def test_quality_fail_still_returns_aligned(self):
        client = _client_with_detector([_yaw_fail_face()])
        status, body = _post_validate(client, _blurry_png(), return_aligned=True)
        assert status == 422
        assert "aligned_jpeg_b64" in body

    def test_early_fail_no_aligned(self):
        status, body = _post_validate(_client_with_detector([]), _png(), return_aligned=True)
        assert status == 422
        _assert_schema(body)  # không có aligned_jpeg_b64

    def test_not_requested_no_aligned(self):
        client = _client_with_detector([_make_face(bbox=(10, 10, 150, 150), score=0.95)])
        _, body = _post_validate(client, _mid_brightness_sharp_png())
        assert "aligned_jpeg_b64" not in body


# ---------------------------------------------------------------------------
# 9. GET /api/v1/faces/quality-config
# ---------------------------------------------------------------------------

class TestQualityConfig:
    def setup_method(self):
        self.client = _client_with_detector([_make_face(bbox=(10, 10, 150, 150), score=0.95)])

    def test_lists_eight_checks(self):
        r = self.client.get("/api/v1/faces/quality-config")
        assert r.status_code == 200
        checks = r.json()["checks"]
        assert [c["name"] for c in checks] == CHECK_NAMES
        assert [c["metric"] for c in checks] == METRIC_KEYS
        by_name = {c["name"]: c for c in checks}
        assert by_name["face_min_side"]["min"] == 64
        assert by_name["blur"]["min"] == 100
        assert (by_name["brightness"]["min"], by_name["brightness"]["max"]) == (40, 220)
        assert (by_name["pitch"]["min"], by_name["pitch"]["max"]) == (0.30, 0.72)
        assert "giữa đường nối hai mắt và miệng" in by_name["pitch"]["description"]

    def test_rules_match_validate_checks(self):
        """Rule/code trong quality-config trùng với từng check khi debug=true."""
        cfg = {c["name"]: c for c in self.client.get("/api/v1/faces/quality-config").json()["checks"]}
        _, body = _post_validate(self.client, _mid_brightness_sharp_png(), debug=True)
        for c in body["checks"]:
            assert cfg[c["name"]]["rule"] == c["rule"]
            assert cfg[c["name"]]["code"] == c["code"]

    def test_requires_api_key(self):
        client = _client_with_detector([], Settings(api_key="secret"))
        assert client.get("/api/v1/faces/quality-config").status_code == 401
        r = client.get("/api/v1/faces/quality-config", headers={"X-API-Key": "secret"})
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# 10. /validate không gọi ArcFace
# ---------------------------------------------------------------------------

class TestValidateDoesNotCallArcFace:
    def test_extract_never_called(self):
        call_log = []

        class TrackingEngine(FakeEngineWithDetector):
            def extract(self, img, keep_aligned=False):
                call_log.append(img)
                return super().extract(img, keep_aligned)

        det = FakeDetector([_make_face(bbox=(10, 10, 150, 150), score=0.95)])
        app = create_app(Settings(), TrackingEngine(det), FaceStore(":memory:"))
        with TestClient(app) as c:
            files = {"file": ("face.png", io.BytesIO(_mid_brightness_sharp_png()), "image/png")}
            c.post("/api/v1/faces/validate", files=files)
        assert call_log == [], "engine.extract() bị gọi — /validate không được tạo embedding!"


# ---------------------------------------------------------------------------
# 11. API key — /validate được bảo vệ giống các endpoint khác
# ---------------------------------------------------------------------------

class TestValidateApiKey:
    def setup_method(self):
        self.client = _client_with_detector([_make_face(bbox=(10, 10, 150, 150), score=0.95)],
                                            Settings(api_key="secret"))
        self.files = {"file": ("face.png", io.BytesIO(_mid_brightness_sharp_png()), "image/png")}

    def test_missing_key_401(self):
        assert self.client.post("/api/v1/faces/validate", files=self.files).status_code == 401

    def test_valid_key_200(self):
        r = self.client.post("/api/v1/faces/validate", files=self.files, headers={"X-API-Key": "secret"})
        assert r.status_code == 200
        assert r.json()["code"] == "OK"


# ---------------------------------------------------------------------------
# 12. build_response (unit) và ngưỡng blur/brightness từ biến môi trường
# ---------------------------------------------------------------------------

def test_build_response_nan_and_missing_metrics_are_null():
    result = {
        "passed": False, "code": "POSE_YAW", "reasons": ["POSE_YAW", "POSE_YAW"],
        "checks": [{"name": "yaw", "passed": False, "value": float("nan"),
                    "rule": "", "code": "POSE_YAW"}],
        "face": {"bbox": [0, 0, 1, 1], "det_score": 0.9, "landmarks": [[0, 0]] * 5},
        "aligned": None,
    }
    resp = build_response(result, debug=False, return_aligned=True)
    body = json.loads(resp.body)
    assert resp.status_code == 422
    assert body["reasons"] == ["POSE_YAW"]
    assert body["metrics"]["yaw"] is None
    assert body["metrics"]["face_size"] is None
    assert "aligned_jpeg_b64" not in body


def test_blur_brightness_thresholds_from_env(monkeypatch):
    s = Settings()
    assert (s.min_blur_var, s.min_brightness, s.max_brightness) == (100.0, 40.0, 220.0)
    monkeypatch.setenv("MIN_BLUR_VAR", "12.5")
    monkeypatch.setenv("MIN_BRIGHTNESS", "10")
    monkeypatch.setenv("MAX_BRIGHTNESS", "200")
    s = Settings()
    assert (s.min_blur_var, s.min_brightness, s.max_brightness) == (12.5, 10.0, 200.0)
