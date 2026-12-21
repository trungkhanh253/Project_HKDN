"""Synthetic input tests exercise decisions, not model accuracy."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import FaceStore
from app.main import create_app
from app.validation.policy import CODES, Classifier, classify, measure

PROFILE = "VERIFICATION"
IMAGE = np.random.default_rng(18).integers(55, 190, (112, 112, 3), dtype=np.uint8)


@pytest.mark.parametrize("name", sorted(CODES))
@pytest.mark.parametrize("risk,expected", [(0., "PASS"), (.3, "INCONCLUSIVE"),
                                          (.69, "INCONCLUSIVE"), (.7, "FAIL"), (1., "FAIL")])
def test_risk_policy(name, risk, expected):
    model = SimpleNamespace(low=.3, high=.7, score=lambda _: risk)
    cfg = Settings(required_checks=(name,))
    result, = classify(IMAGE, cfg, {name: model}, PROFILE)
    assert result["passed"] == (expected == "PASS")
    assert result["code"] == ("INCONCLUSIVE" if expected == "INCONCLUSIVE" else CODES[name])


@pytest.mark.parametrize("risk", [float("nan"), float("inf"), -1, 1.01, [0, 1]])
def test_bad_output(risk):
    session = SimpleNamespace(get_inputs=lambda: [SimpleNamespace(name="rgb")],
                              run=lambda *_: [np.asarray(risk)])
    cfg = Settings(required_checks=("makeup",))
    check, = classify(IMAGE, cfg, {"makeup": Classifier(session, .2, .8)}, PROFILE)
    assert not check["passed"] and check["code"] == "MODEL_ERROR"


@pytest.mark.parametrize("delta", [49, 50, 51])
@pytest.mark.parametrize("reverse", [False, True])
def test_light_boundary(delta, reverse):
    aligned = np.zeros_like(IMAGE)
    aligned[:, 56:] = delta
    check, = measure(IMAGE, np.array([0, 0, 112, 112]),
                     aligned[:, ::-1] if reverse else aligned, Settings(enable_lighting_check=True))
    assert check["passed"] == (delta <= 50)


@pytest.mark.parametrize("box,code", [
    ((20, 20, 80, 80), "OK"), ((0, 20, 80, 80), "FACE_CROPPED"),
    ((20, 0, 80, 80), "FACE_CROPPED"), ((20, 20, 100, 80), "FACE_CROPPED"),
    ((20, 20, 80, 100), "FACE_CROPPED"), ((2, 2, 98, 98), "FACE_TOO_CLOSE"),
    ((45, 45, 55, 55), "FACE_TOO_FAR"), ((2, 30, 40, 70), "FACE_OFF_CENTER"),
    ((60, 30, 98, 70), "FACE_OFF_CENTER"), ((30, 2, 70, 40), "FACE_OFF_CENTER"),
    ((30, 60, 70, 98), "FACE_OFF_CENTER")])
def test_position(box, code):
    checks = measure(IMAGE[:100, :100], np.array(box), IMAGE, Settings(enable_position_check=True))
    assert next((c["code"] for c in checks if not c["passed"]), "OK") == code


def upload(img=IMAGE):
    return ("test.png", cv2.imencode(".png", img)[1].tobytes(), "image/png")


@pytest.mark.parametrize("route", ["faces", "compare", "identify", "embeddings", "faces/id/match",
                                   "validate"])
@pytest.mark.parametrize("policy,code,http", [
    (dict(required_checks=("makeup",)), "MODEL_UNAVAILABLE", 503),
    (dict(max_pixels=100), "IMAGE_TOO_LARGE", 413),
    (dict(enable_position_check=True), "FACE_CROPPED", 422),
    (dict(enforce_quality=True), "BLURRY", 422)])
def test_api_rejection(engine_factory, face_factory, route, policy, code, http):
    engine = engine_factory(lambda _: [face_factory()])
    db = FaceStore(":memory:")
    ref = db.add(np.ones(512, np.float32), "ref", .95)
    path = "/api/v1/faces/validate" if route == "validate" else "/v1/" + route.replace("/id/", f"/{ref.id}/")
    file = upload(np.full_like(IMAGE, 127) if code == "BLURRY" else IMAGE)
    files = {"file_a": file, "file_b": file} if route == "compare" else {"file": file}
    with TestClient(create_app(Settings(**policy), engine, db)) as client:
        r = client.post(path, files=files, data={"enforce_quality": "false"})
        assert r.status_code == http, r.text
        assert code in r.text
        assert not engine.recognizer.seen and db.count() == 1


def test_duplicate_and_margin(engine_factory, face_factory):
    db = FaceStore(":memory:")
    engine = engine_factory(lambda _: [face_factory()])
    with TestClient(create_app(Settings(duplicate_check=True, similarity_margin=.02), engine, db)) as c:
        assert c.post("/v1/faces", files={"file": upload()}).status_code == 200
        assert c.post("/v1/faces", files={"file": upload()}).json()["detail"] == "DUPLICATE_FACE"
        db.add(engine.recognizer.embed(IMAGE), "second", .9)
        r = c.post("/v1/identify", files={"file": upload()}, data={"top_k": 1})
        assert r.json()["detail"] == "AMBIGUOUS_MATCH"


def test_profiles(engine_factory, face_factory):
    engine = engine_factory(lambda _: [face_factory()])
    cfg = Settings(profile_checks={"ENROLLMENT": ["makeup"]}, allow_debug=False)
    with TestClient(create_app(cfg, engine, FaceStore(":memory:"))) as c:
        r = c.post("/api/v1/faces/validate?debug=true", files={"file": upload()})
        assert r.json()["success"] and "checks" not in r.json()
        assert c.post("/v1/faces", files={"file": upload()}).status_code == 503
        assert c.post("/v1/embeddings", files={"file": upload()}).status_code == 200



def test_fail_fast_v2(engine_factory, face_factory):
    engine = engine_factory(lambda _: [face_factory()])
    cfg = Settings(required_checks=("makeup", "spoof"), fail_fast=True)
    with TestClient(create_app(cfg, engine, FaceStore(":memory:"))) as c:
        body = c.post("/api/v2/faces/validate", files={"file": upload()}).json()
        assert body["action"] == "RETRY"
        assert body["states"]["makeup"] == "ERROR"
        assert body["states"]["spoof"] == "SKIPPED"
        assert c.get("/api/v1/faces/validation-config").json()["required"] == ["makeup", "spoof"]


def test_tiny_second_face(engine_factory, face_factory):
    engine = engine_factory(lambda _: [face_factory(), face_factory((2, 2, 15, 15))])
    with TestClient(create_app(Settings(enforce_quality=True), engine, FaceStore(":memory:"))) as c:
        assert c.post("/v1/faces", files={"file": upload()}).status_code == 422
        assert not engine.recognizer.seen



def test_challenge_expiry(monkeypatch):
    from app.validation.session import Challenges
    sessions = Challenges(60, 1)
    token, direction = sessions.begin()
    with pytest.raises(OverflowError):
        sessions.begin()
    assert sessions.consume(token) == direction
    assert sessions.consume(token) is None
    token, _ = sessions.begin()
    monkeypatch.setattr("app.validation.session.time.monotonic", lambda: float("inf"))
    assert sessions.consume(token) is None


@pytest.mark.parametrize("turn,other,ok", [(.2, False, True), (-.2, False, False),
                                         (0, False, False), (.2, True, False)])
def test_continuity(turn, other, ok):
    from app.validation.session import continuous
    a, b = np.eye(2)
    assert continuous([a, b if other else a, a], [0, turn, 0], 1, .4, .15) == ok


def test_missing_liveness(engine_factory):
    with TestClient(create_app(Settings(), engine_factory(lambda _: []), FaceStore(":memory:"))) as c:
        assert c.post("/api/v1/faces/liveness/start").status_code == 503
        response = c.post("/api/v1/faces/liveness", files={"frames": upload()}, data={"session_id":"missing"})
        assert response.status_code == 410


def test_swagger_quality_endpoints(engine_factory, face_factory):
    cfg = Settings(enable_lighting_check=True)
    with TestClient(create_app(cfg, engine_factory(lambda _: [face_factory()]), FaceStore(":memory:"))) as c:
        paths = c.get("/openapi.json").json()["paths"]
        root = "/api/v1/faces/"
        assert {p for p in paths if p.startswith("/api/")} == {root+"validate", root+"quality-config"}
        config = c.get(root+"quality-config").json()
        assert config["validation"] == c.get(root+"validation-config").json()
        assert config["validation"]["lighting"] is True
        files = {"file": upload()}
        detail = c.post(root+"validate", files=files, data={"detailed": "true"}).json()
        assert detail == c.post("/api/v2/faces/validate", files=files).json()
        assert "light_delta" in detail["states"]
