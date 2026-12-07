"""
<<<<<<< HEAD
Bộ kiểm thử tự động cho TV4 - Module xác thực & nhận diện khuôn mặt 512 chiều (Tasks 10, 11, 12).

Kiểm tra toàn diện:
1. Đồng nhất toán học (Cosine Similarity, L2-Normalize, Batch Cosine Similarity, Threshold 0.40) với Nhóm 3 (Face-service).
2. Bộ nhận dữ liệu đa năng `ensure_vector_512` (list, ndarray, JSON string, bytes BLOB, dict `/v1/embeddings`).
3. Xác thực 1:1 (`verify_student_face_512`): đúng người (MATCHED), sai người (FACE_MISMATCH), biên ngưỡng (0.399 vs 0.400).
4. Nhận diện 1:N (`identify_student_face_512`): tìm đúng sinh viên trong lớp, chống nhập nhằng (AMBIGUOUS_MATCH), ẩn danh tính khi dưới ngưỡng.
5. Xử lý thiếu vector 512 (`MISSING_VECTOR_512`) ở cả 1:1 và 1:N.
6. Chặn vector/ảnh không hợp lệ (`INVALID_IMAGE_OR_VECTOR`): None, vector 192 chiều cũ, NaN/Inf, zero-vector, nhiều mặt/không có mặt từ Face-service.
7. Lọc xóa mềm (`Student.deleted_at` & `Enrollment.deleted_at`) và phân quyền giảng viên (`FORBIDDEN` vs `SUPER_ADMIN`).
8. Bảo mật Zero-Biometric Logging: Không ghi mảng số thực của vector sinh trắc vào log.
=======
Bộ kiểm thử tự động cho TV4 - Module Face Matching đa model MBF / R50 512D (Tasks 10, 11, 12).

Kiểm tra toàn diện theo Checklist nghiệm thu Phase C (05/12 - 06/12/2026):
1. Định danh model (`mbf` / `r50`) và ngưỡng riêng theo từng model (`FACE_SERVICE_THRESHOLD_MBF`, `FACE_SERVICE_THRESHOLD_R50`, mặc định tạm thời `0.40`).
2. CẤM TUYỆT ĐỐI so sánh chéo `r50` <-> `mbf` ở mọi tầng (`cosine_similarity`, `1:1`, `1:N`, `FaceMatchingService`).
3. Xác thực đúng người / sai người cho cả sinh viên model `mbf` mới lẫn sinh viên `r50` cũ.
4. Xử lý chặt sinh viên thiếu vector 512 (`MISSING_VECTOR_512`) và sinh viên có vector 512 nhưng `face_embedding_512_model=None` (`MISSING_MODEL_512` - không tự đoán model).
5. Gọi `FaceServiceClient.extract_embeddings(..., model=student_model, include_192=False)` đúng theo model của sinh viên và bắt đủ lỗi:
   - Không có mặt / Nhiều mặt / Ảnh hỏng -> `FaceNotDetectedError` (HTTP 422)
   - Timeout / Mất kết nối / Sai API key / Service trả sai model hoặc thiếu model -> `FaceServiceUnavailableError` (HTTP 503)
6. Phân quyền giảng viên (`403 FORBIDDEN`), lọc bản ghi xóa mềm và bảo mật Zero-Biometric Logging (`caplog`).
>>>>>>> origin/dtk
"""
from __future__ import annotations

import json
import logging
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest


def _ensure_stub_app_modules_if_needed():
<<<<<<< HEAD
    """
    Cho phép chạy bộ unit test độc lập ngay cả trên môi trường Python local chưa cài
    đầy đủ pgvector/flask_sqlalchemy (hoặc chạy trực tiếp trong container Docker).
    """
=======
    """Hỗ trợ chạy pytest độc lập trên môi trường local chưa cài pgvector/flask_sqlalchemy."""
>>>>>>> origin/dtk
    try:
        import app.models  # noqa: F401
        return
    except Exception:
        pass

    if "flask" not in sys.modules:
        flask_stub = types.ModuleType("flask")
        flask_stub.g = SimpleNamespace()
        flask_stub.has_app_context = lambda: False
        flask_stub.has_request_context = lambda: False
        flask_stub.request = SimpleNamespace(headers={}, form={})
        sys.modules["flask"] = flask_stub

<<<<<<< HEAD
    app_pkg = types.ModuleType("app")
    app_pkg.__path__ = ["app"]
    app_pkg.db = MagicMock()
    sys.modules["app"] = app_pkg

    class _FakeCol:
        def __init__(self, name: str):
            self.name = name

        def __eq__(self, other):
            return ("eq", self.name, other)

        def is_(self, other):
            return ("is", self.name, other)

        def asc(self):
            return ("asc", self.name)

    models_mod = types.ModuleType("app.models")

    class FakeSubject:
        subject_id = _FakeCol("subject_id")
        deleted_at = _FakeCol("deleted_at")
        query = MagicMock()

    class FakeStudent:
        student_id = _FakeCol("student_id")
        deleted_at = _FakeCol("deleted_at")
        query = MagicMock()

    class FakeEnrollment:
        student_id = _FakeCol("student_id")
        subject_id = _FakeCol("subject_id")
        deleted_at = _FakeCol("deleted_at")
        query = MagicMock()

    models_mod.Subject = FakeSubject
    models_mod.Student = FakeStudent
    models_mod.Enrollment = FakeEnrollment
=======
    # Đảm bảo package `app` trỏ đúng vào thư mục `server/app` thật để import `app.services.*` thật
    import os
    app_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "app"))
    app_pkg = types.ModuleType("app")
    app_pkg.__path__ = [app_dir]
    app_pkg.db = MagicMock()
    sys.modules["app"] = app_pkg

    models_mod = types.ModuleType("app.models")
    models_mod.Subject = MagicMock()
    models_mod.Student = MagicMock()
    models_mod.Enrollment = MagicMock()
>>>>>>> origin/dtk
    sys.modules["app.models"] = models_mod


_ensure_stub_app_modules_if_needed()

from app.services import face_matching_service as fms  # noqa: E402
from app.services.face_matching_service import (  # noqa: E402
    DEFAULT_MATCH_THRESHOLD_512,
    EMBEDDING_DIM_512,
    STATUS_AMBIGUOUS_MATCH,
    STATUS_FACE_MISMATCH,
<<<<<<< HEAD
    STATUS_FORBIDDEN,
    STATUS_INVALID_IMAGE_OR_VECTOR,
    STATUS_MATCHED,
    STATUS_MISSING_VECTOR_512,
    STATUS_NOT_ENROLLED,
    STATUS_STUDENT_NOT_FOUND,
    STATUS_SUBJECT_NOT_FOUND,
    InvalidFaceVectorError,
    batch_cosine_similarity,
    cosine_distance,
    cosine_similarity,
    ensure_vector_512,
    identify_student_face_512,
    is_match,
    l2_normalize,
    match_face_for_attendance,
    verify_student_face_512,
)


def _make_basis_vector(index: int, scale: float = 1.0) -> np.ndarray:
    """Tạo vector 512 chiều trực giao tại vị trí `index`."""
=======
    STATUS_FACE_VERIFICATION_FAILED,
    STATUS_FORBIDDEN,
    STATUS_INVALID_IMAGE_OR_VECTOR,
    STATUS_MATCHED,
    STATUS_MISSING_MODEL_512,
    STATUS_MISSING_VECTOR_512,
    STATUS_MODEL_MISMATCH,
    STATUS_NOT_ENROLLED,
    CrossModelComparisonError,
    FaceMatchingService,
    FaceNotDetectedError,
    FaceServiceUnavailableError,
    InvalidFaceModelError,
    InvalidFaceVectorError,
    batch_cosine_similarity,
    cosine_similarity,
    ensure_vector_512,
    get_match_threshold_512,
    identify_student_face_512,
    l2_normalize,
    match_face_for_attendance,
    normalize_face_model,
    verify_student_face_512,
)
from app.services.face_service_client import (  # noqa: E402
    FaceServiceTimeoutError,
    InvalidImageFormatError,
    MultipleFacesDetectedError,
    NoFaceDetectedError,
)


SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00" + b"\x11" * 128


def _make_basis_vector(index: int, scale: float = 1.0) -> np.ndarray:
>>>>>>> origin/dtk
    vec = np.zeros((EMBEDDING_DIM_512,), dtype=np.float32)
    vec[index % EMBEDDING_DIM_512] = float(scale)
    return vec


def _make_vector_with_similarity(base_vec: np.ndarray, target_sim: float, orth_index: int = 1) -> np.ndarray:
<<<<<<< HEAD
    """
    Tạo vector 512 chiều có Cosine Similarity chính xác bằng `target_sim` so với `base_vec`.
    v = target_sim * u + sqrt(1 - target_sim^2) * u_orth
    """
    u = l2_normalize(base_vec)
    orth = _make_basis_vector(orth_index)
    # Đảm bảo orth vuông góc với u
=======
    u = l2_normalize(base_vec)
    orth = _make_basis_vector(orth_index)
>>>>>>> origin/dtk
    orth = orth - float(np.dot(orth, u)) * u
    orth = l2_normalize(orth)
    sim = float(np.clip(target_sim, -1.0, 1.0))
    sin_val = float(np.sqrt(max(0.0, 1.0 - sim * sim)))
    return (sim * u + sin_val * orth).astype(np.float32)


@pytest.fixture
def mock_db_env(monkeypatch):
<<<<<<< HEAD
    """
    Thiết lập dữ liệu giả lập trong bộ nhớ cho Subject, Student, Enrollment
    để kiểm thử toàn bộ luồng nghiệp vụ 1:1 và 1:N của TV4.
    """
=======
>>>>>>> origin/dtk
    subjects = {}
    students = {}
    enrollments = []

    def add_subject(subject_id: str, instructor_id: str = "LEC_01", deleted_at=None):
        subj = SimpleNamespace(
            subject_id=subject_id,
            subject_name=f"Môn {subject_id}",
            instructor_id=instructor_id,
            deleted_at=deleted_at,
        )
        subjects[subject_id] = subj
        return subj

<<<<<<< HEAD
    def add_student(student_id: str, vec_512=None, full_name: str = None, deleted_at=None):
=======
    def add_student(
        student_id: str,
        vec_512=None,
        model_512: str = "mbf",
        full_name: str = None,
        deleted_at=None,
    ):
>>>>>>> origin/dtk
        stu = SimpleNamespace(
            student_id=student_id,
            full_name=full_name or f"Sinh viên {student_id}",
            face_embedding_512=vec_512,
<<<<<<< HEAD
=======
            face_embedding_512_model=model_512,
>>>>>>> origin/dtk
            face_embedding=None,
            deleted_at=deleted_at,
        )
        students[student_id] = stu
        return stu

    def enroll(student_id: str, subject_id: str, deleted_at=None):
        enr = SimpleNamespace(
            student_id=student_id,
            subject_id=subject_id,
            deleted_at=deleted_at,
        )
        enrollments.append(enr)
        return enr

    def subject_filter_by(**kw):
        q = MagicMock()
        sid = kw.get("subject_id")
        s = subjects.get(sid)
        if s is not None and ("deleted_at" not in kw or s.deleted_at == kw["deleted_at"]):
            q.first.return_value = s
        else:
            q.first.return_value = None
        return q

    def student_filter_by(**kw):
        q = MagicMock()
        sid = kw.get("student_id")
        s = students.get(sid)
        if s is not None and ("deleted_at" not in kw or s.deleted_at == kw["deleted_at"]):
            q.first.return_value = s
        else:
            q.first.return_value = None
        return q

    def enrollment_filter_by(**kw):
        q = MagicMock()
        sid = kw.get("student_id")
        sub_id = kw.get("subject_id")
        found = None
        for e in enrollments:
            if e.student_id == sid and e.subject_id == sub_id:
                if "deleted_at" not in kw or e.deleted_at == kw["deleted_at"]:
                    found = e
                    break
        q.first.return_value = found
        return q

    monkeypatch.setattr(
        fms,
        "Subject",
        SimpleNamespace(query=SimpleNamespace(filter_by=subject_filter_by)),
    )
    monkeypatch.setattr(
        fms,
        "Student",
        SimpleNamespace(
            student_id=MagicMock(asc=lambda: "student_id_asc"),
            deleted_at=MagicMock(is_=lambda x: ("is", x)),
            query=SimpleNamespace(filter_by=student_filter_by),
        ),
    )
    monkeypatch.setattr(
        fms,
        "Enrollment",
        SimpleNamespace(
            student_id=MagicMock(),
            subject_id=MagicMock(),
            deleted_at=MagicMock(is_=lambda x: ("is", x)),
            query=SimpleNamespace(filter_by=enrollment_filter_by),
        ),
    )

<<<<<<< HEAD
    # Mock db.session.query(Student).join(Enrollment, ...).filter(...).order_by(...).all()
    current_subject_holder = {"subject_id": None}
    orig_verify = fms._verify_subject_and_permission

    def wrapped_verify(subject_id: str, admin=None):
        current_subject_holder["subject_id"] = subject_id
        return orig_verify(subject_id, admin=admin)

    monkeypatch.setattr(fms, "_verify_subject_and_permission", wrapped_verify)

    def fake_session_query(model):
=======
    current_subject_holder = {"subject_id": None}
    orig_verify = fms._verify_subject_and_permission

    def wrapped_verify(subject_id: str, admin=None, model=None):
        current_subject_holder["subject_id"] = subject_id
        return orig_verify(subject_id, admin=admin, model=model)

    monkeypatch.setattr(fms, "_verify_subject_and_permission", wrapped_verify)

    def fake_session_query(model_cls):
>>>>>>> origin/dtk
        q = MagicMock()
        q.join.return_value = q
        q.filter.return_value = q
        q.order_by.return_value = q

        def all_fn():
            sub_id = current_subject_holder["subject_id"]
            res = []
            for e in enrollments:
                if e.subject_id == sub_id and e.deleted_at is None:
                    stu = students.get(e.student_id)
                    if stu is not None and stu.deleted_at is None:
                        res.append(stu)
            res.sort(key=lambda x: x.student_id)
            return res

        q.all.side_effect = all_fn
        return q

    monkeypatch.setattr(
        fms,
        "db",
        SimpleNamespace(session=SimpleNamespace(query=fake_session_query)),
    )

    return SimpleNamespace(
        add_subject=add_subject,
        add_student=add_student,
        enroll=enroll,
        subjects=subjects,
        students=students,
        enrollments=enrollments,
    )


# =====================================================================
<<<<<<< HEAD
# 1. TEST TOÁN HỌC & BỘ CHUẨN HÓA ĐẦU VÀO (TASK 10 & TASK 11)
# =====================================================================

def test_math_consistency_and_default_threshold():
    """Kiểm tra công thức Cosine Similarity, Distance, Batch và ngưỡng mặc định 0.40."""
    assert DEFAULT_MATCH_THRESHOLD_512 == pytest.approx(0.40)

    v1 = _make_basis_vector(0, scale=3.5)
    v2 = _make_vector_with_similarity(v1, 0.668, orth_index=1)  # Mean genuine của Nhóm 3
    v3 = _make_vector_with_similarity(v1, 0.262, orth_index=2)  # Max impostor của Nhóm 3

    sim_genuine = cosine_similarity(v1, v2)
    sim_impostor = cosine_similarity(v1, v3)

    assert sim_genuine == pytest.approx(0.668, abs=1e-5)
    assert cosine_distance(v1, v2) == pytest.approx(1.0 - 0.668, abs=1e-5)
    assert is_match(sim_genuine) is True

    assert sim_impostor == pytest.approx(0.262, abs=1e-5)
    assert is_match(sim_impostor) is False

    batch_sims = batch_cosine_similarity(v1, np.vstack([v2, v3]))
    assert batch_sims.shape == (2,)
    assert batch_sims[0] == pytest.approx(0.668, abs=1e-5)
    assert batch_sims[1] == pytest.approx(0.262, abs=1e-5)


def test_ensure_vector_512_supports_multiple_formats():
    """Hỗ trợ list, ndarray, chuỗi JSON, bytes BLOB và dict response từ Face-service (/v1/embeddings)."""
    raw_vec = _make_basis_vector(5, scale=2.0)

    # 1. Từ list[float]
    assert np.allclose(ensure_vector_512(raw_vec.tolist()), raw_vec)

    # 2. Từ chuỗi JSON (ví dụ đọc từ text/mock DB)
    json_str = json.dumps(raw_vec.tolist())
    assert np.allclose(ensure_vector_512(json_str), raw_vec)

    # 3. Từ bytes BLOB (2048 bytes little-endian float32)
    blob = raw_vec.astype("<f4").tobytes()
    assert np.allclose(ensure_vector_512(blob), raw_vec)

    # 4. Từ dict response của POST /v1/embeddings (Nhóm 3 / TV2 FaceServiceClient)
    face_service_resp = {
        "dim": 512,
        "embedding": raw_vec.tolist(),
        "dim_192": 192,
        "embedding_192": [0.1] * 192,
        "detector": "retinaface",
        "face": {"bbox": [10, 10, 100, 100], "det_score": 0.998, "face_count": 1},
    }
    assert np.allclose(ensure_vector_512(face_service_resp), raw_vec)
=======
# 1. TEST MODEL IDENTITY & THRESHOLD THEO MODEL (TASK 10)
# =====================================================================

def test_model_normalization_and_per_model_thresholds(monkeypatch):
    """Kiểm tra chuẩn hóa tên model ('mbf' / 'r50') và ngưỡng riêng theo biến môi trường từng model."""
    assert normalize_face_model("mbf") == "mbf"
    assert normalize_face_model("w600k_mbf.onnx") == "mbf"
    assert normalize_face_model("R50") == "r50"
    assert normalize_face_model("w600k_r50") == "r50"
    assert normalize_face_model(None, allow_none=True) is None

    with pytest.raises(InvalidFaceModelError):
        normalize_face_model("facenet_128")
    with pytest.raises(InvalidFaceModelError):
        normalize_face_model(None, allow_none=False)

    # Mặc định tạm thời cả mbf và r50 đều là 0.40
    monkeypatch.delenv("FACE_SERVICE_THRESHOLD_MBF", raising=False)
    monkeypatch.delenv("FACE_SERVICE_THRESHOLD_R50", raising=False)
    monkeypatch.delenv("MBF_MATCH_THRESHOLD", raising=False)
    monkeypatch.delenv("MATCH_THRESHOLD", raising=False)
    assert get_match_threshold_512(model="mbf") == pytest.approx(0.40)
    assert get_match_threshold_512(model="r50") == pytest.approx(0.40)
    assert DEFAULT_MATCH_THRESHOLD_512 == pytest.approx(0.40)

    # Khi Nhóm 3 chốt ngưỡng MBF mới qua env, MBF đổi ngưỡng riêng còn R50 giữ nguyên 0.40
    monkeypatch.setenv("FACE_SERVICE_THRESHOLD_MBF", "0.45")
    monkeypatch.setenv("FACE_SERVICE_THRESHOLD_R50", "0.40")
    assert get_match_threshold_512(model="mbf") == pytest.approx(0.45)
    assert get_match_threshold_512(model="r50") == pytest.approx(0.40)
    assert fms.is_threshold_provisional("mbf") is True
    assert fms.is_threshold_provisional("r50") is False


def test_cross_model_cosine_similarity_is_strictly_blocked():
    """Cấm tuyệt đối tính cosine_similarity chéo giữa r50 và mbf."""
    v = _make_basis_vector(0)
    with pytest.raises(CrossModelComparisonError):
        cosine_similarity(v, v, model_a="mbf", model_b="r50")

    assert cosine_similarity(v, v, model_a="mbf", model_b="mbf") == pytest.approx(1.0)
    assert cosine_similarity(v, v, model_a="r50", model_b="r50") == pytest.approx(1.0)
>>>>>>> origin/dtk


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        [],
<<<<<<< HEAD
        [0.1] * 192,  # Vector 192 chiều MobileFaceNet cũ truyền nhầm
        [0.1] * 511,
        [0.1] * 513,
        [0.0] * 512,  # Zero vector (norm = 0)
        [float("nan")] + [0.1] * 511,
        [float("inf")] + [0.1] * 511,
        [True] * 512,  # Boolean array
        "",
        "not-a-json",
        {"detail": "Không phát hiện khuôn mặt trong ảnh."},  # Lỗi 422 từ Face-service
        {"success": False, "code": "NO_FACE"},
        {"dim": 512, "embedding": [0.1] * 512, "face": {"face_count": 2}},  # Nhiều mặt trong ảnh
    ],
)
def test_ensure_vector_512_rejects_invalid_inputs(bad_input):
    """Mọi dữ liệu ảnh/vector lỗi đều phải bị chặn với InvalidFaceVectorError."""
=======
        [0.1] * 192,  # Chặn nhầm vector 192D MobileFaceNet
        [0.1] * 511,
        [0.0] * 512,  # Zero vector
        [float("nan")] + [0.1] * 511,
        [float("inf")] + [0.1] * 511,
        {"detail": "Không phát hiện khuôn mặt."},
        {"model": "unknown_model", "dim": 512, "embedding": [0.1] * 512},
        {"model": "mbf", "dim": 512, "embedding": [0.1] * 512, "face": {"face_count": 2}},
    ],
)
def test_ensure_vector_512_rejects_invalid_inputs(bad_input):
>>>>>>> origin/dtk
    with pytest.raises(InvalidFaceVectorError):
        ensure_vector_512(bad_input)


<<<<<<< HEAD
# =====================================================================
# 2. TEST XÁC THỰC 1:1 (VERIFY_STUDENT_FACE_512)
# =====================================================================

def test_1to1_genuine_and_impostor_and_threshold_boundary(mock_db_env):
    """Kiểm thử 1:1 đúng người, sai người và sát biên ngưỡng 0.399 vs 0.400."""
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    base_vec = _make_basis_vector(0)

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV001", vec_512=base_vec)
    mock_db_env.enroll("SV001", "IT001")

    # 1. Đúng người (similarity = 0.72 >= 0.40) -> MATCHED
    query_ok = _make_vector_with_similarity(base_vec, 0.72, orth_index=1)
    res_ok = match_face_for_attendance(query_ok, subject_id="IT001", student_id="SV001", admin=lec)
    assert res_ok.matched is True
    assert res_ok.status == STATUS_MATCHED
    assert res_ok.mode == "1:1"
    assert res_ok.student_id == "SV001"
    assert res_ok.http_status == 200
    assert res_ok.similarity == pytest.approx(0.72, abs=1e-4)

    # 2. Sai người (similarity = 0.21 < 0.40) -> FACE_MISMATCH
    query_bad = _make_vector_with_similarity(base_vec, 0.21, orth_index=2)
    res_bad = match_face_for_attendance(query_bad, subject_id="IT001", student_id="SV001", admin=lec)
    assert res_bad.matched is False
    assert res_bad.status == STATUS_FACE_MISMATCH
    assert res_bad.http_status == 422

    # 3. Sát biên ngưỡng: 0.399 -> FACE_MISMATCH, 0.401 -> MATCHED
    q_399 = _make_vector_with_similarity(base_vec, 0.399, orth_index=3)
    q_401 = _make_vector_with_similarity(base_vec, 0.401, orth_index=4)
    assert verify_student_face_512(q_399, "SV001", "IT001", admin=lec).matched is False
    assert verify_student_face_512(q_401, "SV001", "IT001", admin=lec).matched is True


def test_1to1_missing_vector_and_invalid_input(mock_db_env):
    """Kiểm thử sinh viên chưa có vector 512 và trường hợp truyền ảnh/vector không hợp lệ."""
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV_NO_VEC", vec_512=None)
    mock_db_env.enroll("SV_NO_VEC", "IT001")

    valid_query = _make_basis_vector(0)

    # Sinh viên chưa có face_embedding_512 -> MISSING_VECTOR_512
    res_missing = match_face_for_attendance(valid_query, subject_id="IT001", student_id="SV_NO_VEC", admin=lec)
    assert res_missing.matched is False
    assert res_missing.status == STATUS_MISSING_VECTOR_512
    assert res_missing.http_status == 422

    # Truyền vector 192 chiều hoặc dict báo lỗi ảnh không có khuôn mặt -> INVALID_IMAGE_OR_VECTOR
    res_inv = match_face_for_attendance([0.1] * 192, subject_id="IT001", student_id="SV_NO_VEC", admin=lec)
    assert res_inv.matched is False
    assert res_inv.status == STATUS_INVALID_IMAGE_OR_VECTOR
    assert res_inv.http_status == 422


# =====================================================================
# 3. TEST NHẬN DIỆN 1:N TRONG PHẠM VI MÔN HỌC & PHÂN QUYỀN
# =====================================================================

def test_1toN_identify_and_ambiguous_tie_break(mock_db_env):
    """Kiểm thử nhận diện 1:N trong lớp học, ẩn student_id khi không khớp, và phát hiện AMBIGUOUS_MATCH."""
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    mock_db_env.add_subject("IT001", instructor_id="LEC_01")

    v_sv1 = _make_basis_vector(0)
    v_sv2 = _make_basis_vector(1)
    v_sv3 = _make_basis_vector(2)

    mock_db_env.add_student("SV001", vec_512=v_sv1)
    mock_db_env.add_student("SV002", vec_512=v_sv2)
    mock_db_env.add_student("SV003", vec_512=v_sv3)
    mock_db_env.enroll("SV001", "IT001")
    mock_db_env.enroll("SV002", "IT001")
    # Lưu ý: SV003 KHÔNG ghi danh vào môn IT001

    # 1. Query khớp rõ ràng với SV002 (sim = 0.85)
    q_sv2 = _make_vector_with_similarity(v_sv2, 0.85, orth_index=10)
    res_1n = match_face_for_attendance(q_sv2, subject_id="IT001", student_id=None, admin=lec)
    assert res_1n.matched is True
    assert res_1n.status == STATUS_MATCHED
    assert res_1n.mode == "1:N"
    assert res_1n.student_id == "SV002"

    # 2. Query khớp với SV003 (người ngoài lớp IT001) -> Trong lớp IT001 phải trả về FACE_MISMATCH và student_id=None
    res_outsider = match_face_for_attendance(v_sv3, subject_id="IT001", student_id=None, admin=lec)
    assert res_outsider.matched is False
    assert res_outsider.status == STATUS_FACE_MISMATCH
    assert res_outsider.student_id is None

    # 3. Hai sinh viên trong lớp có vector quá sát nhau cùng >= 0.40 (margin < 0.05) -> AMBIGUOUS_MATCH
    v_sv4 = _make_vector_with_similarity(v_sv1, 0.999, orth_index=20)
    mock_db_env.add_student("SV004", vec_512=v_sv4)
    mock_db_env.enroll("SV004", "IT001")

    res_amb = identify_student_face_512(v_sv1, subject_id="IT001", admin=lec, min_margin=0.05)
    assert res_amb.matched is False
    assert res_amb.status == STATUS_AMBIGUOUS_MATCH
    assert res_amb.student_id is None
    assert len(res_amb.candidates) == 2


def test_rbac_and_soft_deleted_records(mock_db_env):
    """Kiểm thử phân quyền giảng viên (403 FORBIDDEN) và loại bỏ sinh viên/ghi danh đã xóa mềm."""
    lec1 = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    lec2 = SimpleNamespace(admin_id="LEC_02", role="ADMIN")
    super_adm = SimpleNamespace(admin_id="ADM_ROOT", role="SUPER_ADMIN")

    v_sv1 = _make_basis_vector(0)
    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV001", vec_512=v_sv1)
    enr = mock_db_env.enroll("SV001", "IT001")

    # 1. Giảng viên LEC_02 gọi môn của LEC_01 -> 403 FORBIDDEN
    res_forbidden = match_face_for_attendance(v_sv1, subject_id="IT001", student_id="SV001", admin=lec2)
    assert res_forbidden.matched is False
    assert res_forbidden.status == STATUS_FORBIDDEN
    assert res_forbidden.http_status == 403

    # 2. SUPER_ADMIN gọi môn của LEC_01 -> 200 MATCHED
    res_super = match_face_for_attendance(v_sv1, subject_id="IT001", student_id="SV001", admin=super_adm)
    assert res_super.matched is True
    assert res_super.status == STATUS_MATCHED

    # 3. Hủy ghi danh (xóa mềm Enrollment) -> 1:1 trả NOT_ENROLLED
    enr.deleted_at = "2026-11-27T00:00:00Z"
    res_unenrolled = match_face_for_attendance(v_sv1, subject_id="IT001", student_id="SV001", admin=lec1)
    assert res_unenrolled.matched is False
    assert res_unenrolled.status == STATUS_NOT_ENROLLED


def test_zero_biometric_logging(mock_db_env, caplog):
    """Đảm bảo tuyệt đối không có phần tử vector sinh trắc học nào bị ghi vào log."""
    caplog.set_level(logging.INFO, logger="face_matching_512")
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")

    secret_val = 0.7391824
    vec = np.zeros((EMBEDDING_DIM_512,), dtype=np.float32)
    vec[0] = secret_val
    vec[1] = 0.5123456

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV001", vec_512=vec)
    mock_db_env.enroll("SV001", "IT001")

    match_face_for_attendance(vec, subject_id="IT001", student_id="SV001", admin=lec)
    match_face_for_attendance([0.1] * 192, subject_id="IT001", student_id="SV001", admin=lec)

    logged_text = caplog.text
    assert "0.7391824" not in logged_text
    assert "0.5123456" not in logged_text


# =====================================================================
# 4. TEST ADAPTER FACEMATCHINGSERVICE TƯƠNG THÍCH 100% VỚI TV5 (TUYÊN)
# =====================================================================

def test_tv5_face_matching_service_adapter_compatibility():
    """Kiểm tra class FaceMatchingService tương thích hoàn toàn với POST /attendance/face của TV5."""
    from app.services.face_matching_service import (
        FaceMatchingService,
        FaceNotDetectedError,
        FaceServiceUnavailableError,
    )

    v_stu = _make_basis_vector(3)
    student = SimpleNamespace(student_id="SV_TV5", face_embedding_512=v_stu, face_embedding=None)
    sample_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00" + b"\x00" * 64

    # 1. Tích hợp với FaceServiceClient (TV2) trả về dict /v1/embeddings khớp người (sim = 0.68 >= 0.40)
    q_ok = _make_vector_with_similarity(v_stu, 0.68, orth_index=7)
    fake_client_ok = SimpleNamespace(
        extract_embedding=lambda img_bytes: {"dim": 512, "embedding": q_ok.tolist(), "face": {"face_count": 1}}
    )
    ok, score, msg = FaceMatchingService.verify_face(student, sample_jpeg, face_service_client=fake_client_ok)
    assert ok is True
    assert score == pytest.approx(0.68, abs=1e-3)

    # 2. Khác người (sim = 0.19 < 0.40) -> ok = False
    q_bad = _make_vector_with_similarity(v_stu, 0.19, orth_index=8)
    fake_client_bad = SimpleNamespace(
        extract_embedding=lambda img_bytes: {"dim": 512, "embedding": q_bad.tolist(), "face": {"face_count": 1}}
    )
    ok2, score2, _ = FaceMatchingService.verify_face(student, sample_jpeg, face_service_client=fake_client_bad)
    assert ok2 is False
    assert score2 == pytest.approx(0.19, abs=1e-3)

    # 3. Ảnh rác / không đúng định dạng JPEG/PNG/WebP -> FaceNotDetectedError
    with pytest.raises(FaceNotDetectedError):
        FaceMatchingService.verify_face(student, b"not-an-image-file-at-all-123456")

    # 4. Sinh viên chưa có vector 512 -> trả (False, 0.0, message)
    student_no_vec = SimpleNamespace(student_id="SV_EMPTY", face_embedding_512=None, face_embedding=[0.1] * 192)
    ok3, score3, msg3 = FaceMatchingService.verify_face(student_no_vec, sample_jpeg, face_service_client=fake_client_ok)
    assert ok3 is False
    assert score3 == 0.0
    assert "512" in msg3

    # 5. Mock handler của TV5 hoạt động đúng
    FaceMatchingService.set_mock_handler(lambda s, img: (True, 0.91, "Mock OK"))
    try:
        ok4, score4, msg4 = FaceMatchingService.verify_face(student, sample_jpeg)
        assert (ok4, score4, msg4) == (True, 0.91, "Mock OK")
    finally:
        FaceMatchingService.reset_mock_handler()

    assert issubclass(FaceServiceUnavailableError, Exception)

=======
def test_ensure_vector_512_supports_valid_formats():
    raw_vec = _make_basis_vector(4, scale=2.0)
    assert np.allclose(ensure_vector_512(raw_vec.tolist()), raw_vec)
    assert np.allclose(ensure_vector_512(json.dumps(raw_vec.tolist())), raw_vec)
    assert np.allclose(ensure_vector_512(raw_vec.astype("<f4").tobytes()), raw_vec)
    assert np.allclose(
        ensure_vector_512({"model": "mbf", "dim": 512, "embedding": raw_vec.tolist()}),
        raw_vec,
    )
    sims = batch_cosine_similarity(raw_vec, np.vstack([raw_vec]))
    assert sims[0] == pytest.approx(1.0)


# =====================================================================
# 2. TEST 1:1 VÀ 1:N: ĐÚNG/SAI NGƯỜI, THIẾU MODEL, CHẶN SO CHÉO R50/MBF
# =====================================================================

def test_1to1_mbf_and_r50_match_mismatch_and_block_cross_model(mock_db_env):
    """Kiểm thử 1:1 đúng người, sai người cho cả MBF/R50 và chặn so sánh chéo R50 <-> MBF."""
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    v_mbf = _make_basis_vector(0)
    v_r50 = _make_basis_vector(1)

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV_MBF", vec_512=v_mbf, model_512="mbf")
    mock_db_env.add_student("SV_R50", vec_512=v_r50, model_512="r50")
    mock_db_env.enroll("SV_MBF", "IT001")
    mock_db_env.enroll("SV_R50", "IT001")

    # 1. Đúng người cùng model MBF -> MATCHED
    q_mbf_ok = {"model": "mbf", "dim": 512, "embedding": _make_vector_with_similarity(v_mbf, 0.75, 5).tolist()}
    res_ok = match_face_for_attendance(q_mbf_ok, subject_id="IT001", student_id="SV_MBF", admin=lec)
    assert res_ok.matched is True
    assert res_ok.status == STATUS_MATCHED
    assert res_ok.model == "mbf"

    # 2. Sai người cùng model MBF -> FACE_MISMATCH
    q_mbf_bad = {"model": "mbf", "dim": 512, "embedding": _make_vector_with_similarity(v_mbf, 0.20, 6).tolist()}
    res_bad = match_face_for_attendance(q_mbf_bad, subject_id="IT001", student_id="SV_MBF", admin=lec)
    assert res_bad.matched is False
    assert res_bad.status == STATUS_FACE_MISMATCH

    # 3. Sinh viên cũ lưu R50: nếu truyền vector MBF (dù con số giống hệt 100%!) -> BẮT BUỘC CHẶN MODEL_MISMATCH
    q_wrong_model = {"model": "mbf", "dim": 512, "embedding": v_r50.tolist()}
    res_cross = verify_student_face_512(q_wrong_model, student_id="SV_R50", subject_id="IT001", admin=lec)
    assert res_cross.matched is False
    assert res_cross.status == STATUS_MODEL_MISMATCH
    assert res_cross.http_status == 422

    # 4. Sinh viên cũ lưu R50: truyền đúng vector R50 -> MATCHED
    q_r50_ok = {"model": "r50", "dim": 512, "embedding": _make_vector_with_similarity(v_r50, 0.65, 7).tolist()}
    res_r50 = verify_student_face_512(q_r50_ok, student_id="SV_R50", subject_id="IT001", admin=lec)
    assert res_r50.matched is True
    assert res_r50.model == "r50"


def test_missing_vector_and_null_model_identity_rejected(mock_db_env):
    """Sinh viên thiếu vector 512 hoặc có vector 512 nhưng face_embedding_512_model=None phải bị từ chối."""
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    v = _make_basis_vector(2)

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV_NO_VEC", vec_512=None, model_512=None)
    mock_db_env.add_student("SV_NULL_MODEL", vec_512=v, model_512=None)
    mock_db_env.enroll("SV_NO_VEC", "IT001")
    mock_db_env.enroll("SV_NULL_MODEL", "IT001")

    q_mbf = {"model": "mbf", "dim": 512, "embedding": v.tolist()}

    # Thiếu vector 512
    r1 = verify_student_face_512(q_mbf, "SV_NO_VEC", "IT001", admin=lec)
    assert r1.matched is False
    assert r1.status == STATUS_MISSING_VECTOR_512

    # Có vector 512 nhưng model=None -> MISSING_MODEL_512 (không tự đoán r50 hay mbf)
    r2 = verify_student_face_512(q_mbf, "SV_NULL_MODEL", "IT001", admin=lec)
    assert r2.matched is False
    assert r2.status == STATUS_MISSING_MODEL_512

    # Vector query thô không truyền query_model -> MISSING_MODEL_512
    r3 = verify_student_face_512(v.tolist(), "SV_NULL_MODEL", "IT001", admin=lec, query_model=None)
    assert r3.matched is False
    assert r3.status == STATUS_MISSING_MODEL_512


def test_1toN_filters_strictly_by_same_model_and_rbac(mock_db_env):
    """Nhận diện 1:N chỉ quét ứng viên cùng model trong môn, bỏ qua khác model, xóa mềm và kiểm tra RBAC."""
    lec1 = SimpleNamespace(admin_id="LEC_01", role="ADMIN")
    lec2 = SimpleNamespace(admin_id="LEC_02", role="ADMIN")

    v_target = _make_basis_vector(0)
    v_other = _make_basis_vector(1)

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    # SV_R50 có vector trùng 100% với v_target nhưng thuộc model 'r50'!
    mock_db_env.add_student("SV_R50", vec_512=v_target, model_512="r50")
    mock_db_env.add_student("SV_MBF", vec_512=v_other, model_512="mbf")
    mock_db_env.enroll("SV_R50", "IT001")
    enr_mbf = mock_db_env.enroll("SV_MBF", "IT001")

    # 1. Truy vấn bằng MBF với vector v_target -> KHÔNG ĐƯỢC khớp nhầm sang SV_R50!
    q_mbf_target = {"model": "mbf", "dim": 512, "embedding": v_target.tolist()}
    res_no_cross = identify_student_face_512(q_mbf_target, subject_id="IT001", admin=lec1)
    assert res_no_cross.matched is False
    assert res_no_cross.status == STATUS_FACE_MISMATCH
    assert res_no_cross.student_id is None

    # 2. Truy vấn bằng MBF khớp với SV_MBF -> MATCHED SV_MBF
    q_mbf_ok = {"model": "mbf", "dim": 512, "embedding": _make_vector_with_similarity(v_other, 0.82, 9).tolist()}
    res_mbf_ok = identify_student_face_512(q_mbf_ok, subject_id="IT001", admin=lec1)
    assert res_mbf_ok.matched is True
    assert res_mbf_ok.student_id == "SV_MBF"
    assert res_mbf_ok.model == "mbf"

    # 3. Giảng viên khác môn bị chặn 403 FORBIDDEN
    res_forb = identify_student_face_512(q_mbf_ok, subject_id="IT001", admin=lec2)
    assert res_forb.status == STATUS_FORBIDDEN
    assert res_forb.http_status == 403

    # 4. Nếu xóa mềm enrollment của SV_MBF thì lớp chỉ còn SV_R50 -> truy vấn MBF báo MODEL_MISMATCH
    enr_mbf.deleted_at = "2026-12-06T00:00:00Z"
    res_only_r50 = identify_student_face_512(q_mbf_ok, subject_id="IT001", admin=lec1)
    assert res_only_r50.matched is False
    assert res_only_r50.status == STATUS_MODEL_MISMATCH

    # 5. Kiểm tra chống nhập nhằng AMBIGUOUS_MATCH cùng model R50
    v_r50_twin = _make_vector_with_similarity(v_target, 0.999, 12)
    mock_db_env.add_student("SV_R50_2", vec_512=v_r50_twin, model_512="r50")
    mock_db_env.enroll("SV_R50_2", "IT001")
    res_amb = identify_student_face_512(v_target, subject_id="IT001", admin=lec1, query_model="r50", min_margin=0.05)
    assert res_amb.status == STATUS_AMBIGUOUS_MATCH

    # 6. Sinh viên chưa ghi danh ở 1:1 -> NOT_ENROLLED
    mock_db_env.add_student("SV_OUT", vec_512=v_other, model_512="mbf")
    assert verify_student_face_512(q_mbf_ok, "SV_OUT", "IT001", admin=lec1).status == STATUS_NOT_ENROLLED


# =====================================================================
# 3. TEST FACEMATCHINGSERVICE GỌI FACESERVICECLIENT (TV2) & BẮT LỖI SERVICE
# =====================================================================

def test_face_matching_service_calls_client_with_exact_student_model(monkeypatch):
    """Đảm bảo FaceMatchingService gọi client.extract_embeddings đúng với model của từng sinh viên (mbf / r50)."""
    v_mbf = _make_basis_vector(3)
    v_r50 = _make_basis_vector(4)

    stu_mbf = SimpleNamespace(student_id="SV_1", face_embedding_512=v_mbf, face_embedding_512_model="mbf")
    stu_r50 = SimpleNamespace(student_id="SV_2", face_embedding_512=v_r50, face_embedding_512_model="r50")

    called_args = []

    class TrackingFakeClient:
        def extract_embeddings(self, image_bytes, filename="checkin.jpg", *, model=None, include_192=False):
            called_args.append({"model": model, "include_192": include_192})
            vec = _make_vector_with_similarity(v_mbf if model == "mbf" else v_r50, 0.71, 10)
            return {
                "model": model,
                "dim": 512,
                "embedding": vec.tolist(),
                "dim_192": None,
                "embedding_192": None,
                "detector": "retinaface",
            }

    client = TrackingFakeClient()
    monkeypatch.setenv("FACE_SERVICE_THRESHOLD_MBF", "0.42")
    monkeypatch.setenv("FACE_SERVICE_THRESHOLD_R50", "0.40")

    # 1. Gọi với sinh viên MBF -> yêu cầu model='mbf', include_192=False, ngưỡng 0.42
    out_mbf = FaceMatchingService.verify_face_with_model(stu_mbf, SAMPLE_JPEG, face_service_client=client)
    assert out_mbf.matched is True
    assert out_mbf.model == "mbf"
    assert out_mbf.threshold == pytest.approx(0.42)
    assert out_mbf.score == pytest.approx(0.71, abs=1e-3)
    assert called_args[-1] == {"model": "mbf", "include_192": False}

    # 2. Gọi với sinh viên R50 -> yêu cầu model='r50', include_192=False, ngưỡng 0.40
    ok_r50, score_r50, _ = FaceMatchingService.verify_face(stu_r50, SAMPLE_JPEG, face_service_client=client)
    assert ok_r50 is True
    assert score_r50 == pytest.approx(0.71, abs=1e-3)
    assert called_args[-1] == {"model": "r50", "include_192": False}


def test_face_matching_service_missing_vector_or_null_model_does_not_call_remote():
    """Nếu sinh viên thiếu vector 512 hoặc model=None, từ chối ngay mà không gọi Face Service."""
    v = _make_basis_vector(5)
    stu_no_vec = SimpleNamespace(student_id="SV_A", face_embedding_512=None, face_embedding_512_model=None)
    stu_null_model = SimpleNamespace(student_id="SV_B", face_embedding_512=v, face_embedding_512_model=None)

    never_called_client = MagicMock()
    never_called_client.extract_embeddings.side_effect = AssertionError("Không được gọi Face Service!")

    out1 = FaceMatchingService.verify_face_with_model(stu_no_vec, SAMPLE_JPEG, face_service_client=never_called_client)
    assert out1.matched is False
    assert out1.status == STATUS_MISSING_VECTOR_512
    assert out1.http_status == 422

    out2 = FaceMatchingService.verify_face_with_model(stu_null_model, SAMPLE_JPEG, face_service_client=never_called_client)
    assert out2.matched is False
    assert out2.status == STATUS_MISSING_MODEL_512
    assert out2.http_status == 422


@pytest.mark.parametrize(
    "client_exc,expected_exc",
    [
        (NoFaceDetectedError("Không thấy khuôn mặt"), FaceNotDetectedError),
        (MultipleFacesDetectedError("Có 2 khuôn mặt trong ảnh"), FaceNotDetectedError),
        (InvalidImageFormatError("Ảnh hỏng"), FaceNotDetectedError),
        (FaceServiceTimeoutError("Timeout 15s"), FaceServiceUnavailableError),
        (FaceServiceUnavailableError("Connection refused"), FaceServiceUnavailableError),
    ],
)
def test_face_matching_service_propagates_client_errors_correctly(client_exc, expected_exc):
    """Kiểm tra ánh xạ chuẩn lỗi 422 (ảnh/mặt) và lỗi 503 (timeout/mạng) từ FaceServiceClient."""
    stu = SimpleNamespace(
        student_id="SV_ERR",
        face_embedding_512=_make_basis_vector(0),
        face_embedding_512_model="mbf",
    )
    failing_client = SimpleNamespace(
        extract_embeddings=MagicMock(side_effect=client_exc)
    )
    with pytest.raises(expected_exc):
        FaceMatchingService.verify_face_with_model(stu, SAMPLE_JPEG, face_service_client=failing_client)


def test_face_matching_service_rejects_wrong_or_missing_model_in_service_response():
    """Nếu Face Service trả sai model ('r50' khi yêu cầu 'mbf') hoặc thiếu trường 'model', phải chặn bằng 503."""
    v = _make_basis_vector(0)
    stu_mbf = SimpleNamespace(student_id="SV_M", face_embedding_512=v, face_embedding_512_model="mbf")

    wrong_model_client = SimpleNamespace(
        extract_embeddings=lambda *a, **kw: {"model": "r50", "dim": 512, "embedding": v.tolist()}
    )
    with pytest.raises(FaceServiceUnavailableError):
        FaceMatchingService.verify_face_with_model(stu_mbf, SAMPLE_JPEG, face_service_client=wrong_model_client)

    missing_model_client = SimpleNamespace(
        extract_embeddings=lambda *a, **kw: {"dim": 512, "embedding": v.tolist()}
    )
    with pytest.raises(FaceServiceUnavailableError):
        FaceMatchingService.verify_face_with_model(stu_mbf, SAMPLE_JPEG, face_service_client=missing_model_client)


def test_zero_biometric_logging(mock_db_env, caplog):
    """Đảm bảo không ghi giá trị phần tử vector hoặc byte ảnh thô vào log."""
    caplog.set_level(logging.INFO, logger="face_matching_512")
    lec = SimpleNamespace(admin_id="LEC_01", role="ADMIN")

    vec = np.zeros((EMBEDDING_DIM_512,), dtype=np.float32)
    vec[0] = 0.7391824
    vec[1] = 0.5123456

    mock_db_env.add_subject("IT001", instructor_id="LEC_01")
    mock_db_env.add_student("SV001", vec_512=vec, model_512="mbf")
    mock_db_env.enroll("SV001", "IT001")

    match_face_for_attendance(
        {"model": "mbf", "dim": 512, "embedding": vec.tolist()},
        subject_id="IT001",
        student_id="SV001",
        admin=lec,
    )
    assert "0.7391824" not in caplog.text
    assert "0.5123456" not in caplog.text
>>>>>>> origin/dtk
