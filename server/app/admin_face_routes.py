"""API đăng ký ảnh, xem ảnh và xác thực khuôn mặt 512 chiều cho tài khoản Admin."""

from uuid import uuid4

from flask import Blueprint, Response, current_app, jsonify, request

from app import db
from app.auth import require_auth
from app.models import AuditEvent
from app.repositories.admin_repository import AdminRepository
from app.routes import _get_authenticated_admin, error_response
from app.services.admin_face_service import (
    AdminFaceAlreadyRegisteredError,
    AdminFaceError,
    AdminFaceService,
    AdminPhotoService,
)
from app.services.face_matching_service import FaceNotDetectedError
from app.services.face_service_client import (
    FaceQualityError,
    FaceServiceAuthError,
    FaceServiceError,
    FaceServiceModelMismatchError,
    FaceServiceTimeoutError,
    FaceServiceUnavailableError,
    InvalidImageFormatError,
    InvalidModelError,
    MultipleFacesDetectedError,
    NoFaceDetectedError,
)
from app.services.student_photo_service import PhotoValidationError

admin_face_bp = Blueprint("admin_face", __name__)


def _check_admin_face_access(current_admin, target_admin_id: str):
    """SUPER_ADMIN được thao tác mọi tài khoản Admin; ADMIN chỉ thao tác trên chính mình."""
    if current_admin.role != "SUPER_ADMIN" and current_admin.admin_id != target_admin_id:
        return None, error_response(
            "FORBIDDEN",
            "Bạn chỉ được thao tác dữ liệu khuôn mặt cho chính tài khoản của mình.",
            403,
        )

    target_admin = AdminRepository.get_by_id(target_admin_id)
    if target_admin is None:
        return None, error_response(
            "ADMIN_NOT_FOUND",
            f"Không tìm thấy tài khoản quản trị viên '{target_admin_id}'.",
            404,
        )

    return target_admin, None


def _verify_admin_face_response(current_admin, target_admin):
    image_file = request.files.get("image") or request.files.get("photo")
    if image_file is None or not image_file.filename:
        return error_response(
            "MISSING_IMAGE",
            "Thiếu tệp ảnh khuôn mặt (trường 'image' hoặc 'photo' trong multipart/form-data).",
            422,
        )

    try:
        outcome = AdminFaceService.verify_admin_face(target_admin, image_file)
    except FaceQualityError as exc:
        return error_response(
            "FACE_QUALITY_FAILED", str(exc), 422,
            details={"reason": exc.reason_code or "QUALITY_REJECTED"},
        )
    except MultipleFacesDetectedError as exc:
        return error_response("MULTIPLE_FACES", str(exc), 422)
    except InvalidImageFormatError as exc:
        return error_response("INVALID_IMAGE", str(exc), 422)
    except FaceNotDetectedError as exc:
        return error_response(
            "FACE_NOT_DETECTED",
            str(exc) or "Không phát hiện được khuôn mặt hợp lệ trong ảnh.",
            422,
        )
    except FaceServiceTimeoutError:
        return error_response(
            "FACE_SERVICE_TIMEOUT",
            "Face Service xử lý quá thời gian.",
            504,
        )
    except FaceServiceUnavailableError as exc:
        return error_response(
            "FACE_SERVICE_ERROR",
            str(exc) or "Dịch vụ nhận diện khuôn mặt tạm thời không phản hồi.",
            503,
        )
    except Exception:
        current_app.logger.exception("Admin face verification failed")
        return error_response(
            "INTERNAL_ERROR",
            "Không thể xác thực khuôn mặt quản trị viên.",
            500,
        )

    if not outcome.matched:
        return error_response(
            outcome.status,
            outcome.message,
            outcome.http_status,
            details={
                "admin_id": target_admin.admin_id,
                "score": round(float(outcome.score), 4),
                "threshold": round(float(outcome.threshold), 4),
                "model": outcome.model,
            },
        )

    db.session.add(
        AuditEvent(
            request_id=str(uuid4()),
            actor_type="ADMIN",
            actor_id=current_admin.admin_id,
            action="ADMIN_FACE_VERIFY",
            target_type="ADMIN",
            target_id=target_admin.admin_id,
            result="SUCCESS",
        )
    )
    db.session.commit()

    return jsonify(
        {
            "verified": True,
            "matched": True,
            "status": outcome.status,
            "admin_id": target_admin.admin_id,
            "score": round(float(outcome.score), 4),
            "threshold": round(float(outcome.threshold), 4),
            "threshold_provisional": outcome.threshold_provisional,
            "model": outcome.model,
            "message": outcome.message,
        }
    ), 200


@admin_face_bp.route("/admins/<string:admin_id>/face", methods=["POST"])
@require_auth
def register_admin_face(admin_id: str):
    """Đăng ký hoặc cập nhật ảnh khuôn mặt 512 chiều (mbf) cho quản trị viên."""
    current_admin, err = _get_authenticated_admin()
    if err is not None:
        return err

    target_admin, access_err = _check_admin_face_access(current_admin, admin_id)
    if access_err is not None:
        return access_err

    photo = request.files.get("photo") or request.files.get("image")
    if photo is None or not photo.filename:
        return error_response(
            "INVALID_PHOTO",
            "Vui lòng tải lên tệp ảnh khuôn mặt (trường 'photo' hoặc 'image').",
            400,
        )

    try:
        updated_admin = AdminFaceService.register_admin_face(target_admin.admin_id, photo)
        if updated_admin is None:
            return error_response(
                "ADMIN_NOT_FOUND",
                f"Không tìm thấy tài khoản quản trị viên '{admin_id}'.",
                404,
            )

        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=current_admin.admin_id,
                action="ADMIN_FACE_REGISTER",
                target_type="ADMIN",
                target_id=updated_admin.admin_id,
                result="SUCCESS",
            )
        )
        db.session.commit()

    except AdminFaceAlreadyRegisteredError as exc:
        db.session.rollback()
        dup_id = exc.admin_id if current_admin.role == "SUPER_ADMIN" else None
        return error_response(
            "FACE_ALREADY_REGISTERED",
            str(exc),
            409,
            details={"admin_id": dup_id},
        )
    except PhotoValidationError as exc:
        db.session.rollback()
        return error_response("INVALID_PHOTO", str(exc), 400)
    except (
        InvalidImageFormatError,
        NoFaceDetectedError,
        MultipleFacesDetectedError,
        FaceQualityError,
    ) as exc:
        db.session.rollback()
        return error_response("INVALID_FACE_IMAGE", str(exc), 422)
    except FaceServiceTimeoutError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_TIMEOUT",
            "Face Service xử lý quá thời gian.",
            504,
        )
    except FaceServiceAuthError:
        db.session.rollback()
        current_app.logger.error("Face Service từ chối API key khi đăng ký ảnh Admin.")
        return error_response(
            "FACE_SERVICE_AUTH_ERROR",
            "Server không xác thực được với Face Service.",
            502,
        )
    except (FaceServiceModelMismatchError, InvalidModelError):
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_MODEL_MISMATCH",
            "Face Service trả về mô hình không khớp (cần model mbf 512).",
            502,
        )
    except FaceServiceUnavailableError:
        db.session.rollback()
        return error_response(
            "FACE_SERVICE_UNAVAILABLE",
            "Face Service chưa sẵn sàng.",
            503,
        )
    except FaceServiceError:
        db.session.rollback()
        current_app.logger.exception("Face Service failed during admin face registration")
        return error_response(
            "FACE_SERVICE_ERROR",
            "Face Service không thể xử lý ảnh quản trị viên.",
            502,
        )
    except (AdminFaceError, ValueError) as exc:
        db.session.rollback()
        return error_response("VALIDATION_ERROR", str(exc), 422)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Admin face registration failed")
        return error_response(
            "INTERNAL_ERROR",
            "Không thể đăng ký khuôn mặt quản trị viên.",
            500,
        )

    return jsonify(
        {
            "status": "updated",
            "message": "Đăng ký khuôn mặt quản trị viên thành công.",
            "model": updated_admin.face_embedding_512_model,
            "admin": updated_admin.to_dict(include_password=False),
        }
    ), 200


@admin_face_bp.route("/admins/<string:admin_id>/photo", methods=["GET"])
@require_auth
def get_admin_photo(admin_id: str):
    """Lấy ảnh khuôn mặt đã đăng ký của quản trị viên."""
    current_admin, err = _get_authenticated_admin()
    if err is not None:
        return err

    target_admin, access_err = _check_admin_face_access(current_admin, admin_id)
    if access_err is not None:
        return access_err

    try:
        content = AdminPhotoService.read_photo(target_admin.photo_path)
    except (FileNotFoundError, PhotoValidationError):
        return error_response(
            "PHOTO_NOT_FOUND",
            "Không tìm thấy ảnh quản trị viên.",
            404,
        )

    if content.startswith(b"\xff\xd8\xff"):
        mimetype = "image/jpeg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        mimetype = "image/png"
    else:
        return error_response("PHOTO_NOT_FOUND", "Ảnh quản trị viên không hợp lệ.", 404)

    return Response(
        content,
        mimetype=mimetype,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@admin_face_bp.route("/admins/<string:admin_id>/face/verify", methods=["POST"])
@require_auth
def verify_admin_face(admin_id: str):
    """Xác thực khuôn mặt 1:1 (512 chiều) cho tài khoản quản trị viên."""
    current_admin, err = _get_authenticated_admin()
    if err is not None:
        return err

    target_admin, access_err = _check_admin_face_access(current_admin, admin_id)
    if access_err is not None:
        return access_err

    return _verify_admin_face_response(current_admin, target_admin)


@admin_face_bp.route("/auth/face-verify", methods=["POST"])
@require_auth
def verify_current_admin_face():
    """Xác thực khuôn mặt 1:1 cho chính quản trị viên đang đăng nhập."""
    current_admin, err = _get_authenticated_admin()
    if err is not None:
        return err

    return _verify_admin_face_response(current_admin, current_admin)
