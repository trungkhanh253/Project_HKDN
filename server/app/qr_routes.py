import hashlib
import hmac
import json
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from flask import Blueprint, g, jsonify, request
from redis.exceptions import RedisError

from app.attendance_context import CONTRACT
from app import db, routes
from app.auth import decode_jwt_token, extract_bearer_token, require_auth, valid_student_session
from app.checkins import _parse_attendance_date
from app.services.group2_attendance_service import schedule, class_date
from app.models import CheckinHistory, Enrollment, Student, StudentAccount, Subject
from app.routes import error_response, _get_authenticated_admin
from app.services import face_matching_service as face
from app.services.student_face_verification import matches_r50
from app.services.student_photo_service import StudentPhotoService
from app.services.face_service_client import (
    FaceServiceError, FaceQualityError, NoFaceDetectedError, InvalidImageFormatError,
    MultipleFacesDetectedError,
)
from app.repositories.checkin_repository import CheckinRepository
from app.session_policy import checkin_window
from app.student_routes import require_student

qr_bp = Blueprint("attendance_qr", __name__)

QR_PROTOCOL = "IRIAEGIS_QR_V1"
QR_CAPTURE_CONTRACT = "LOCAL_ACTIVE_PASSIVE_PHOTO_V1"
QR_VERIFICATION_CONTRACT = "SERVER_R50_PHOTO_V1"


@qr_bp.get("/attendance/qr/capabilities")
def qr_capabilities():
    token = extract_bearer_token()
    if not token:
        return error_response("MISSING_TOKEN", "Authentication required.", 401)

    try:
        payload = decode_jwt_token(token, expected_type="access")
    except (ValueError, TypeError, OverflowError):
        return error_response("INVALID_TOKEN", "Authentication required.", 401)
    except RedisError:
        return error_response(
            "AUTH_SERVICE_UNAVAILABLE",
            "Authentication service unavailable.",
            503,
        )

    def body():
        response = jsonify(
            {
                "enabled": True,
                "protocol": QR_PROTOCOL,
                "capture_contract": QR_CAPTURE_CONTRACT,
                "verification_contract": QR_VERIFICATION_CONTRACT,
                "context_contract": CONTRACT,
                "face_model": "r50",
                "checkin_content_type": "multipart/form-data",
            }
        )
        return response, 200

    if payload.get("principal_type") == "student":
        return require_student(body)()
    return require_auth(body)()


VN = timezone(timedelta(hours=7))
ROTATE = 15
TICKET_SECONDS = 120
LIMIT = 5
CODE = re.compile(r"IRIQR1\.([a-f0-9]{32})\.([0-9]{1,12})\.([a-f0-9]{64})")


@qr_bp.after_request
def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@qr_bp.errorhandler(RedisError)
def unavailable(exc):
    return error_response("QR_UNAVAILABLE", "QR service unavailable.", 503)


class QRFailure(Exception):
    def __init__(self, code, status, details=None):
        self.code, self.status, self.details = code, status, details


@qr_bp.errorhandler(QRFailure)
def failure(exc):
    return error_response(exc.code, exc.code.replace("_", " ").capitalize(),
                          exc.status, exc.details)


def _now():
    return datetime.now(timezone.utc)


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _window(subject, now):
    try:
        weekdays, first, last = schedule(subject.time_slot)
        begin = _parse_attendance_date(subject.semester_start_date)
        finish = _parse_attendance_date(subject.semester_end_date)
    except ValueError:
        raise QRFailure("NOT_CLASS_TIME", 409) from None

    # Anchor overnight classes and their late window to the scheduled day.
    local = now.astimezone(VN)
    from app.class_slots import calendar_data, slot, overnight_limit
    data = calendar_data(subject)
    day = class_date(subject, local)
    if not begin <= day <= finish:
        raise QRFailure("NOT_CLASS_TIME", 409)
    key = slot(data, day, local.strftime("%H:%M"), subject)
    if key in data.get("ignored", ()):
        raise QRFailure("NOT_CLASS_TIME", 409)
    if len(key) > 8:
        # Extra shifts only specify a start. Open the first 15 minutes, never infer a late window.
        start = datetime.strptime(key, "%Y%m%d %H:%M").replace(tzinfo=VN)
        if key[9:] <= overnight_limit(subject, day):
            start += timedelta(days=1)
        boundary = start + timedelta(minutes=15)
        if not start <= local < boundary:
            raise QRFailure("NOT_CLASS_TIME", 409)
        return start, boundary.timestamp()
    if day.weekday() not in weekdays:
        raise QRFailure("NOT_CLASS_TIME", 409)
    start = datetime.combine(day, first, VN)
    end = datetime.combine(day, last, VN)
    if last < first:
        end += timedelta(days=1)
    phase = checkin_window(local, start, end)
    if phase not in ("ON_TIME", "LATE"):
        raise QRFailure("NOT_CLASS_TIME", 409)
    boundary = (start if phase == "ON_TIME" else end) + timedelta(minutes=15)
    return start, boundary.timestamp()


def _read(cache, key):
    value = cache.get(key)
    return json.loads(value) if value else None


def _session(cache, sid, now):
    session = _read(cache, "qr:session:" + sid)
    if session and now.timestamp() <= session["expires"]:
        return session


def _sign(session, window):
    prefix = f"IRIQR1.{session['id']}.{window}"
    mac = hmac.new(bytes.fromhex(session["secret"]), prefix.encode(), "sha256")
    return prefix + "." + mac.hexdigest()


def _subject(subject_id, *, write=False, student=False):
    # Opening and closing take an exclusive lock. Students share the lock
    # until commit and re-read Redis after acquiring it to observe a close.
    subject = (Subject.query.filter_by(subject_id=subject_id, deleted_at=None)
               .populate_existing().with_for_update(read=not write).first())
    if not subject:
        if student:
            raise QRFailure("NOT_ENROLLED", 403)
        raise QRFailure("SUBJECT_NOT_FOUND", 404)
    return subject


def _history(subject, day, now):
    from app.class_slots import calendar_data, scoped
    query = CheckinHistory.query.filter(
        CheckinHistory.subject_id == subject.subject_id,
        CheckinHistory.checkin_date.in_([day.isoformat(), day.strftime("%d/%m/%Y")]),
    )
    return scoped(query, calendar_data(subject), day, now.astimezone(VN).strftime("%H:%M"), subject)


def _report(subject, session, start, now, expiry):
    enrolled = (Enrollment.query.join(Student)
                .filter(Enrollment.subject_id == subject.subject_id,
                        Enrollment.deleted_at.is_(None), Student.deleted_at.is_(None),
                        Enrollment.enrollment_status == "Enrolled"))
    present = (_history(subject, class_date(subject, now.astimezone(VN)), now).join(Student)
               .filter(CheckinHistory.deleted_at.is_(None), Student.deleted_at.is_(None),
                       Student.student_id.in_(enrolled.with_entities(Student.student_id))))
    clock = CheckinHistory.checkin_time
    order = [clock.desc().nulls_last(), CheckinHistory.checkin_id.desc()]
    if now.astimezone(VN).date() > class_date(subject, now.astimezone(VN)):
        # With a shared class date, 00:01 is newer than 23:59.
        order.insert(0, (clock < start.strftime("%H:%M")).desc().nulls_last())
    recent = (present.with_entities(Student.student_id, Student.full_name,
                                    clock).order_by(*order).limit(5).all())
    window = int(now.timestamp()) // ROTATE
    return jsonify(
        qr_session_id=session["id"], subject_id=subject.subject_id,
        subject_name=subject.subject_name, code=_sign(session, window),
        refresh_in=math.ceil(min(expiry, (window + 1) * ROTATE) - now.timestamp()),
        rotate_seconds=ROTATE,
        expires_at=datetime.fromtimestamp(expiry, timezone.utc).isoformat().replace("+00:00", "Z"),
        checked_in=present.with_entities(Student.student_id).distinct().count(),
        enrolled=enrolled.count(), recent=[dict(row._mapping) for row in recent],
    )


@qr_bp.post("/attendance/qr/sessions")
@qr_bp.get("/attendance/qr/sessions/<sid>")
@qr_bp.post("/attendance/qr/sessions/<sid>/close")
def manage(sid=None):
    admin, error = _get_authenticated_admin()
    if error:
        return error
    cache = routes._get_redis_conn()
    closing = sid is not None and request.method == "POST"
    if sid is None:
        subject_id = _body().get("subject_id")
        if not isinstance(subject_id, str) or not subject_id.strip() or "\0" in subject_id:
            raise QRFailure("INVALID_SUBJECT", 400)
    else:
        session = _session(cache, sid, _now())
        if not session:
            if closing:
                return jsonify(closed=True)
            raise QRFailure("QR_CLOSED", 404)
        subject_id = session["subject"]

    subject = _subject(subject_id, write=request.method == "POST")
    if admin.role != "SUPER_ADMIN" and admin.admin_id != subject.instructor_id:
        raise QRFailure("FORBIDDEN", 403)
    if closing:
        cache.delete("qr:session:" + sid)
        return jsonify(closed=True)

    now = _now()
    if sid:
        session = _session(cache, sid, now)
        if not session:
            raise QRFailure("QR_CLOSED", 404)
    start, boundary = _window(subject, now)
    if sid is None:
        pair = json.dumps([admin.admin_id, subject_id]).encode()
        key = "qr:open:" + hashlib.sha256(pair).hexdigest()
        previous = _read(cache, key)
        session = _session(cache, previous, now) if previous else None
        if not session or session.get("start") != start.isoformat():
            session = dict(id=uuid4().hex, subject=subject_id, day=class_date(subject, now.astimezone(VN)).isoformat(), start=start.isoformat(), secret=secrets.token_hex(32),
                           expires=min(now.timestamp() + 1800, boundary))
            ttl = max(1, math.ceil(session["expires"] - now.timestamp()))
            with cache.pipeline() as pipe:
                pipe.set("qr:session:" + session["id"], json.dumps(session), ex=ttl)
                pipe.set(key, json.dumps(session["id"]), ex=ttl)
                pipe.execute()
    if session.get("start") != start.isoformat():
        raise QRFailure("QR_CLOSED", 404)
    expiry = min(session["expires"], boundary)
    return _report(subject, session, start, now, expiry), 200 if sid else 201


def _ticket(cache, token, student_id, now):
    if isinstance(token, str) and re.fullmatch("[a-f0-9]{64}", token):
        ticket = _read(cache, "qr:ticket:" + token)
        if ticket and ticket["student"] == student_id and now.timestamp() < ticket["expires"]:
            return ticket["session"]
    raise QRFailure("TICKET_EXPIRED", 410)


def _locked_student(student_id):
    student = (Student.query.filter_by(student_id=student_id, deleted_at=None)
               .populate_existing().with_for_update().first())
    account = (StudentAccount.query.filter_by(account_id=g.student_token_payload["sub"])
               .populate_existing().with_for_update(of=StudentAccount).first())
    if (not student or not valid_student_session(g.student_token_payload, account)
            or account.student_id != student_id):
        raise QRFailure("INVALID_TOKEN", 401)
    return student


def _matches(stored):
    if set(request.files) != {"image"} or len(request.files.getlist("image")) != 1:
        raise QRFailure("INVALID_FACE", 422)
    try:
        image, extension = StudentPhotoService.validate_photo(request.files["image"])
        return matches_r50(image, extension, stored)
    except FaceQualityError as exc:
        raise QRFailure("FACE_QUALITY_FAILED", 422, {"reason": exc.reason_code or "QUALITY_REJECTED"}) from None
    except NoFaceDetectedError:
        raise QRFailure("FACE_NOT_DETECTED", 422) from None
    except MultipleFacesDetectedError:
        raise QRFailure("MULTIPLE_FACES", 422) from None
    except (ValueError, InvalidImageFormatError):
        raise QRFailure("INVALID_FACE", 422) from None
    except FaceServiceError:
        raise QRFailure("FACE_SERVICE_ERROR", 503) from None


@qr_bp.post("/student/me/qr-scan", defaults={"scan": True})
@qr_bp.post("/student/me/qr-checkin", defaults={"scan": False})
@require_student
def attend(scan):
    if scan:
        data = _body()
    else:
        # Vector-only JSON is not proof of a newly captured face.
        if (request.mimetype != "multipart/form-data" or set(request.form) != {"ticket"}
                or len(request.form.getlist("ticket")) != 1):
            raise QRFailure("INVALID_FACE", 422)
        data = request.form
    student_id = g.current_student_account.student_id
    cache = routes._get_redis_conn()
    if scan:
        code = data.get("code")
        match = CODE.fullmatch(code) if isinstance(code, str) else None
        if not match:
            raise QRFailure("QR_INVALID", 400)
        sid, window, _ = match.groups()
    else:
        sid = _ticket(cache, data.get("ticket"), student_id, _now())
    expired = "QR_EXPIRED" if scan else "TICKET_EXPIRED"
    session = _session(cache, sid, _now())
    if not session:
        raise QRFailure(expired, 410)
    if scan and not hmac.compare_digest(_sign(session, window), code):
        raise QRFailure("QR_INVALID", 400)

    subject = _subject(session["subject"], student=True)
    student = g.current_student_account.student if scan else _locked_student(student_id)
    enrollment = Enrollment.query.filter_by(
        subject_id=subject.subject_id, student_id=student_id,
        deleted_at=None, enrollment_status="Enrolled",
    )
    if not enrollment.with_for_update(read=scan).first():
        raise QRFailure("NOT_ENROLLED", 403)

    now = _now()
    if not _session(cache, sid, now):
        raise QRFailure(expired, 410)
    if scan:
        if int(now.timestamp()) // ROTATE - int(window) not in (0, 1):
            raise QRFailure("QR_EXPIRED", 410)
    else:
        _ticket(cache, data.get("ticket"), student_id, now)
    start, _ = _window(subject, now)
    day = class_date(subject, now.astimezone(VN))
    if session.get("start") != start.isoformat():
        raise QRFailure(expired, 410)
    stored, model, error = face.extract_student_stored_vector_and_model_512(student)
    if error or model != "r50":
        raise QRFailure("FACE_NOT_REGISTERED", 409)

    # The student row serializes attempts across tickets, even before a
    # check-in exists. The counter expires with the session, never the ticket.
    key = f"qr:failed:{sid}:{student_id}"
    if int(cache.get(key) or 0) >= LIMIT:
        raise QRFailure("TOO_MANY_ATTEMPTS", 429)
    history = _history(subject, day, now).filter_by(student_id=student_id)
    info = dict(subject_id=subject.subject_id, subject_name=subject.subject_name)
    if scan:
        token = secrets.token_hex(32)
        ticket = dict(session=sid, student=student_id, expires=now.timestamp() + TICKET_SECONDS)
        cache.set("qr:ticket:" + token, json.dumps(ticket), ex=TICKET_SECONDS)
        return jsonify(**info, ticket=token, ticket_seconds=TICKET_SECONDS,
                       already_checked_in=history.filter_by(deleted_at=None).first() is not None)

    row = history.order_by(CheckinHistory.deleted_at.desc().nulls_first()).with_for_update().first()
    # Waiting on a lecturer's correction can outlast the ticket or window.
    now = _now()
    _ticket(cache, data.get("ticket"), student_id, now)
    if not _session(cache, sid, now):
        raise QRFailure("TICKET_EXPIRED", 410)
    if _window(subject, now)[0] != start:
        raise QRFailure("TICKET_EXPIRED", 410)
    if row and row.deleted_at is not None:
        raise QRFailure("CHECKIN_CANCELLED", 409)
    if not _matches(stored):
        with cache.pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, max(1, math.ceil(session["expires"] - now.timestamp())))
            failures, _ = pipe.execute()
        raise QRFailure("FACE_NOT_MATCHED", 422, {"attempts_left": max(0, LIMIT - failures)})

    # Face-service may take time; recheck ticket and session expiry after verification.
    now = _now()
    _ticket(cache, data.get("ticket"), student_id, now)
    if not _session(cache, sid, now):
        raise QRFailure("TICKET_EXPIRED", 410)
    if _window(subject, now)[0] != start:
        raise QRFailure("TICKET_EXPIRED", 410)
    row, created = CheckinRepository.record_identified_checkin(
        student_id=student_id, subject_id=subject.subject_id,
        checkin_date=day.isoformat(), checkin_time=now.astimezone(VN).strftime("%H:%M:%S"),
    )
    if row is None:
        raise QRFailure("NOT_ENROLLED", 403)
    response = jsonify(**info, status="created" if created else "already_exists",
                       checkin_date=row.checkin_date, checkin_time=row.checkin_time)
    return response, 201 if created else 200
