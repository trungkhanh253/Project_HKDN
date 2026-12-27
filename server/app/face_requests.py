"""Lecturer review for first registration and migration to R50."""
import base64
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from flask import Blueprint, Response, g, jsonify, request
from redis.exceptions import RedisError, WatchError
from sqlalchemy import event, inspect
from sqlalchemy.exc import SQLAlchemyError

from app import db, routes
from app.auth import valid_student_session
from app.models import Admin, Enrollment, Student, StudentAccount, Subject
from app.routes import error_response
from app.services.face_matching_service import extract_student_stored_vector_and_model_512
from app.services.student_photo_service import StudentPhotoService
from app.services.student_face_verification import extract_r50
from app.services.face_service_client import (
    FaceServiceError, FaceQualityError, NoFaceDetectedError,
    InvalidImageFormatError, MultipleFacesDetectedError,
)
from app.services.student_registration_service import (
    FaceAlreadyRegisteredError, FirstFaceConflict, StudentRegistrationService as Registration,
)
from app.student_routes import require_student

face_bp = Blueprint("face_requests", __name__)
DAY = 86400
VIETNAM = timezone(timedelta(hours=7))


@face_bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@face_bp.errorhandler(RedisError)
def unavailable(_error):
    db.session.rollback()
    return error_response("SERVICE_UNAVAILABLE", "Không thể truy cập yêu cầu khuôn mặt.", 503)


def _key(sid):
    return f"face:pending:{sid}"


# Covers both REST and sync writes. Run while the database still holds its row lock.
@event.listens_for(Student, "after_delete")
@event.listens_for(StudentAccount, "after_delete")
def _removed(mapper, connection, target):
    routes._get_redis_conn().delete(_key(target.student_id))


@event.listens_for(Student, "after_update")
@event.listens_for(StudentAccount, "after_update")
def _disabled(mapper, connection, target):
    if target.deleted_at is not None and inspect(target).attrs.deleted_at.history.has_changes():
        _removed(mapper, connection, target)


@face_bp.get("/student/me/face")
@require_student
def face_status():
    student = g.current_student_account.student
    _, model, error = extract_student_stored_vector_and_model_512(student)
    return jsonify(registered=not error and model == "r50",
                   needs_update=Registration.needs_r50_update(student),
                   pending=bool(routes._get_redis_conn().exists(_key(student.student_id))))


@face_bp.post("/student/me/face-request")
@require_student
def submit():
    sid = g.current_student_account.student_id
    if Registration.request_reference(g.current_student_account.student) is None:
        return _registered()
    try:
        if (set(request.files) != {"photo"} or len(request.files.getlist("photo")) != 1
                or set(request.form) - {"face_embedding_512", "face_embedding_512_model"}):
            raise ValueError
        # Old Android requests can still include their vector/model, but they
        # are intentionally ignored. Validate the actual uploaded photo.
        photo, extension = StudentPhotoService.validate_photo(request.files["photo"])
        if extension != ".jpg":
            raise ValueError
    except (ValueError, OverflowError, RecursionError):
        return error_response("VALIDATION_ERROR", "Cần ảnh JPEG hợp lệ.", 422)

    student = Student.query.filter_by(student_id=sid).populate_existing().with_for_update().first()
    account = (StudentAccount.query.filter_by(student_id=sid).populate_existing()
               .with_for_update(of=StudentAccount).first())
    if not student or not valid_student_session(g.student_token_payload, account):
        return error_response("INVALID_TOKEN", "Phiên đã hết hiệu lực.", 401)
    reference = Registration.request_reference(student)
    if reference is None:
        return _registered()

    now = datetime.now(VIETNAM)
    cache = routes._get_redis_conn()
    counter = f"face:daily:{now.date()}:{sid}"
    if int(cache.get(counter) or 0) >= 5:
        return error_response("RATE_LIMITED", "Chỉ được gửi 5 yêu cầu mỗi ngày.", 429)
    with cache.pipeline() as pipe:
        pipe.incr(counter).expire(counter, DAY).execute()
    try:
        extract_r50(photo, extension)
    except FaceQualityError as exc:
        return error_response("FACE_QUALITY_FAILED", str(exc), 422,
                              details={"reason": exc.reason_code or "QUALITY_REJECTED"})
    except NoFaceDetectedError as exc:
        return error_response("FACE_NOT_DETECTED", str(exc), 422)
    except MultipleFacesDetectedError as exc:
        return error_response("MULTIPLE_FACES", str(exc), 422)
    except InvalidImageFormatError as exc:
        return error_response("INVALID_IMAGE", str(exc), 422)
    except FaceServiceError:
        return error_response("FACE_SERVICE_ERROR", "Face Service unavailable.", 503)
    key = _key(sid)
    with cache.pipeline() as pipe:
        pipe.delete(key)
        pipe.hset(key, mapping={
            "id": uuid4().hex, "time": now.isoformat(), "reference": reference,
            "photo": base64.b64encode(photo),
        }).expire(key, DAY)
        pipe.execute()
    return jsonify(pending=True), 202


def _registered():
    return error_response("FACE_ALREADY_REGISTERED", "Sinh viên đã đăng ký khuôn mặt.", 409)


def _reviewer(subject_id):
    admin, error = routes._get_authenticated_admin()
    if error:
        return None, error
    subject = Subject.query.filter_by(subject_id=subject_id, deleted_at=None).first()
    if not subject:
        return None, error_response("SUBJECT_NOT_FOUND", "Không tìm thấy môn học.", 404)
    if admin.role != "SUPER_ADMIN" and subject.instructor_id != admin.admin_id:
        return None, error_response("FORBIDDEN", "Bạn không phụ trách lớp này.", 403)
    return admin.admin_id, None


def _roster(subject_id):
    return (Student.query.join(Enrollment, Enrollment.student_id == Student.student_id)
            .join(StudentAccount, StudentAccount.student_id == Student.student_id)
            .filter(Student.deleted_at.is_(None), StudentAccount.deleted_at.is_(None),
                    Enrollment.subject_id == subject_id, Enrollment.deleted_at.is_(None),
                    Enrollment.enrollment_status == "Enrolled"))


def _text(value):
    return value.decode() if isinstance(value, bytes) else value


def _pending(subject_id, cache):
    rows = (_roster(subject_id).with_entities(Student.student_id, Student.full_name,
                                              Student.photo_path).order_by(Student.student_id).all())
    with cache.pipeline(transaction=False) as pipe:
        for sid, _, _ in rows:
            pipe.hmget(_key(sid), ["id", "time", "reference"])
        metadata = pipe.execute()
    return {
        _text(rid): dict(request_id=_text(rid), student_id=sid, full_name=name,
                         requested_at=_text(timestamp), has_reference_photo=bool(path),
                         replaces_existing=bool(reference))
        for (sid, name, path), (rid, timestamp, reference) in zip(rows, metadata) if rid
    }


@face_bp.get("/subjects/<subject_id>/face-requests")
def list_pending(subject_id):
    _, error = _reviewer(subject_id)
    if error:
        return error
    return jsonify(items=list(_pending(subject_id, routes._get_redis_conn()).values()))


@face_bp.get("/subjects/<subject_id>/face-requests/<request_id>/photo")
def pending_photo(subject_id, request_id):
    _, error = _reviewer(subject_id)
    if error:
        return error
    cache = routes._get_redis_conn()
    item = _pending(subject_id, cache).get(request_id)
    if item:
        rid, photo = cache.hmget(_key(item["student_id"]), ["id", "photo"])
        if _text(rid) == request_id:
            return Response(base64.b64decode(photo), mimetype="image/jpeg")
    return error_response("REQUEST_NOT_FOUND", "Không tìm thấy yêu cầu.", 404)


def _decide(cache, subject_id, admin_id, sid, rid, approve):
    # Recheck ownership and enrollment for every independently committed decision.
    reviewer = (Admin.query.filter_by(admin_id=admin_id, deleted_at=None)
                .populate_existing().with_for_update(read=True).first())
    subject = (Subject.query.filter_by(subject_id=subject_id, deleted_at=None)
               .populate_existing().with_for_update(read=True).first())
    if not reviewer or not subject or (reviewer.role != "SUPER_ADMIN"
                                       and subject.instructor_id != admin_id):
        return "FORBIDDEN"
    # Same lock order as QR: subject, student, account, enrollment.
    student = (Student.query.filter_by(student_id=sid, deleted_at=None)
               .populate_existing().with_for_update().first())
    account = (StudentAccount.query.filter_by(student_id=sid, deleted_at=None)
               .populate_existing().with_for_update(of=StudentAccount).first())
    enrollment = (Enrollment.query.filter_by(student_id=sid, subject_id=subject_id,
                  deleted_at=None, enrollment_status="Enrolled").with_for_update().first())
    if not student or not account or not enrollment:
        return "REQUEST_NOT_FOUND"

    # The row lock excludes replacement. Consume atomically, including on a
    # definitive duplicate or conflict, without ever persisting pending data in SQL.
    key = _key(sid)
    if _text(cache.hget(key, "id")) != rid:
        return "REQUEST_NOT_FOUND"
    photo, reference = cache.hmget(key, ["photo", "reference"])
    if photo is None:
        return "REQUEST_NOT_FOUND"
    if approve:
        try:
            Registration.approve_face_request(
                sid, base64.b64decode(photo), _text(reference) or ""
            )
        except (FirstFaceConflict, FaceAlreadyRegisteredError):
            _delete_current(cache, key, rid)
            raise
    _delete_current(cache, key, rid, committed=approve)
    return None


def _delete_current(cache, key, rid, committed=False):
    # An approval commits in Registration. Never delete a new replacement.
    with cache.pipeline() as pipe:
        try:
            pipe.watch(key)
            if _text(pipe.hget(key, "id")) == rid:
                pipe.multi()
                pipe.delete(key)
                pipe.execute()
        except WatchError:
            pass
        except RedisError:
            if not committed:
                raise


@face_bp.post("/subjects/<subject_id>/face-requests/decision")
def decide(subject_id):
    admin_id, error = _reviewer(subject_id)
    if error:
        return error
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error_response("INVALID_JSON", "Cần đối tượng JSON.", 400)
    approve, reject = body.get("approve", []), body.get("reject", [])
    if (set(body) - {"approve", "reject"} or not isinstance(approve, list)
            or not isinstance(reject, list) or len(approve) + len(reject) > 200
            or any(not isinstance(i, str) or not i.strip() for i in approve + reject)
            or len(set(approve + reject)) != len(approve) + len(reject)):
        return error_response("VALIDATION_ERROR", "Danh sách yêu cầu không hợp lệ hoặc trùng.", 422)

    cache = routes._get_redis_conn()
    pending = _pending(subject_id, cache)
    result = dict(approved=[], rejected=[], failed=[])
    for action, ids in (("approved", approve), ("rejected", reject)):
        for rid in ids:
            sid = pending.get(rid, {}).get("student_id")
            try:
                reason = (_decide(cache, subject_id, admin_id, sid, rid, action == "approved")
                          if sid else "REQUEST_NOT_FOUND")
            except FirstFaceConflict:
                reason = "FACE_ALREADY_REGISTERED"
            except FaceAlreadyRegisteredError:
                reason = "FACE_DUPLICATE"
            except FaceQualityError:
                reason = "FACE_QUALITY_FAILED"
            except (NoFaceDetectedError, MultipleFacesDetectedError, InvalidImageFormatError):
                reason = "INVALID_FACE"
            except FaceServiceError:
                reason = "FACE_SERVICE_ERROR"
            except (ValueError, SQLAlchemyError, OSError, RedisError):
                reason = "REGISTRATION_FAILED"
            finally:
                db.session.rollback()  # release locks on rejection or failure
            if reason:
                result["failed"].append(dict(student_id=sid, reason=reason))
            else:
                result[action].append(sid)
    return jsonify(result)
