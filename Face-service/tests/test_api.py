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
    def extract(self, img, keep_aligned=False, detector_backend=None, extract_192=False):
        m = float(img.mean())
        if m > 250:
            raise NoFaceError("Không phát hiện được khuôn mặt hợp lệ trong ảnh")
        if 200 <= m <= 250:
            count = 2 if int(m) == 200 else int(m) - 200 + 2
            raise MultipleFacesError(count)
        rng = np.random.RandomState(int(m))
        v = l2_normalize(rng.randn(512))
        return FaceResult(v, [0, 0, 1, 1], [[0, 0]] * 5, 0.99, 1, 0, 0.0)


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
