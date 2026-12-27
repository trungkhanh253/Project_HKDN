"""Regenerate existing 512D face embeddings with R50, from saved photos.

Run from server/ (inside Docker: /app):
    python -m scripts.backfill_r50_embeddings
    python -m scripts.backfill_r50_embeddings --apply

Dry-run by default. A failed photo, invalid response or suspected duplicate
blocks the entire batch. No student/admin, photo or attendance row is deleted.
"""

import argparse
import hashlib
import math
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from numbers import Real
from typing import Optional, Tuple


TARGET_MODEL = "r50"
VECTOR_DIM = 512


class MigrationError(RuntimeError):
    """An actionable migration error safe to display."""


@dataclass(frozen=True)
class FaceRecord:
    kind: str
    record_id: str
    uuid: str
    seq: int
    photo_path: Optional[str]
    photo_sha256: Optional[str]
    model: Optional[str]
    vector: Optional[Tuple[float, ...]]

    @property
    def key(self):
        return self.kind, self.record_id

    @property
    def label(self):
        return f"{self.kind}:{self.record_id}"


@dataclass(frozen=True)
class Change:
    record: FaceRecord
    vector: Tuple[float, ...]
    photo_digest: str


def unit_vector(value):
    """Reject malformed vectors; return a 512D unit vector."""
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, (list, tuple)) or len(value) != VECTOR_DIM:
        raise ValueError("Vector must have exactly 512 elements.")
    if any(isinstance(x, bool) or not isinstance(x, Real) for x in value):
        raise ValueError("Vector contains non-numeric elements.")
    values = tuple(float(x) for x in value)
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Vector contains NaN or infinity.")
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("Vector has an invalid norm.")
    return tuple(x / norm for x in values)


def read_verified_photo(record, read_photo):
    """Never substitute another photo or silently accept a changed file."""
    if not record.photo_path:
        raise ValueError("Missing registered photo.")
    image = read_photo(record)
    if not isinstance(image, bytes) or not image:
        raise ValueError("Registered photo is empty.")
    digest = hashlib.sha256(image).hexdigest()
    if record.photo_sha256 and digest != record.photo_sha256.lower():
        raise ValueError("Registered photo SHA-256 does not match database.")
    return image, digest


def extract_r50(record, client, read_photo):
    image, digest = read_verified_photo(record, read_photo)
    response = client.extract_embeddings(
        image,
        filename=record.photo_path,
        model=TARGET_MODEL,
        include_192=False,
    )
    if not isinstance(response, dict):
        raise ValueError("Invalid Face Service response.")
    if response.get("model") != TARGET_MODEL or response.get("dim") != VECTOR_DIM:
        raise ValueError("Face Service did not return R50 512D.")
    return Change(record, unit_vector(response.get("embedding")), digest)


def build_plan(records, client, read_photo, threshold):
    """Generate vectors without changing DB state; check same-group duplicates."""
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("Invalid R50 duplicate threshold.")
    if getattr(client, "mock", False):
        raise MigrationError("Mock Face Service is forbidden for migration.")

    existing = {}
    changes = {}
    errors = []
    for record in records:
        if record.model == TARGET_MODEL:
            try:
                existing[record.key] = unit_vector(record.vector)
                print(f"[SKIP R50] {record.label}", flush=True)
                continue
            except ValueError:
                # Invalid R50 vector: regenerate from the registered photo.
                pass

        try:
            change = extract_r50(record, client, read_photo)
            changes[record.key] = change
            print(f"[READY] {record.label}", flush=True)
        except Exception as exc:
            reason = getattr(exc, "reason_code", None)
            errors.append(record.label)
            print(
                f"[FAILED] {record.label}: {type(exc).__name__}"
                f" ({reason or (str(exc) if isinstance(exc, (ValueError, FileNotFoundError)) else 'See error type')})",
                flush=True,
            )

    # Match existing project behavior: students against students, admins
    # against admins. Never compare old MBF vectors or compare groups.
    galleries = dict(existing)
    galleries.update({key: change.vector for key, change in changes.items()})
    duplicates = []
    for kind in ("student", "admin"):
        gallery = [(key, vec) for key, vec in galleries.items() if key[0] == kind]
        for (key_a, vec_a), (key_b, vec_b) in combinations(gallery, 2):
            if key_a not in changes and key_b not in changes:
                continue
            score = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(vec_a, vec_b))))
            if score >= threshold:
                duplicates.append((key_a, key_b, score))
                print(
                    f"[DUPLICATE] {kind}:{key_a[1]} / {kind}:{key_b[1]}"
                    f" score={score:.5f}",
                    flush=True,
                )
    return changes, errors, duplicates


def load_records(Student, Admin):
    """Snapshot only active profiles that already have 512D data or model metadata."""
    rows = {}
    records = {}
    for kind, model_cls, id_column in (
        ("student", Student, Student.student_id),
        ("admin", Admin, Admin.admin_id),
    ):
        query = model_cls.query.filter(
            model_cls.deleted_at.is_(None),
            (model_cls.face_embedding_512.isnot(None))
            | (model_cls.face_embedding_512_model.isnot(None)),
        ).order_by(id_column)
        for row in query.all():
            value = row.face_embedding_512
            if hasattr(value, "tolist"):
                value = value.tolist()
            vector = tuple(value) if value is not None else None
            record = FaceRecord(
                kind=kind,
                record_id=getattr(row, f"{kind}_id"),
                uuid=row.uuid,
                seq=row.seq,
                photo_path=row.photo_path,
                photo_sha256=row.photo_sha256,
                model=row.face_embedding_512_model,
                vector=vector,
            )
            records[record.key] = record
            rows[record.key] = row
    return records, rows


def apply_changes(db, Student, Admin, original, changes, read_photo):
    """Lock briefly, detect concurrent changes, flush and verify sync metadata."""
    from sqlalchemy import text

    try:
        # PostgreSQL holds this lock only for the final database write,
        # not for the slow Face Service requests.
        db.session.execute(text("SET LOCAL lock_timeout = '5s'"))
        db.session.execute(text("LOCK TABLE students, admin IN SHARE ROW EXCLUSIVE MODE"))
        current, rows = load_records(Student, Admin)
        # seq is the existing project's change version. Also compare metadata
        # and vector values to reject stale snapshots even if a trigger failed.
        if current != original:
            raise MigrationError("Profiles changed since dry preparation; run again.")

        for key, change in changes.items():
            _, digest = read_verified_photo(current[key], read_photo)
            if digest != change.photo_digest:
                raise MigrationError(f"Photo changed during preparation: {change.record.label}")
            row = rows[key]
            row.face_embedding_512 = list(change.vector)
            row.face_embedding_512_model = TARGET_MODEL
            row.updated_at = datetime.utcnow()
            # Do not touch photo_path, photo_sha256, 192D vector or attendance.

        db.session.flush()
        for key, change in changes.items():
            row = rows[key]
            db.session.refresh(row)
            if row.seq <= change.record.seq:
                raise MigrationError(f"Sync seq did not increase: {change.record.label}")
            if row.face_embedding_512_model != TARGET_MODEL:
                raise MigrationError(f"R50 update verification failed: {change.record.label}")

        db.session.commit()
    except BaseException:
        db.session.rollback()
        raise


def main(apply=False):
    from app import create_app, db
    from app.models import Admin, Student
    from app.services.admin_face_service import AdminPhotoService
    from app.services.face_service_client import get_face_service_client
    from app.services.student_photo_service import StudentPhotoService

    app = create_app()
    with app.app_context():
        if db.engine.dialect.name != "postgresql":
            raise MigrationError("This script requires the project's PostgreSQL database.")
        print(f"Database: {db.engine.url.database}")
        print(f"Mode: {'APPLY' if apply else 'DRY-RUN'}")

        def read_photo(record):
            reader = StudentPhotoService if record.kind == "student" else AdminPhotoService
            return reader.read_photo(record.photo_path)

        original, _ = load_records(Student, Admin)
        # Release the read transaction before calling the external service.
        db.session.rollback()
        if not original:
            print("No active profiles with 512D data; nothing to migrate.")
            return 0

        client = get_face_service_client()
        threshold = float(client.get_threshold(TARGET_MODEL))
        print(f"Profiles: {len(original)} | Duplicate threshold: {threshold}")
        changes, errors, duplicates = build_plan(
            list(original.values()), client, read_photo, threshold
        )
        print(
            f"SUMMARY: ready={len(changes)} "
            f"already_r50={len(original) - len(changes) - len(errors)} "
            f"failed={len(errors)} suspected_duplicate_pairs={len(duplicates)}"
        )
        if errors or duplicates:
            print("STOP: No database writes. Fix failed photos or review duplicates.")
            return 1
        if not apply:
            print("DRY-RUN OK: No database writes. Re-run with --apply after backup.")
            return 0
        if not changes:
            print("All eligible profiles already have valid R50 vectors.")
            return 0

        apply_changes(db, Student, Admin, original, changes, read_photo)
        print(f"SUCCESS: {len(changes)} profile(s) converted to R50.")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the verified batch.")
    args = parser.parse_args()
    try:
        raise SystemExit(main(apply=args.apply))
    except KeyboardInterrupt:
        print("Cancelled.")
        raise SystemExit(130)
    except Exception as exc:
        # Never print vector contents or database credentials.
        detail = f": {exc}" if isinstance(exc, MigrationError) else ""
        print(f"STOP: {type(exc).__name__}{detail}")
        raise SystemExit(1)
