"""Boundary and API checks. No classifier accuracy claims."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace

from PIL import Image
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.catalog import LIMITS, PROFILES
from app.db import FaceStore
from app.main import create_app
from app.validation.decision import primary
from app.validation.measurements import check_limit, native_checks
from app.validation.models import Shared
from app.validation.policy import classify
from app.validation.registry import registry

ROOT = "/api/v1/faces/"
IMG = np.random.default_rng(102).integers(35, 200, (160,160,3), dtype=np.uint8)


def encode(im=None, fmt="PNG", **opts):
    buf = BytesIO()
    (im or Image.fromarray(IMG)).save(buf, format=fmt, **opts)
    return buf.getvalue()


@pytest.fixture
def client_for(engine_factory, face_factory):
    def factory(face=None, **kwargs):
        eng = engine_factory(lambda _: [face or face_factory()])
        return TestClient(create_app(Settings(**kwargs), eng, FaceStore(":memory:")))
    return factory


def post(c, data=None, name="a.png", profile="QUALITY_ONLY", mime="image/png"):
    return c.post(ROOT+"validate", files={"file":(name, data if data is not None else encode(), mime)},
                  data={"profile":profile,"detailed":"true","debug":"true"})


@pytest.mark.parametrize("name", LIMITS)
@pytest.mark.parametrize("offset", [-.0001,0,.0001,np.nan,np.inf,-np.inf])
def test_limits(name, offset):
    cfg = Settings(extra_checks=(name,))
    rule = next(r for r in registry(cfg, {}, "QUALITY_ONLY") if r["name"] == name)
    lo, hi = rule["min"], rule["max"]
    row = check_limit(name, (lo if lo is not None else hi)+offset, cfg)
    assert row["passed"] == (np.isfinite(offset) and (offset >= 0 if lo is not None else offset <= 0))
    assert row["rule"] == rule["rule"]


@pytest.mark.parametrize("config", [dict(min_brightness=250), dict(min_det_score=np.nan),
                                     dict(thresholds={"aspect":.5}),dict(extra_checks=("unknown",)),
                                     dict(required_checks=("unknown",)),dict(min_blur_var=-1)])
def test_config(config):
    with pytest.raises(ValueError):
        Settings(**config)


@pytest.mark.parametrize("data,name,mime,checks,status,code", [
    (encode(),"f.jpg","image/png",(),415,"INVALID_FILE_TYPE"),
    (encode(),"f.png","image/jpeg",(),415,"INVALID_FILE_TYPE"),
    (encode(fmt="TIFF"),"f.tif","image/tiff",(),415,"UNSUPPORTED_FORMAT"),
    (encode(fmt="GIF",save_all=True,append_images=[Image.new("RGB",(160,160))]),
     "f.gif","image/gif",(),422,"MULTI_FRAME_IMAGE"),
    (encode(Image.new("RGBA",(160,160))),"f.png","image/png",("opaque",),422,"TRANSPARENT_IMAGE"),
    (encode(Image.new("L",(160,160))),"f.png","image/png",("color",),422,"GRAYSCALE_IMAGE"),
    (encode(Image.new("RGB",(10,10))),"f.png","image/png",("resolution",),422,"LOW_RESOLUTION"),
    (encode(Image.new("RGB",(10,100))),"f.png","image/png",("aspect",),422,"INVALID_ASPECT_RATIO"),
], ids=lambda v: f"bytes_{len(v)}" if isinstance(v, (bytes, bytearray)) else None)
def test_input(client_for,data,name,mime,checks,status,code):
    with client_for(extra_checks=checks) as c:
        r = post(c,data,name,mime=mime)
        assert (r.status_code,r.json()["code"]) == (status,code)
        assert r.json()["states"]["detection"] == "SKIPPED"
        assert r.json()["errors"][0]["suggestion"]


@pytest.mark.parametrize("profile", PROFILES)
def test_cannot_downgrade(client_for,profile):
    with client_for(profile_checks={"QUALITY_ONLY":["mask"],"STRICT":["closed"]}) as c:
        config = c.get(ROOT+"quality-config",params={"profile":profile}).json()
        assert not config["ready"]
        response = post(c,profile=profile)
        assert response.status_code == 503
        body = response.json()
        assert body["states"]["mask"] == body["states"]["closed"] == "ERROR"
        assert config["profile"] == body["profile"] == "STRICT"
        assert body["summary"]["total"] == len(config["all_checks"])
        assert body["identity_verified"] is False and not body["passed"]


@pytest.mark.parametrize("face,code", [(dict(bbox=(1,2,1,4)),"INVALID_FACE_BBOX"),
                                       (dict(kps=np.zeros((2,2))),"INVALID_LANDMARKS"),
                                       (dict(kps=np.full((5,2), np.inf)),"INVALID_LANDMARKS"),
                                       (dict(kps=np.full((5,2), -1)),"INVALID_LANDMARKS")])
def test_bad_geometry(client_for,face_factory,face,code):
    with client_for(face_factory(**face)) as c:
        body = post(c).json()
        assert body["code"] == code and body["states"]["alignment"] == "SKIPPED"


def test_shared_once():
    calls = []
    def run(_):
        calls.append(True)
        return {"open": .75, "closed": .1}
    models = {k:Shared(run,.3,.7) for k in ("open","closed")}
    rows = classify(IMG,Settings(required_checks=tuple(models)),models,"QUALITY_ONLY")
    assert len(calls) == 1 and [x["passed"] for x in rows] == [False,True]


def test_timeout(monkeypatch):
    ticks = iter([0.,10.])
    monkeypatch.setattr("app.validation.policy.perf_counter",lambda:next(ticks))
    row, = classify(IMG,Settings(required_checks=("mask",)),
                    {"mask": SimpleNamespace(score=lambda _:0.)},"QUALITY_ONLY")
    assert row["code"] == "MODEL_ERROR" and not row["passed"]


def test_concurrent_private(client_for):
    with client_for(allow_debug=False) as c:
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _:post(c).json(),range(8)))
        assert all(r["action"]=="ACCEPT" and "face" not in r for r in results)


def test_measurement_regions():
    img = np.full_like(IMG,255)
    img[30:130,30:130] = 10
    rows = list(native_checks(img,np.array([30,30,130,130]),Settings(extra_checks=tuple(LIMITS))))
    assert {"LOW_CONTRAST","UNDEREXPOSED_FACE","BACKLIGHT","OUT_OF_FOCUS"} <= {
        x["code"] for x in rows if not x["passed"]}


def test_action_priority():
    assert primary(["BLURRY","MODEL_ERROR","FACE_MANIPULATED"]) == "FACE_MANIPULATED"
    assert primary(["BLURRY","MODEL_UNAVAILABLE"]) == "MODEL_UNAVAILABLE"


def test_warning_does_not_reject(client_for):
    with client_for(extra_checks=("contrast",),warning_checks=("contrast",),
                    thresholds={"contrast":100},fail_fast=True) as c:
        body = post(c).json()
        assert body["passed"] and body["states"]["contrast"] == "WARNING"
        assert body["summary"]["warnings"] == 1 and body["errors"] == []
        assert body["warnings"][0]["code"] == "LOW_CONTRAST"
        assert "native_blur" in body["metrics"]


def test_required_cannot_be_warning():
    with pytest.raises(ValueError):
        Settings(required_checks=("mask",), warning_checks=("mask",))


def test_model_unavailable_when_file_invalid(tmp_path,client_for):
    path=tmp_path/"bad.onnx"
    path.write_bytes(b"bad")
    with client_for(mesh_path=str(path),required_checks=("closed",)) as c:
        assert not c.get(ROOT+"quality-config").json()["ready"]
        assert post(c).status_code==503


def test_nondefault_onnx_preprocessing():
    from app.validation.policy import Classifier
    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name="face")]

        def run(self, _, data):
            tensor=data["face"]
            assert tensor.shape==(1,3,40,32) and tensor.dtype==np.float32
            assert np.allclose(tensor[0,:,0,0], [1,2,3])
            return [np.array([.9])]
    model=Classifier(Session(),.2,.8,(32,40),"BGR",(1,1,1),(2,2,2))
    assert model.score(np.full_like(IMG,[3,5,7]))==.9


def test_real_timeout():
    from time import sleep
    def slow(_):
        sleep(.05)
        return .1
    row, = classify(IMG,Settings(required_checks=("mask",),inference_timeout_ms=1),
                    {"mask":SimpleNamespace(score=slow,low=.25,high=.75)},"QUALITY_ONLY")
    assert not row["passed"] and row["code"]=="MODEL_ERROR"



def test_single_policy_without_selector(client_for):
    with client_for(profile_checks={"STRICT":["mask"]}) as c:
        schema = c.get("/openapi.json").json()
        get = schema["paths"][ROOT+"quality-config"]["get"]
        assert not get.get("parameters")
        form = schema["paths"][ROOT+"validate"]["post"]["requestBody"]["content"]["multipart/form-data"]
        key = form["schema"]["$ref"].split("/")[-1]
        assert "profile" not in schema["components"]["schemas"][key]["properties"]
        result = c.post(ROOT+"validate", files={"file":("a.png",encode(),"image/png")})
        assert result.json()["code"] == "MODEL_UNAVAILABLE"

@pytest.mark.parametrize("score,expected,decision", [
    (.49,"OK","ACCEPT"),(.504,"INCONCLUSIVE","REVIEW"),(.507,"PORTRAIT_REVIEW","REVIEW"),
    (.91,"PORTRAIT_REVIEW","REVIEW")])
def test_portrait_review(monkeypatch,client_for,score,expected,decision):
    def assess(region):
        assert region.shape[:2] == (160,155)
        return {"portrait":score}
    monkeypatch.setattr("app.main.load_classifiers", lambda _:{"portrait":Shared(assess,.504,.507)})
    with client_for(profile_checks={"STRICT":["portrait"]}) as c:
        config = c.get(ROOT+"quality-config").json()
        assert next(x for x in config["all_checks"] if x["name"]=="portrait")["action"]=="REVIEW"
        body=post(c).json()
        assert body["code"]==expected and body["action"]==decision
        assert body["passed"] == (expected=="OK") and not body["identity_verified"]


def test_portrait_missing_is_not_accepted(client_for,tmp_path):
    with client_for(portrait_dir=str(tmp_path),profile_checks={"STRICT":["portrait"]}) as c:
        assert not c.get(ROOT+"quality-config").json()["ready"]
        assert post(c).status_code==503


@pytest.mark.parametrize("name", ["gaze","squint","smile"])
def test_mild_expression_is_advisory_only(monkeypatch,client_for,name):
    from app.validation.models import Landmarker
    class Signals(Landmarker):
        def __init__(self):
            pass
        def __call__(self, face):
            return {name:.49}
    models={name:Shared(Signals(),.35,.7),"mask":Shared(lambda _:{"mask":.1},.4,.85)}
    monkeypatch.setattr("app.main.load_classifiers",lambda _:models)
    with client_for(quality_retake_first=True,fail_fast=True,required_checks=(name,"mask")) as c:
        b=post(c).json()
        assert b["passed"] and b["states"][name]=="WARNING" and b["states"]["mask"]=="PASS"
        assert not b["errors"] and len(b["warnings"])==1
        models["mask"].runner=lambda _: {"mask":.55}
        b=post(c).json()
        assert not b["passed"] and b["code"]=="INCONCLUSIVE" and b["action"]=="REVIEW"
        models["mask"].runner=lambda _: {"mask":.98}
        assert post(c).json()["code"]=="MASK_DETECTED"


@pytest.mark.parametrize("value,code",[(128,"BLURRY"),(5,"BAD_BRIGHTNESS"),(250,"BAD_BRIGHTNESS")])
def test_quality_before_mask(monkeypatch,client_for,value,code):
    calls=[]
    def run(_):
        calls.append(True)
        return {"mask":1}
    monkeypatch.setattr("app.main.load_classifiers",lambda _:{"mask":Shared(run,.4,.85)})
    with client_for(quality_retake_first=True,required_checks=("mask",)) as c:
        b=post(c,encode(Image.fromarray(np.full_like(IMG,value)))).json()
        assert b["code"]==code and b["action"]=="RETAKE" and not calls
        assert b["states"]["mask"]=="SKIPPED"


def test_roll_before_model(client_for,face_factory):
    import cv2
    kps=face_factory().kps
    tilted=cv2.transform(kps[None],cv2.getRotationMatrix2D((56,56),20,1))[0]
    with client_for(face_factory(kps=tilted),max_roll_deg=12,quality_retake_first=True,
                    required_checks=("gaze",)) as c:
        b=post(c).json()
        assert b["code"]=="POSE_ROLL" and b["states"]["gaze"]=="SKIPPED"


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("angle", [15, 25, 30, 35, 35.1, 38, 40, 40.1, 45])
@pytest.mark.parametrize("retake_first", [False, True])
def test_yaw_before_edit_screening(client_for, face_factory, monkeypatch, direction, angle, retake_first):
    kps = face_factory().kps.astype(float)
    kps[:2, 1] = kps[:2, 1].mean()
    kps[2, 0] = kps[:2, 0].mean() + direction * np.tan(np.radians(angle)) * np.ptp(kps[:2, 0]) / 2
    calls = []

    def screen(image):
        calls.append(True)
        return {"synthetic": .99}

    monkeypatch.setattr("app.main.load_classifiers", lambda _: {"synthetic": Shared(screen, .2, .8)})
    with client_for(face_factory(kps=kps), quality_retake_first=retake_first,
                    required_checks=("synthetic",)) as c:
        body = post(c).json()
        if 35 < angle <= 40:
            assert body["states"]["yaw"] == "WARNING"
            assert body["warnings"][0]["code"] == "POSE_YAW_WARNING"
        else:
            assert not body["warnings"]
        if angle > 40:
            assert body["code"] == "POSE_YAW" and body["action"] == "RETAKE"
            assert not calls and body["states"]["synthetic"] == "SKIPPED"
        else:
            assert calls and body["code"] == "SYNTHETIC_FACE"


def test_yaw_warning_allows_enrollment_and_matching(client_for, face_factory):
    kps = face_factory().kps
    kps[2, 0] += 13.7
    files = {"file": ("a.png", encode(), "image/png")}
    with client_for(face_factory(kps=kps), enforce_quality=True) as c:
        for detailed in ("true", "false"):
            result = c.post(ROOT+"validate", files=files, data={"detailed": detailed})
            assert result.status_code == 200, result.text
            assert result.json()["warnings"][0]["code"] == "POSE_YAW_WARNING"
        rec = c.post("/v1/faces", files=files).json()
        assert rec["face"]["warnings"][0]["code"] == "POSE_YAW_WARNING"
        for path, key in [(f"/v1/faces/{rec['id']}/match", "face_b"), ("/v1/identify", "face")]:
            body = c.post(path, files=files).json()
            assert body["match"] == 1 and body[key]["warnings"][0]["code"] == "POSE_YAW_WARNING"


@pytest.mark.parametrize("score", [.34, .35, .70, .99, None])
def test_gaze_never_blocks_closed_eye_check(monkeypatch, client_for, score):
    signals = {"closed": .05}
    if score is not None:
        signals["gaze"] = score
    model = Shared(lambda _: signals, .35, .70)
    monkeypatch.setattr("app.main.load_classifiers", lambda _: {"gaze": model, "closed": model})
    with client_for(required_checks=("gaze", "closed"), fail_fast=True) as c:
        body = post(c).json()
        assert body["passed"] and body["states"]["closed"] == "PASS"
        if score is None or score >= .35:
            code = "GAZE_UNCERTAIN" if score is None else "GAZE_OFF_CAMERA"
            assert body["states"]["gaze"] == "WARNING" and body["warnings"][0]["code"] == code
            files = {"file": ("a.png", encode(), "image/png")}
            assert c.post(ROOT+"validate", files=files).json()["warnings"][0]["code"] == code
            assert c.post("/v1/faces", files=files).json()["face"]["warnings"][0]["code"] == code
        else:
            assert body["states"]["gaze"] == "PASS" and not body["warnings"]
        signals["closed"] = .99
        assert post(c).json()["code"] == "EYES_CLOSED"


def test_detail_ignores_sharp_border():
    import cv2
    from app.validation.measurements import detail_ratio
    face=IMG[:112,:112].copy()
    soft=cv2.GaussianBlur(face,(0,0),4)
    soft[:20]=face[:20]
    assert detail_ratio(soft)<.022<detail_ratio(face)


def test_smiling_portrait_and_strong_expression(monkeypatch, client_for):
    from app.validation.models import Landmarker

    class Expression(Landmarker):
        def __init__(self):
            self.scores = {"squint": .4121, "smile": .6483}

        def __call__(self, face):
            return self.scores

    runner = Expression()
    models = {name: Shared(runner, .35, .70) for name in runner.scores}
    monkeypatch.setattr("app.main.load_classifiers", lambda _: models)
    with client_for(quality_retake_first=True, required_checks=tuple(models)) as c:
        body = post(c).json()
        assert body["passed"] and body["summary"]["warnings"] == 2
        assert body["reasons"] == []
        runner.scores["smile"] = .70
        assert post(c).json()["code"] == "EXTREME_SMILE"
        runner.scores = {}
        assert post(c).json()["code"] == "INCONCLUSIVE"


@pytest.mark.parametrize("category", ["FACE_PAINT_DETECTED", "HEAVY_MAKEUP", "ANIMAL_DETECTED",
                                     "CARTOON_DETECTED", "STATUE_DETECTED", "PROSTHETIC_REVIEW"])
def test_portrait_categories(monkeypatch, client_for, category):
    from app.validation.portrait import subtype
    scores = {"human": .21, category: .29, "other": .23}
    assert subtype(scores) == category
    assert subtype(dict(scores, other=.285)) is None
    model = Shared(lambda _: {"portrait": .52, "subtype": category}, .504, .507)
    monkeypatch.setattr("app.main.load_classifiers", lambda _: {"portrait": model})
    with client_for(required_checks=("portrait",)) as c:
        response = post(c)
        body = response.json()
        assert response.status_code == 422
        assert body["code"] == body["errors"][0]["code"] == category
        assert body["reasons"] == [category] and body["message"] != category


@pytest.mark.parametrize("key,code", [("composite", "FACE_COMPOSITE_DETECTED"),
                                     ("manipulation", "FACE_MANIPULATED"),
                                     ("synthetic", "SYNTHETIC_FACE")])
def test_edit_screening(monkeypatch, client_for, key, code):
    from app.validation.portrait import EDIT_GROUPS, edit_scores
    calls = []
    scores = dict.fromkeys(EDIT_GROUPS, .21)
    scores[key] = .30
    def runner(image):
        calls.append(image.shape)
        return edit_scores(scores, .23)
    models = {name: Shared(runner, .507, .512) for name in EDIT_GROUPS}
    monkeypatch.setattr("app.main.load_classifiers", lambda _: models)
    with client_for(screen_edits=True, required_checks=tuple(models)) as c:
        r = post(c)
        assert len(calls) == 1
        assert r.status_code == 422 and r.json()["reasons"] == [code]
        scores[key] = .27
        assert post(c).json()["code"] == "INCONCLUSIVE"
        scores[key] = .23
        assert post(c).json()["passed"]


@pytest.mark.parametrize("label", ["CLOTH_OCCLUSION", "HAND_OCCLUSION", "HAIR_OCCLUSION",
                                   "OBJECT_OCCLUSION", "HEADWEAR_OCCLUSION",
                                   "EYEWEAR_OCCLUSION", "MASK_DETECTED", "FACE_OCCLUDED"])
def test_cover_before_mask(monkeypatch, client_for, label):
    from app.validation.portrait import cover_scores
    scores = cover_scores({label: .32, "other": .21}, .23)
    models = {"occlusion": Shared(lambda _: scores, .509, .513),
              "mask": Shared(lambda _: {"mask": .99}, .2, .8)}
    monkeypatch.setattr("app.main.load_classifiers", lambda _: models)
    with client_for(required_checks=tuple(models), screen_occlusion=True) as c:
        response = post(c)
        body = response.json()
        assert response.status_code == 422 and body["code"] == label
        assert body["action"] == "RETAKE"


def test_lower_face_barrier():
    from app.validation.portrait import lower_face_barrier, cover_scores
    assert not lower_face_barrier(IMG)
    covered = IMG.copy()
    covered[88:] = 235
    assert lower_face_barrier(covered)
    assert cover_scores({"hand": .35, "cloth": .349}, .2)["cover_type"] == "FACE_OCCLUDED"


@pytest.mark.parametrize("box,expected", [
    ((350, 350, 650, 650), "FACE_TOO_FAR"),
    ((375, 300, 625, 700), None),  # 10%
    ((100, 94, 900, 906), None),
    ((90, 90, 910, 910), "FACE_TOO_CLOSE"),
    ((100, 300, 500, 700), None),  # 20% offset
    ((99, 300, 499, 700), "FACE_OFF_CENTER"),
])
def test_position_limits(box, expected):
    from app.validation.policy import measure
    cfg = Settings(enable_position_check=True, min_face_area_ratio=.10,
                   max_face_area_ratio=.65, max_face_center_offset=.20)
    checks = measure(np.zeros((1000, 1000, 3), np.uint8), box, IMG, cfg)
    assert [c["code"] for c in checks if not c["passed"]] == ([expected] if expected else [])


@pytest.mark.parametrize("width,height,expected", [
    (99, 80, "FACE_TOO_FAR"), (100, 80, "WARNING"), (159, 100, "WARNING"),
    (160, 100, "PASS"), (320, 325, "PASS"), (321, 325, "FACE_TOO_CLOSE"),
])
def test_area_boundaries(client_for, face_factory, width, height, expected):
    box = (200-width/2, 200-height/2, 200+width/2, 200+height/2)
    face = face_factory(bbox=box, kps=face_factory().kps + 144)
    with client_for(face, enable_position_check=True) as c:
        body = post(c, encode(Image.fromarray(np.tile(IMG, (3,3,1))[:400,:400]))).json()
        if expected.startswith("FACE_"):
            assert body["code"] == expected and not body["passed"]
        else:
            assert body["passed"] and body["states"]["min_area"] == expected
            assert body["summary"]["warnings"] == int(expected == "WARNING")


def test_area_and_yaw_warnings(client_for, face_factory):
    kps = face_factory().kps + 144
    kps[2, 0] += 13.7
    face = face_factory(bbox=(140,140,260,260), kps=kps)
    files = {"file": ("a.png", encode(Image.fromarray(np.tile(IMG, (3,3,1))[:400,:400])), "image/png")}
    with client_for(face, enable_position_check=True) as c:
        for route in [ROOT+"validate", "/v1/faces"]:
            response = c.post(route, files=files)
            assert response.status_code in (200, 201), response.text
            body = response.json()
            warnings = body["face"]["warnings"] if route == "/v1/faces" else body["warnings"]
            assert {w["code"] for w in warnings} == {"FACE_TOO_FAR_WARNING", "POSE_YAW_WARNING"}


def test_split_seam():
    from app.validation.portrait import split_seam
    smooth = np.broadcast_to(np.arange(160, dtype=np.uint8)[None,:,None], IMG.shape).copy()
    assert split_seam(smooth) == 0
    smooth[:,80:] += 55
    assert split_seam(smooth) == 1
    assert split_seam(IMG) < .50


def test_no_face_animal(monkeypatch, engine_factory):
    scores = {"subtype": "ANIMAL_DETECTED"}
    model = Shared(lambda _: scores, .504, .507)
    monkeypatch.setattr("app.main.load_classifiers", lambda _: {"portrait": model})
    app = create_app(Settings(required_checks=("portrait",)), engine_factory(lambda _: []), FaceStore(":memory:"))
    with TestClient(app) as c:
        body = post(c).json()
        assert body["code"] == "ANIMAL_DETECTED" and body["metrics"] is None
        scores.clear()
        assert post(c).json()["code"] == "NO_FACE"


def test_covering_conflict_does_not_accept(monkeypatch, client_for):
    scores = {"portrait": .51, "paint": .51}
    models = {"portrait": Shared(lambda _: scores, .504, .507),
              "mask": Shared(lambda _: {"mask": .99}, .2, .8)}
    monkeypatch.setattr("app.main.load_classifiers", lambda _: models)
    with client_for(quality_retake_first=True, required_checks=tuple(models)) as c:
        body = post(c).json()
        assert not body["passed"] and body["code"] == "FACE_COVER_OR_PAINT"
        scores["portrait"] = .49
        assert post(c).json()["code"] == "MASK_DETECTED"


@pytest.mark.parametrize("score,primary_code", [(0.9, "MASK_DETECTED"), (0.1, "FACE_OFF_CENTER"),
                                                  (0.5, "FACE_OFF_CENTER")])
def test_off_center_cover_priority(client_for, monkeypatch, score, primary_code):
    mask = SimpleNamespace(low=.3, high=.7, score=lambda _: score)
    monkeypatch.setattr("app.main.load_classifiers", lambda _: {"mask": mask})
    with client_for(enable_position_check=True, max_face_center_offset=.05,
                    quality_retake_first=True, required_checks=("mask", "closed")) as client:
        for detailed in ("true", "false"):
            response = client.post(ROOT+"validate", files={"file": ("a.png", encode(), "image/png")},
                                   data={"detailed": detailed})
            body = response.json()
            assert response.status_code == 422
            assert body["code"] == body["reasons"][0] == primary_code, body
            assert "FACE_OFF_CENTER" in body["reasons"]
            assert ("MASK_DETECTED" in body["reasons"]) == (score == .9)
            assert body["metrics"]["offset"] == 15/160
            assert body["metrics"]["max_face_center_offset"] == .05
            if detailed == "true":
                assert body["errors"][0]["legacy_code"] == primary_code
                assert body["states"]["closed"] == "SKIPPED"
