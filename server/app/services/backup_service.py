"""Dịch vụ sao lưu (Backup) và khôi phục (Restore) dữ liệu hệ thống dạng JSON snapshot có kiểm chứng SHA-256."""

import base64
import hashlib
import hmac
import json
import os
import re
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import sqlalchemy as sa

from app import db
from app.models import (
    Admin,
    CheckinHistory,
    EmailRecipient,
    Enrollment,
    Student,
    StudentAccount,
    Subject, AttendanceSession, SessionRoster, SessionStateEvent, SessionResult,
    SessionResultEvent,
)
from app.class_slots import ClassSlots
from app.mobile_routes import JoinDate, SpotCheck, TourCompletion
from app.collaboration_models import (
    CollaborationReceipt, RemoteException, RemoteExceptionDecision, LocalAttendanceImport,
)
from app.qr_models import ClassroomContext

BACKUP_FORMAT_VERSION = "1.0"
BACKUP_ID_RE = re.compile(r"^bkp_[0-9]{8}_[0-9]{6}_[a-f0-9]{6}$")

# Thứ tự bảng từ cha -> con để đảm bảo toàn vẹn khóa ngoại khi khôi phục
BACKUP_TABLES: List[Tuple[str, Any]] = [
    ("admin", Admin),
    ("subjects", Subject),
    ("students", Student),
    ("enrollments", Enrollment),
    ("checkin_history", CheckinHistory),
    ("email_recipients", EmailRecipient),
    ("student_accounts", StudentAccount),
]

LEGACY_TABLES = {name for name, _ in BACKUP_TABLES}
BACKUP_TABLES.extend((model.__tablename__, model) for model in (
    AttendanceSession, SessionRoster, SessionStateEvent, SessionResult, SessionResultEvent,
    JoinDate, ClassSlots, SpotCheck, ClassroomContext, TourCompletion,
    RemoteException, RemoteExceptionDecision, LocalAttendanceImport, CollaborationReceipt,
))

BACKUP_TABLE_MAP: Dict[str, Any] = dict(BACKUP_TABLES)

SCHEMA_REVISION = 2
VECTOR_COLUMNS = {"face_embedding", "face_embedding_512"}


class BackupError(ValueError):
    pass


class BackupNotFoundError(BackupError):
    pass


class BackupValidationError(BackupError):
    pass


def _serialize_value(col_name: str, val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat() + "Z"
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, (bytes, memoryview)):
        return base64.b64encode(val).decode("ascii")
    if col_name in VECTOR_COLUMNS:
        if hasattr(val, "tolist"):
            return [float(x) for x in val.tolist()]
        return [float(x) for x in val]
    return val


def _parse_datetime(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1]
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise BackupValidationError(f"Định dạng thời gian không hợp lệ trong bản sao lưu: '{raw}'.")


def _serialize_row(model_cls: Any, row: Any) -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    for col in model_cls.__table__.columns:
        col_name = col.name
        data[col_name] = _serialize_value(col_name, getattr(row, col_name))
    return data


def _compute_tables_checksum(tables_payload: Dict[str, List[Dict[str, Any]]]) -> str:
    canonical = json.dumps(
        tables_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _lock_snapshot_tables(tables, *, writing):
    # All reads in one snapshot must see the same committed sessions and outcomes.
    if db.engine.dialect.name == "postgresql":
        names = ", ".join(name for name, _ in BACKUP_TABLES if name in tables)
        mode = "SHARE ROW EXCLUSIVE" if writing else "SHARE"
        db.session.execute(sa.text(f"LOCK TABLE {names} IN {mode} MODE"))


class BackupService:
    """Quản lý tạo, liệt kê, tải về, xóa và khôi phục các bản sao lưu JSON snapshot."""

    @classmethod
    def _backup_directory(cls) -> Path:
        return Path(os.getenv("BACKUP_DIR", "backups")).resolve()

    @classmethod
    def _resolve_backup_path(cls, backup_id: str) -> Path:
        if not isinstance(backup_id, str) or not BACKUP_ID_RE.match(backup_id):
            raise BackupValidationError("Mã bản sao lưu (backup_id) không hợp lệ.")
        backup_dir = cls._backup_directory()
        file_path = (backup_dir / f"{backup_id}.json").resolve()
        if file_path.parent != backup_dir:
            raise BackupValidationError("Đường dẫn bản sao lưu không hợp lệ.")
        return file_path

    @classmethod
    def create_backup(cls, created_by: str, note: Optional[str] = None) -> Dict[str, Any]:
        now = datetime.utcnow()
        backup_id = f"bkp_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"

        tables_payload: Dict[str, List[Dict[str, Any]]] = {}
        counts: Dict[str, int] = {}

        _lock_snapshot_tables(BACKUP_TABLE_MAP, writing=False)
        for table_name, model_cls in BACKUP_TABLES:
            pk_cols = list(model_cls.__table__.primary_key.columns)
            rows = model_cls.query.order_by(*pk_cols).all()
            serialized = [_serialize_row(model_cls, r) for r in rows]
            tables_payload[table_name] = serialized
            counts[table_name] = len(serialized)

        checksum = _compute_tables_checksum(tables_payload)

        snapshot = {
            "format_version": BACKUP_FORMAT_VERSION,
            "schema_revision": SCHEMA_REVISION,
            "backup_id": backup_id,
            "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "created_by": created_by,
            "note": note.strip() if isinstance(note, str) and note.strip() else None,
            "checksum_sha256": checksum,
            "counts": counts,
            "tables": tables_payload,
        }

        backup_dir = cls._backup_directory()
        backup_dir.mkdir(parents=True, exist_ok=True)
        file_path = cls._resolve_backup_path(backup_id)

        raw_bytes = json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")
        with file_path.open("wb") as f:
            f.write(raw_bytes)

        return {
            "backup_id": backup_id,
            "filename": file_path.name,
            "format_version": BACKUP_FORMAT_VERSION,
            "schema_revision": SCHEMA_REVISION,
            "created_at": snapshot["created_at"],
            "created_by": created_by,
            "note": snapshot["note"],
            "size_bytes": len(raw_bytes),
            "checksum_sha256": checksum,
            "counts": counts,
        }

    @classmethod
    def list_backups(cls) -> List[Dict[str, Any]]:
        backup_dir = cls._backup_directory()
        if not backup_dir.is_dir():
            return []

        items: List[Dict[str, Any]] = []
        for path in backup_dir.glob("bkp_*.json"):
            if not path.is_file():
                continue
            backup_id = path.stem
            if not BACKUP_ID_RE.match(backup_id):
                continue
            try:
                raw_text = path.read_text(encoding="utf-8")
                data = json.loads(raw_text)
                items.append(
                    {
                        "backup_id": data.get("backup_id", backup_id),
                        "filename": path.name,
                        "format_version": data.get("format_version", BACKUP_FORMAT_VERSION),
                        "created_at": data.get("created_at"),
                        "created_by": data.get("created_by"),
                        "note": data.get("note"),
                        "size_bytes": path.stat().st_size,
                        "checksum_sha256": data.get("checksum_sha256"),
                        "counts": data.get("counts", {}),
                    }
                )
            except Exception:
                continue

        items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
        return items

    @classmethod
    def load_backup_snapshot(cls, backup_id: str) -> Tuple[Dict[str, Any], bytes]:
        file_path = cls._resolve_backup_path(backup_id)
        if not file_path.is_file():
            raise BackupNotFoundError(f"Không tìm thấy bản sao lưu '{backup_id}'.")

        raw_bytes = file_path.read_bytes()
        try:
            snapshot = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BackupValidationError("Tệp sao lưu bị hỏng hoặc không đúng định dạng JSON.") from exc

        return snapshot, raw_bytes

    @classmethod
    def delete_backup(cls, backup_id: str) -> None:
        file_path = cls._resolve_backup_path(backup_id)
        if not file_path.is_file():
            raise BackupNotFoundError(f"Không tìm thấy bản sao lưu '{backup_id}'.")
        file_path.unlink()

    @classmethod
    def validate_snapshot(cls, snapshot: Any) -> Dict[str, Any]:
        if not isinstance(snapshot, dict):
            raise BackupValidationError("Dữ liệu sao lưu phải là JSON object.")

        version = snapshot.get("format_version")
        if version != BACKUP_FORMAT_VERSION:
            raise BackupValidationError(
                f"Phiên bản sao lưu '{version}' không được hỗ trợ (yêu cầu '{BACKUP_FORMAT_VERSION}')."
            )

        tables = snapshot.get("tables")
        if not isinstance(tables, dict) or not tables:
            raise BackupValidationError("Bản sao lưu thiếu trường 'tables' hoặc dữ liệu rỗng.")

        unknown_tables = set(tables.keys()) - set(BACKUP_TABLE_MAP.keys())
        if unknown_tables:
            raise BackupValidationError(
                "Bản sao lưu chứa bảng không hợp lệ: " + ", ".join(sorted(unknown_tables))
            )

        revision = snapshot.get("schema_revision", 1)
        if revision not in (1, SCHEMA_REVISION):
            raise BackupValidationError("Phiên bản cấu trúc sao lưu chưa được hỗ trợ.")
        required = LEGACY_TABLES if revision == 1 else set(BACKUP_TABLE_MAP)
        if set(tables) != required:
            raise BackupValidationError("Bản sao lưu thiếu bảng hoặc không khớp phiên bản cấu trúc.")

        for table_name, rows in tables.items():
            if not isinstance(rows, list):
                raise BackupValidationError(f"Dữ liệu bảng '{table_name}' phải là danh sách.")
            keys = set()
            columns = BACKUP_TABLE_MAP[table_name].__table__.primary_key.columns
            for row in rows:
                if not isinstance(row, dict):
                    raise BackupValidationError(f"Bản ghi trong bảng '{table_name}' phải là object.")

                key = tuple(row.get(c.name) for c in columns)
                if not all(isinstance(k, (int, str)) for k in key) or key in keys:
                    raise BackupValidationError(f"Khóa bị thiếu hoặc trùng trong {table_name}.")
                keys.add(key)

        expected_checksum = snapshot.get("checksum_sha256")
        if not isinstance(expected_checksum, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_checksum):
            raise BackupValidationError("Trường 'checksum_sha256' không hợp lệ.")
        if not hmac.compare_digest(expected_checksum.lower(), _compute_tables_checksum(tables)):
            raise BackupValidationError(
                "Mã kiểm tra toàn vẹn (checksum_sha256) không khớp. Tệp sao lưu có thể đã bị chỉnh sửa hoặc hỏng."
            )

        return snapshot

    @staticmethod
    def _sync_postgres_sequences() -> None:
        if db.engine.dialect.name != "postgresql":
            return

        db.session.execute(
            sa.text(
                "SELECT setval(pg_get_serial_sequence('checkin_history', 'checkin_id'), "
                "COALESCE((SELECT MAX(checkin_id) FROM checkin_history), 1), true)"
            )
        )
        db.session.execute(
            sa.text(
                "SELECT setval(pg_get_serial_sequence('email_recipients', 'email_id'), "
                "COALESCE((SELECT MAX(email_id) FROM email_recipients), 1), true)"
            )
        )
        db.session.execute(
            sa.text(
                "SELECT setval('global_sync_seq', GREATEST("
                "(SELECT last_value FROM global_sync_seq), "
                "COALESCE((SELECT MAX(seq) FROM admin), 1), "
                "COALESCE((SELECT MAX(seq) FROM subjects), 1), "
                "COALESCE((SELECT MAX(seq) FROM students), 1), "
                "COALESCE((SELECT MAX(seq) FROM enrollments), 1), "
                "COALESCE((SELECT MAX(seq) FROM checkin_history), 1), "
                "COALESCE((SELECT MAX(seq) FROM email_recipients), 1)"
                "), true)"
            )
        )

    @classmethod
    def restore_snapshot(cls, snapshot: Any, *, mode="strict") -> Dict[str, Any]:
        validated = cls.validate_snapshot(snapshot)
        tables = validated["tables"]
        restored_counts: Dict[str, int] = {}

        if mode not in ("strict", "merge"):
            raise BackupValidationError("Chế độ khôi phục phải là strict hoặc merge.")
        try:
            _lock_snapshot_tables(BACKUP_TABLE_MAP, writing=True)
            # Never silently discard newer rows or combine an old backup with newer history.
            # Collaboration receipts and decisions are immutable on PostgreSQL.
            retained = {}
            for table_name, model_cls in BACKUP_TABLES:
                columns = list(model_cls.__table__.primary_key.columns)
                keys = {tuple(row[c.name] for c in columns) for row in tables.get(table_name, [])}
                extra = sum(tuple(key) not in keys for key in db.session.query(*columns))
                if extra:
                    retained[table_name] = extra
            if retained and mode == "strict":
                raise BackupValidationError(
                    "Có dữ liệu ngoài bản sao lưu. Hãy dùng database trống hoặc chọn mode=merge "
                    "để giữ các bản ghi phát sinh: " + ", ".join(retained)
                )
            for table_name, model_cls in BACKUP_TABLES:
                rows = tables.get(table_name)
                if not rows:
                    restored_counts[table_name] = 0
                    continue

                valid_columns = {c.name for c in model_cls.__table__.columns}
                count = 0

                for row_data in rows:
                    # A matching email or reused numeric ID must not silently reassign a record.
                    key = tuple(row_data[c.name] for c in model_cls.__table__.primary_key.columns)
                    obj = db.session.get(model_cls, key)
                    if obj is not None and "uuid" in valid_columns and "uuid" in row_data and obj.uuid != row_data["uuid"]:
                        raise BackupValidationError(f"Định danh không khớp trong bảng {table_name}.")
                    is_new = obj is None
                    if is_new:
                        obj = model_cls()

                    for col_name, raw_val in row_data.items():
                        if col_name not in valid_columns:
                            continue
                        # Không ghi đè seq khi bản ghi đã tồn tại để tránh xung đột unique seq với bản ghi mới hơn
                        if col_name == "seq":
                            continue
                        kind = model_cls.__table__.c[col_name].type
                        if isinstance(kind, sa.DateTime):
                            raw_val = _parse_datetime(raw_val)
                        elif isinstance(kind, sa.Date) and raw_val is not None:
                            raw_val = date.fromisoformat(raw_val)
                        elif isinstance(kind, sa.LargeBinary) and raw_val is not None:
                            raw_val = base64.b64decode(raw_val, validate=True)
                        setattr(obj, col_name, raw_val)

                    if is_new:
                        db.session.add(obj)
                    count += 1

                db.session.flush()
                restored_counts[table_name] = count

            cls._sync_postgres_sequences()
            db.session.commit()
        except BackupValidationError:
            db.session.rollback()
            raise
        except Exception as exc:
            db.session.rollback()
            raise BackupError(f"Khôi phục dữ liệu thất bại và đã hoàn tác an toàn: {exc}") from exc

        return {
            "backup_id": validated.get("backup_id"),
            "format_version": validated.get("format_version"),
            "mode": mode,
            "retained_counts": retained,
            "restored_counts": restored_counts,
            "total_restored": sum(restored_counts.values()),
        }
