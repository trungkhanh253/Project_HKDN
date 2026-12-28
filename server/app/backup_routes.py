"""API Sao lưu (Backup) và Khôi phục (Restore) dữ liệu hệ thống (chỉ SUPER_ADMIN)."""

import json
from uuid import uuid4

from flask import Blueprint, Response, current_app, jsonify, request

from app import db
from app.auth import require_auth
from app.models import AuditEvent
from app.routes import _get_authenticated_admin, error_response
from app.services.backup_service import (
    BackupError,
    BackupNotFoundError,
    BackupService,
    BackupValidationError,
)

backup_bp = Blueprint("system_backup", __name__)


def _require_super_admin_for_backup():
    admin, err = _get_authenticated_admin()
    if err is not None:
        return None, err
    if admin.role != "SUPER_ADMIN":
        return None, error_response(
            "FORBIDDEN",
            "Chỉ Super Admin được quyền sao lưu và khôi phục dữ liệu hệ thống.",
            403,
        )
    return admin, None


@backup_bp.route("/system/backups", methods=["POST"])
@require_auth
def create_system_backup():
    """Tạo bản sao lưu JSON snapshot mới cho toàn bộ dữ liệu hệ thống."""
    admin, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    note = None
    if request.is_json:
        body = request.get_json(silent=True)
        if body is not None:
            if not isinstance(body, dict):
                return error_response("INVALID_JSON", "Body request phải là JSON object.", 400)
            raw_note = body.get("note")
            if raw_note is not None:
                if not isinstance(raw_note, str) or len(raw_note.strip()) > 500:
                    return error_response(
                        "VALIDATION_ERROR",
                        "Ghi chú sao lưu (note) phải là chuỗi tối đa 500 ký tự.",
                        422,
                    )
                note = raw_note.strip() or None

    try:
        meta = BackupService.create_backup(created_by=admin.admin_id, note=note)
        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=admin.admin_id,
                action="SYSTEM_BACKUP_CREATE",
                target_type="BACKUP",
                target_id=meta["backup_id"],
                result="SUCCESS",
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("System backup creation failed")
        return error_response("BACKUP_FAILED", "Không thể tạo bản sao lưu hệ thống.", 500)

    return jsonify(
        {
            "status": "created",
            "message": "Tạo bản sao lưu dữ liệu thành công.",
            "backup": meta,
        }
    ), 201


@backup_bp.route("/system/backups", methods=["GET"])
@require_auth
def list_system_backups():
    """Liệt kê tất cả các bản sao lưu đang có trên máy chủ."""
    _, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    items = BackupService.list_backups()
    return jsonify(
        {
            "items": items,
            "backups": items,
            "total": len(items),
        }
    ), 200


@backup_bp.route("/system/backups/<string:backup_id>", methods=["GET"])
@require_auth
def get_system_backup(backup_id: str):
    """Xem hoặc tải về tệp JSON bản sao lưu theo backup_id."""
    _, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    try:
        snapshot, raw_bytes = BackupService.load_backup_snapshot(backup_id)
    except BackupValidationError as exc:
        return error_response("INVALID_BACKUP_ID", str(exc), 422)
    except BackupNotFoundError as exc:
        return error_response("BACKUP_NOT_FOUND", str(exc), 404)

    download_flag = (request.args.get("download") or "").strip().lower()
    if download_flag in ("1", "true", "yes"):
        return Response(
            raw_bytes,
            mimetype="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{backup_id}.json"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return jsonify(snapshot), 200


@backup_bp.route("/system/backups/<string:backup_id>", methods=["DELETE"])
@require_auth
def delete_system_backup(backup_id: str):
    """Xóa một tệp bản sao lưu đã lưu trên máy chủ."""
    admin, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    try:
        BackupService.delete_backup(backup_id)
        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=admin.admin_id,
                action="SYSTEM_BACKUP_DELETE",
                target_type="BACKUP",
                target_id=backup_id,
                result="SUCCESS",
            )
        )
        db.session.commit()
    except BackupValidationError as exc:
        return error_response("INVALID_BACKUP_ID", str(exc), 422)
    except BackupNotFoundError as exc:
        return error_response("BACKUP_NOT_FOUND", str(exc), 404)

    return jsonify(
        {
            "status": "deleted",
            "message": "Đã xóa bản sao lưu thành công.",
            "backup_id": backup_id,
        }
    ), 200


@backup_bp.route("/system/backups/<string:backup_id>/restore", methods=["POST"])
@require_auth
def restore_from_saved_backup(backup_id: str):
    """Khôi phục dữ liệu từ một bản sao lưu đã tồn tại trên máy chủ."""
    admin, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    try:
        snapshot, _ = BackupService.load_backup_snapshot(backup_id)
        result = BackupService.restore_snapshot(snapshot, mode=request.args.get("mode", "strict"))
        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=admin.admin_id,
                action="SYSTEM_BACKUP_RESTORE",
                target_type="BACKUP",
                target_id=backup_id,
                result="SUCCESS",
            )
        )
        db.session.commit()
    except BackupNotFoundError as exc:
        return error_response("BACKUP_NOT_FOUND", str(exc), 404)
    except BackupValidationError as exc:
        return error_response("INVALID_BACKUP_FILE", str(exc), 422)
    except BackupError as exc:
        return error_response("RESTORE_FAILED", str(exc), 500)

    return jsonify(
        {
            "status": "restored",
            "message": "Khôi phục dữ liệu từ bản sao lưu thành công.",
            "result": result,
        }
    ), 200


@backup_bp.route("/system/restore", methods=["POST"])
@require_auth
def restore_from_uploaded_backup():
    """Khôi phục dữ liệu từ tệp JSON sao lưu tải lên (multipart/form-data hoặc application/json)."""
    admin, err = _require_super_admin_for_backup()
    if err is not None:
        return err

    snapshot = None
    if request.mimetype == "multipart/form-data":
        uploaded = request.files.get("file")
        if uploaded is None or not uploaded.filename:
            return error_response(
                "MISSING_FILE",
                "Vui lòng tải lên tệp sao lưu JSON (trường 'file').",
                400,
            )
        raw_bytes = uploaded.read()
        if not raw_bytes:
            return error_response("EMPTY_FILE", "Tệp sao lưu tải lên bị rỗng.", 400)
        try:
            snapshot = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return error_response(
                "INVALID_BACKUP_FILE",
                "Tệp tải lên không đúng định dạng JSON UTF-8 hợp lệ.",
                422,
            )
    else:
        snapshot = request.get_json(silent=True)
        if not isinstance(snapshot, dict):
            return error_response(
                "INVALID_JSON",
                "Body request phải là JSON object bản sao lưu hoặc multipart/form-data chứa trường 'file'.",
                400,
            )

    try:
        result = BackupService.restore_snapshot(snapshot, mode=request.args.get("mode", "strict"))
        db.session.add(
            AuditEvent(
                request_id=str(uuid4()),
                actor_type="ADMIN",
                actor_id=admin.admin_id,
                action="SYSTEM_BACKUP_RESTORE",
                target_type="BACKUP",
                target_id=str(result.get("backup_id") or "uploaded"),
                result="SUCCESS",
            )
        )
        db.session.commit()
    except BackupValidationError as exc:
        return error_response("INVALID_BACKUP_FILE", str(exc), 422)
    except BackupError as exc:
        return error_response("RESTORE_FAILED", str(exc), 500)

    return jsonify(
        {
            "status": "restored",
            "message": "Khôi phục dữ liệu từ tệp sao lưu thành công.",
            "result": result,
        }
    ), 200
