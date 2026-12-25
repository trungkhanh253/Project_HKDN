"""Test API bằng engine giả (không cần model ONNX)."""
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
import cv2  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import FaceStore  # noqa: E402
from app.engine import FaceResult, MultipleFacesError, NoFaceError  # noqa: E402
from app.main import create_app  # noqa: E402
from app.matching import l2_normalize  # noqa: E402


class FakeEngine:
    """Màu trung bình của ảnh quyết định 'danh tính':
    - m > 250: không có mặt (NoFaceError)
    - 200 <= m <= 250: nhiều mặt (MultipleFacesError)
    - m < 200: đúng 1 mặt hợp lệ
    """
    def __init__(self):
        self.calls = []

    def extract(self, img, keep_aligned=False, detector_backend=None, extract_192=False, model_name=None):
        self.calls.append({"detector_backend": detector_backend, "model_name": model_name, "extract_192": extract_192})
        model_key = (model_name or "r50").strip().lower()
        if model_key not in ("r50", "mbf"):
            raise ValueError(f"Model 512D không được hỗ trợ: '{model_name}'")
        det_key = (detector_backend or "retinaface").strip().lower()
        m = float(img.mean())
        if m > 250:
            raise NoFaceError("Không phát hiện được khuôn mặt hợp lệ trong ảnh")
        if 200 <= m <= 250:
            count = 2 if int(m) == 200 else int(m) - 200 + 2
            raise MultipleFacesError(count)
        seed = int(m) + (1000 if model_key == "mbf" else 0)
        rng = np.random.RandomState(seed)
        v = l2_normalize(rng.randn(512))
        v192 = l2_normalize(np.random.RandomState(int(m) + 5000).randn(192)) if extract_192 else None
        return FaceResult(
            v, [0, 0, 1, 1], [[0, 0]] * 5, 0.99, 1, 0, 0.0,
            embedding_192=v192,
            detector_name=det_key,
            model_name=model_key,
        )


def png(value):
    ok, buf = cv2.imencode(".png", np.full((64, 64, 3), value, np.uint8))
    return buf.tobytes()


@pytest.fixture()
def client():
    app = create_app(Settings(match_threshold=0.4), FakeEngine(), FaceStore(":memory:"))
    with TestClient(app) as c:
        yield c


def test_flow_enroll_then_match(client):
    r = client.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")}, data={"label": "an"})
    assert r.status_code == 200 and r.json()["dim"] == 512
    fid = r.json()["id"]
    same = client.post(f"/v1/faces/{fid}/match", files={"file": ("b.png", png(10), "image/png")}).json()
    assert same["result"] == "Match" and same["match"] == 1 and same["similarity"] > 0.99
    diff = client.post(f"/v1/faces/{fid}/match", files={"file": ("c.png", png(99), "image/png")}).json()
    assert diff["result"] == "0 Match" and diff["match"] == 0


def test_compare_identify_errors(client):
    r = client.post("/v1/compare", files={"file_a": ("a.png", png(5), "image/png"),
                                          "file_b": ("b.png", png(5), "image/png")})
    assert r.json()["match"] == 1
    client.post("/v1/faces", files={"file": ("a.png", png(5), "image/png")}, data={"label": "an"})
    client.post("/v1/faces", files={"file": ("a.png", png(7), "image/png")}, data={"label": "binh"})
    ident = client.post("/v1/identify", files={"file": ("q.png", png(7), "image/png")}).json()
    assert ident["candidates"][0]["label"] == "binh" and ident["match"] == 1
    assert client.post("/v1/faces", files={"file": ("w.png", png(255), "image/png")}).status_code == 422
    assert client.post("/v1/faces", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/v1/faces/nope/match", files={"file": ("a.png", png(5), "image/png")}).status_code == 404


def test_api_key_auth():
    """Kiểm tra cơ chế xác thực API Key """
    app_with_key = create_app(Settings(api_key="secret123"), FakeEngine(), FaceStore(":memory:"))
    with TestClient(app_with_key) as c:
        # Không truyền key -> 401
        r_no_key = c.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")})
        assert r_no_key.status_code == 401
        assert "API key không hợp lệ" in r_no_key.text

        # Sai key -> 401
        r_wrong_key = c.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")},
                             headers={"X-API-Key": "wrong"})
        assert r_wrong_key.status_code == 401

        # Đúng key -> 200 OK
        r_valid = c.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")},
                         headers={"X-API-Key": "secret123"})
        assert r_valid.status_code == 200


def test_ttl_api_expiration(monkeypatch):
    """Kiểm tra tính năng lưu tạm time-to-live(TTL) qua API: hết hạn tự động trả về 404."""
    import time
    import app.db as dbmod

    st = FaceStore(":memory:", ttl_seconds=10)
    app = create_app(Settings(), FakeEngine(), st)
    with TestClient(app) as c:
        # Enroll ảnh -> sinh ID
        r = c.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")})
        assert r.status_code == 200
        face_id = r.json()["id"]

        # Ngay sau đó gọi match -> thành công 200
        assert c.post(f"/v1/faces/{face_id}/match", files={"file": ("b.png", png(10), "image/png")}).status_code == 200

        # Giả lập thời gian trôi qua 15 giây (vượt quá TTL 10s)
        t0 = time.time()
        monkeypatch.setattr(dbmod.time, "time", lambda: t0 + 15)

        # Gọi lại match sau khi hết hạn -> báo lỗi 404
        r_expired = c.post(f"/v1/faces/{face_id}/match", files={"file": ("b.png", png(10), "image/png")})
        assert r_expired.status_code == 404
        assert "hết hạn" in r_expired.text


# ---------------------------------------------------------------------------
# Các kiểm thử quy tắc chỉ chấp nhận ĐÚNG 1 KHUÔN MẶT (Fix Multi-face Bug)
# ---------------------------------------------------------------------------

def test_embeddings_single_face_accepted(client):
    """Endpoint /v1/embeddings: ảnh có đúng 1 mặt -> HTTP 200."""
    r = client.post("/v1/embeddings", files={"file": ("single.png", png(10), "image/png")})
    assert r.status_code == 200
    data = r.json()
    assert data["dim"] == 512
    assert len(data["embedding"]) == 512
    assert data["face"]["face_count"] == 1


def test_embeddings_multi_face_rejected(client):
    """Endpoint /v1/embeddings: ảnh có nhiều hơn 1 mặt -> HTTP 422 kèm số lượng mặt."""
    r = client.post("/v1/embeddings", files={"file": ("multi.png", png(200), "image/png")})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert "nhiều hơn một khuôn mặt" in detail
    assert "2 khuôn mặt" in detail


def test_embeddings_no_face_rejected(client):
    """Endpoint /v1/embeddings: ảnh không có mặt -> HTTP 422 hiện hành."""
    r = client.post("/v1/embeddings", files={"file": ("none.png", png(255), "image/png")})
    assert r.status_code == 422
    assert "Không phát hiện được khuôn mặt" in r.json()["detail"]


def test_enroll_multi_face_rejected_and_no_db_record(client):
    """Endpoint /v1/faces: ảnh nhiều mặt bị từ chối 422 và KHÔNG lưu vào DB."""
    initial_faces = client.get("/v1/faces").json()
    initial_count = len(initial_faces)

    # 1. Thử đăng ký ảnh 2 mặt
    r2 = client.post("/v1/faces", files={"file": ("multi2.png", png(200), "image/png")}, data={"label": "multi2"})
    assert r2.status_code == 422
    assert "2 khuôn mặt" in r2.json()["detail"]
    assert len(client.get("/v1/faces").json()) == initial_count

    # 2. Thử đăng ký ảnh 3 mặt
    r3 = client.post("/v1/faces", files={"file": ("multi3.png", png(201), "image/png")}, data={"label": "multi3"})
    assert r3.status_code == 422
    assert "3 khuôn mặt" in r3.json()["detail"]
    assert len(client.get("/v1/faces").json()) == initial_count

    # 3. Thử đăng ký ảnh không mặt
    r0 = client.post("/v1/faces", files={"file": ("none.png", png(255), "image/png")}, data={"label": "none"})
    assert r0.status_code == 422
    assert len(client.get("/v1/faces").json()) == initial_count

    # 4. Đăng ký ảnh hợp lệ (1 mặt) -> thành công và DB tăng 1
    rok = client.post("/v1/faces", files={"file": ("ok.png", png(10), "image/png")}, data={"label": "valid"})
    assert rok.status_code == 200
    assert len(client.get("/v1/faces").json()) == initial_count + 1


def test_match_with_stored_multi_face_rejected(client):
    """Endpoint /v1/faces/{id}/match: từ chối 422 nếu ảnh truy vấn có nhiều mặt."""
    # Đăng ký 1 mặt hợp lệ trước
    r_enroll = client.post("/v1/faces", files={"file": ("base.png", png(10), "image/png")}, data={"label": "target"})
    assert r_enroll.status_code == 200
    fid = r_enroll.json()["id"]

    # Match với ảnh 1 mặt -> 200 OK
    r_ok = client.post(f"/v1/faces/{fid}/match", files={"file": ("query_1.png", png(10), "image/png")})
    assert r_ok.status_code == 200

    # Match với ảnh 2 mặt -> 422
    r_multi = client.post(f"/v1/faces/{fid}/match", files={"file": ("query_2.png", png(200), "image/png")})
    assert r_multi.status_code == 422
    assert "2 khuôn mặt" in r_multi.json()["detail"]

    # Match với ảnh không mặt -> 422
    r_none = client.post(f"/v1/faces/{fid}/match", files={"file": ("query_0.png", png(255), "image/png")})
    assert r_none.status_code == 422


def test_compare_rejects_either_image_with_multi_face(client):
    """Endpoint /v1/compare: từ chối 422 nếu một trong hai ảnh (hoặc cả hai) có nhiều mặt."""
    # 1. Cả hai ảnh đều đúng 1 mặt -> 200 OK
    r_ok = client.post("/v1/compare", files={
        "file_a": ("a.png", png(10), "image/png"),
        "file_b": ("b.png", png(10), "image/png"),
    })
    assert r_ok.status_code == 200

    # 2. file_a có nhiều mặt, file_b 1 mặt -> 422
    r_a_multi = client.post("/v1/compare", files={
        "file_a": ("a.png", png(200), "image/png"),
        "file_b": ("b.png", png(10), "image/png"),
    })
    assert r_a_multi.status_code == 422
    assert "2 khuôn mặt" in r_a_multi.json()["detail"]

    # 3. file_a 1 mặt, file_b có nhiều mặt -> 422
    r_b_multi = client.post("/v1/compare", files={
        "file_a": ("a.png", png(10), "image/png"),
        "file_b": ("b.png", png(200), "image/png"),
    })
    assert r_b_multi.status_code == 422
    assert "2 khuôn mặt" in r_b_multi.json()["detail"]

    # 4. Cả hai ảnh đều có nhiều mặt -> 422
    r_both_multi = client.post("/v1/compare", files={
        "file_a": ("a.png", png(200), "image/png"),
        "file_b": ("b.png", png(201), "image/png"),
    })
    assert r_both_multi.status_code == 422

    # 5. file_a không có mặt, file_b 1 mặt -> 422
    r_a_none = client.post("/v1/compare", files={
        "file_a": ("a.png", png(255), "image/png"),
        "file_b": ("b.png", png(10), "image/png"),
    })
    assert r_a_none.status_code == 422

    # 6. file_a 1 mặt, file_b không có mặt -> 422
    r_b_none = client.post("/v1/compare", files={
        "file_a": ("a.png", png(10), "image/png"),
        "file_b": ("b.png", png(255), "image/png"),
    })
    assert r_b_none.status_code == 422


def test_identify_multi_face_rejected(client):
    """Endpoint /v1/identify: ảnh truy vấn có nhiều mặt -> HTTP 422."""
    # Đăng ký một danh tính để gallery không rỗng
    client.post("/v1/faces", files={"file": ("base.png", png(5), "image/png")}, data={"label": "user1"})

    # Identify 1 mặt -> 200 OK
    r_ok = client.post("/v1/identify", files={"file": ("q.png", png(5), "image/png")})
    assert r_ok.status_code == 200

    # Identify 2 mặt -> 422
    r_multi = client.post("/v1/identify", files={"file": ("q.png", png(200), "image/png")})
    assert r_multi.status_code == 422
    assert "2 khuôn mặt" in r_multi.json()["detail"]

    # Identify không mặt -> 422
    r_none = client.post("/v1/identify", files={"file": ("q.png", png(255), "image/png")})
    assert r_none.status_code == 422


def test_run_extract_safeguard_for_engine_returning_multi_count():
    """Kiểm tra lớp phòng vệ tại run_extract khi engine không ném MultipleFacesError mà trả face_count > 1."""
    class FakeEngineMultiResult:
        def extract(self, img, keep_aligned=False, detector_backend=None, extract_192=False):
            v = l2_normalize(np.ones(512))
            return FaceResult(v, [0, 0, 1, 1], [[0, 0]] * 5, 0.99, 4, 0, 0.0)

    app = create_app(Settings(), FakeEngineMultiResult(), FaceStore(":memory:"))
    with TestClient(app) as c:
        r = c.post("/v1/embeddings", files={"file": ("test.png", png(10), "image/png")})
        assert r.status_code == 422
        assert "4 khuôn mặt" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Kiểm thử Phase B1: lựa chọn model R50 / MBF trên /v1/embeddings
# ---------------------------------------------------------------------------

def test_embeddings_default_and_explicit_r50_and_mbf(client):
    """Không truyền model -> r50; model=r50 -> r50; model=mbf -> mbf; không ghi vào FaceStore."""
    initial_db_count = len(client.get("/v1/faces").json())

    r_default = client.post("/v1/embeddings", files={"file": ("a.png", png(10), "image/png")})
    r_r50 = client.post("/v1/embeddings?model=r50", files={"file": ("a.png", png(10), "image/png")})
    r_mbf = client.post("/v1/embeddings?model=mbf", files={"file": ("a.png", png(10), "image/png")})

    assert r_default.status_code == 200
    assert r_r50.status_code == 200
    assert r_mbf.status_code == 200

    d_def = r_default.json()
    d_r50 = r_r50.json()
    d_mbf = r_mbf.json()

    assert d_def["model"] == "r50"
    assert d_r50["model"] == "r50"
    assert d_mbf["model"] == "mbf"

    assert d_def["embedding"] == d_r50["embedding"]
    assert d_mbf["embedding"] != d_r50["embedding"]
    assert len(d_mbf["embedding"]) == 512
    assert np.all(np.isfinite(d_mbf["embedding"]))
    assert np.linalg.norm(d_mbf["embedding"]) == pytest.approx(1.0, abs=1e-5)

    # include_192=true tiếp tục hoạt động với cả r50 và mbf
    assert d_def["dim_192"] == 192 and len(d_def["embedding_192"]) == 192
    assert d_mbf["dim_192"] == 192 and len(d_mbf["embedding_192"]) == 192

    # Tuyệt đối không ghi vector MBF vào FaceStore
    assert len(client.get("/v1/faces").json()) == initial_db_count


def test_embeddings_invalid_model_rejected(client):
    """Truyền model không hỗ trợ -> HTTP 422 với thông báo lỗi rõ ràng."""
    r = client.post("/v1/embeddings?model=unknown_model", files={"file": ("a.png", png(10), "image/png")})
    assert r.status_code == 422
    assert "không được hỗ trợ" in r.json()["detail"]


# ---------------------------------------------------------------------------
# Kiểm thử Phase B2: Multi-model FaceStore, Isolation, Match/Identify & Threshold
# ---------------------------------------------------------------------------

def test_b2_enroll_match_identify_isolated_by_model(client):
    """R50 chỉ match/identify với R50; MBF chỉ match/identify với MBF; cấm so khớp chéo."""
    # 1. Enroll R50 (mặc định không truyền model) và MBF (model=mbf)
    r_enr_r50 = client.post(
        "/v1/faces",
        files={"file": ("a.png", png(10), "image/png")},
        data={"label": "an_r50"},
    )
    r_enr_mbf = client.post(
        "/v1/faces",
        files={"file": ("b.png", png(10), "image/png")},
        data={"label": "an_mbf", "model": "mbf"},
    )
    assert r_enr_r50.status_code == 200 and r_enr_r50.json()["model"] == "r50"
    assert r_enr_mbf.status_code == 200 and r_enr_mbf.json()["model"] == "mbf"

    id_r50 = r_enr_r50.json()["id"]
    id_mbf = r_enr_mbf.json()["id"]

    # List theo model
    assert len(client.get("/v1/faces?model=r50").json()) == 1
    assert len(client.get("/v1/faces?model=mbf").json()) == 1

    # 2. Match cùng model -> 200 OK & match=1
    m_r50 = client.post(f"/v1/faces/{id_r50}/match", files={"file": ("q.png", png(10), "image/png")})
    assert m_r50.status_code == 200 and m_r50.json()["match"] == 1 and m_r50.json()["model"] == "r50"

    m_mbf = client.post(
        f"/v1/faces/{id_mbf}/match",
        files={"file": ("q.png", png(10), "image/png")},
        data={"model": "mbf"},
    )
    assert m_mbf.status_code == 200 and m_mbf.json()["match"] == 1 and m_mbf.json()["model"] == "mbf"

    # 3. Identify R50 chỉ trả về bản ghi R50, không trả MBF
    ident_r50 = client.post("/v1/identify", files={"file": ("q.png", png(10), "image/png")})
    assert ident_r50.status_code == 200
    cands_r50 = ident_r50.json()["candidates"]
    assert len(cands_r50) == 1 and cands_r50[0]["id"] == id_r50

    # 4. Identify MBF chỉ trả về bản ghi MBF, không trả R50
    ident_mbf = client.post(
        "/v1/identify",
        files={"file": ("q.png", png(10), "image/png")},
        data={"model": "mbf"},
    )
    assert ident_mbf.status_code == 200
    cands_mbf = ident_mbf.json()["candidates"]
    assert len(cands_mbf) == 1 and cands_mbf[0]["id"] == id_mbf


def test_b2_cross_model_match_blocked_without_cosine(client, monkeypatch):
    """Match sai model (R50 vs MBF hoặc MBF vs R50) trả HTTP 422 và KHÔNG gọi cosine_similarity."""
    import app.main as main_mod

    r_r50 = client.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")}, data={"label": "r50_user"})
    r_mbf = client.post(
        "/v1/faces",
        files={"file": ("b.png", png(10), "image/png")},
        data={"label": "mbf_user", "model": "mbf"},
    )
    id_r50 = r_r50.json()["id"]
    id_mbf = r_mbf.json()["id"]

    def fail_if_called(*args, **kwargs):
        raise AssertionError("Không được phép gọi cosine_similarity khi khác model!")

    monkeypatch.setattr(main_mod, "cosine_similarity", fail_if_called)

    # Truy vấn mặc định (r50) vào bản ghi mbf -> HTTP 422
    bad1 = client.post(f"/v1/faces/{id_mbf}/match", files={"file": ("q.png", png(10), "image/png")})
    assert bad1.status_code == 422
    assert "Model không khớp" in bad1.json()["detail"]

    # Truy vấn mbf vào bản ghi r50 -> HTTP 422
    bad2 = client.post(
        f"/v1/faces/{id_r50}/match",
        files={"file": ("q.png", png(10), "image/png")},
        data={"model": "mbf"},
    )
    assert bad2.status_code == 422
    assert "Model không khớp" in bad2.json()["detail"]


def test_b2_independent_thresholds_r50_and_mbf():
    """R50 giữ ngưỡng mặc định 0.40; MBF dùng mbf_match_threshold riêng biệt."""
    cfg = Settings(match_threshold=0.40, mbf_match_threshold=0.65)
    app = create_app(cfg, FakeEngine(), FaceStore(":memory:"))
    with TestClient(app) as c:
        c_r50 = c.post(
            "/v1/compare",
            files={"file_a": ("a.png", png(10), "image/png"), "file_b": ("b.png", png(10), "image/png")},
        )
        c_mbf = c.post(
            "/v1/compare",
            files={"file_a": ("a.png", png(10), "image/png"), "file_b": ("b.png", png(10), "image/png")},
            data={"model": "mbf"},
        )
        assert c_r50.status_code == 200 and c_r50.json()["threshold"] == pytest.approx(0.40)
        assert c_mbf.status_code == 200 and c_mbf.json()["threshold"] == pytest.approx(0.65)

        # Invalid model trên /v1/faces, /v1/compare, /v1/identify đều trả 422
        assert c.post("/v1/faces", files={"file": ("a.png", png(10), "image/png")}, data={"model": "bad"}).status_code == 422
        assert c.post(
            "/v1/compare",
            files={"file_a": ("a.png", png(10), "image/png"), "file_b": ("b.png", png(10), "image/png")},
            data={"model": "bad"},
        ).status_code == 422
        assert c.post("/v1/identify", files={"file": ("a.png", png(10), "image/png")}, data={"model": "bad"}).status_code == 422


def test_b3_health_and_api_key_with_mbf():
    """Kiểm tra /health tương thích ngược và X-API-Key bảo vệ cả request model=mbf."""
    app = create_app(Settings(api_key="k123", match_threshold=0.40, mbf_match_threshold=0.55), FakeEngine(), FaceStore(":memory:"))
    with TestClient(app) as c:
        h = c.get("/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok" and body["dim"] == 512 and body["threshold"] == pytest.approx(0.40)

        r_unauth = c.post("/v1/embeddings?model=mbf", files={"file": ("a.png", png(10), "image/png")})
        assert r_unauth.status_code == 401

        r_auth = c.post(
            "/v1/embeddings?model=mbf",
            files={"file": ("a.png", png(10), "image/png")},
            headers={"X-API-Key": "k123"},
        )
        assert r_auth.status_code == 200 and r_auth.json()["model"] == "mbf"


# ---------------------------------------------------------------------------
# Kiểm thử BUG-FACE-002: xác thực tham số detector trên POST /v1/embeddings
# ---------------------------------------------------------------------------

def test_bug_face_002_valid_detectors_and_default():
    """TC01 (retinaface), TC02 (scrfd), TC05 (không truyền detector -> mặc định)."""
    eng = FakeEngine()
    app = create_app(Settings(detector_backend="retinaface"), eng, FaceStore(":memory:"))
    with TestClient(app) as c:
        # TC01: detector=retinaface
        r1 = c.post("/v1/embeddings?detector=retinaface", files={"file": ("a.png", png(10), "image/png")})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["detector"] == "retinaface" and d1["dim"] == 512 and len(d1["embedding"]) == 512

        # TC02: detector=scrfd (và chuẩn hóa hoa/thường)
        r2 = c.post("/v1/embeddings?detector=scrfd", files={"file": ("a.png", png(10), "image/png")})
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["detector"] == "scrfd" and d2["dim"] == 512 and len(d2["embedding"]) == 512

        r2_upper = c.post("/v1/embeddings?detector=SCRFD", files={"file": ("a.png", png(10), "image/png")})
        assert r2_upper.status_code == 200 and r2_upper.json()["detector"] == "scrfd"

        # TC05: không truyền detector -> giữ nguyên default behavior (detector_backend=None -> retinaface)
        r5 = c.post("/v1/embeddings", files={"file": ("a.png", png(10), "image/png")})
        assert r5.status_code == 200
        assert r5.json()["detector"] == "retinaface"
        assert eng.calls[-1]["detector_backend"] is None


@pytest.mark.parametrize("bad_detector", ["qc_unknown_detector", "invalid", "", "   "])
def test_bug_face_002_invalid_detector_rejected_before_inference(bad_detector):
    """TC03 (qc_unknown_detector) & TC04 (invalid): trả HTTP 422, KHÔNG chạy engine, KHÔNG trả embedding."""
    eng = FakeEngine()
    app = create_app(Settings(detector_backend="retinaface"), eng, FaceStore(":memory:"))
    with TestClient(app) as c:
        r = c.post(
            "/v1/embeddings",
            params={"detector": bad_detector},
            files={"file": ("a.png", png(10), "image/png")},
        )
        assert r.status_code == 422
        body = r.json()
        assert "embedding" not in body
        assert "detector" not in body
        assert "Unsupported detector" in body["detail"]
        assert "retinaface, scrfd" in body["detail"]
        # Xác nhận tuyệt đối không chạy detector mặc định hay tạo embedding
        assert eng.calls == []


def test_bug_face_002_valid_detector_no_face_preserves_behavior(client):
    """TC06: detector hợp lệ nhưng không tìm thấy khuôn mặt -> giữ nguyên HTTP 422 NoFaceError."""
    for det in ("retinaface", "scrfd"):
        r = client.post(f"/v1/embeddings?detector={det}", files={"file": ("none.png", png(255), "image/png")})
        assert r.status_code == 422
        assert "Không phát hiện được khuôn mặt" in r.json()["detail"]


def test_bug_face_002_fallback_behavior_preserved():
    """TC07: giữ nguyên cơ chế fallback hợp lệ (cấu hình backup scrfd và engine fallback trả đúng detector thực tế)."""
    class FallbackEngine:
        """Giả lập engine nơi detector chính thất bại và fallback hợp lệ sang scrfd."""
        def extract(self, img, keep_aligned=False, detector_backend=None, extract_192=False, model_name=None):
            v = l2_normalize(np.ones(512, dtype=np.float32))
            return FaceResult(
                v, [0, 0, 1, 1], [[0, 0]] * 5, 0.95, 1, 0, 0.0,
                detector_name="scrfd",
                model_name=(model_name or "r50"),
            )

    app = create_app(Settings(detector_backend="retinaface"), FallbackEngine(), FaceStore(":memory:"))
    with TestClient(app) as c:
        # Request hợp lệ với detector=retinaface -> fallback nội bộ sang scrfd vẫn hoạt động và metadata phản ánh đúng scrfd
        r_ok = c.post("/v1/embeddings?detector=retinaface", files={"file": ("a.png", png(10), "image/png")})
        assert r_ok.status_code == 200
        assert r_ok.json()["detector"] == "scrfd"

        # Request với detector không hợp lệ vẫn bị chặn 422 (không rơi vào fallback)
        r_bad = c.post("/v1/embeddings?detector=qc_unknown_detector", files={"file": ("a.png", png(10), "image/png")})
        assert r_bad.status_code == 422
        assert "Unsupported detector" in r_bad.json()["detail"]




