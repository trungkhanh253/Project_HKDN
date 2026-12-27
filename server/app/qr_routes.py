from flask import Blueprint, jsonify
from redis.exceptions import RedisError

from app.attendance_context import CONTRACT
from app.auth import decode_jwt_token, extract_bearer_token, require_auth
from app.routes import error_response
from app.student_routes import require_student

qr_bp = Blueprint("attendance_qr", __name__)

QR_PROTOCOL = "IRIAEGIS_QR_V1"
QR_CAPTURE_CONTRACT = "LOCAL_ACTIVE_PASSIVE_PHOTO_V1"
QR_VERIFICATION_CONTRACT = "SERVER_FACE512_LIVENESS_V1"


@qr_bp.get("/attendance/qr/capabilities")
def qr_capabilities():
    """Giữ endpoint báo trạng thái tắt (enabled=False) để App Android ẩn luồng QR đã lược bỏ."""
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
                "enabled": False,
                "protocol": QR_PROTOCOL,
                "capture_contract": QR_CAPTURE_CONTRACT,
                "verification_contract": QR_VERIFICATION_CONTRACT,
                "context_contract": CONTRACT,
            }
        )
        response.headers["Cache-Control"] = "no-store"
        return response, 200

    if payload.get("principal_type") == "student":
        return require_student(body)()
    return require_auth(body)()
