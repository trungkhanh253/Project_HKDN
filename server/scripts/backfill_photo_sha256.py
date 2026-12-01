"""
Backfill photo_sha256 cho sinh viên cũ.
Không xóa sinh viên hay ảnh. Ảnh trùng chỉ được báo cáo, không ghi hash.

  docker compose exec api python -m scripts.backfill_photo_sha256 --dry-run
  docker compose exec api python -m scripts.backfill_photo_sha256
"""
import argparse
import logging
from collections import defaultdict

from app import create_app, db
from app.models import Student
from app.services.student_photo_service import (
    StudentPhotoService,
    PhotoValidationError,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
log = logging.getLogger("backfill_sha256")


def is_device_path(photo_path: str) -> bool:
    """Đường dẫn do app Android đồng bộ lên (file chỉ có trên điện thoại)."""
    return photo_path.startswith("/") or "\\" in photo_path or ":" in photo_path


def main(dry_run: bool) -> int:
    app = create_app()
    with app.app_context():
        # 1. Sinh viên chưa có SHA-256
        students = (
            Student.query.filter(
                Student.deleted_at.is_(None),
                Student.photo_sha256.is_(None),
                Student.photo_path.isnot(None),
                Student.photo_path != "",
            )
            .order_by(Student.student_id)
            .all()
        )
        log.info("Sinh viên cần backfill: %d", len(students))

        # 2. Đọc ảnh và tính hash
        by_hash = defaultdict(list)
        missing, errors, skipped_remote = [], [], []

        for s in students:
            if is_device_path(s.photo_path):
                log.info(
                    "Bỏ qua (ảnh nằm trên thiết bị Android, server không có file): %s (%s)",
                    s.student_id, s.photo_path,
                )
                skipped_remote.append(s.student_id)
                continue

            try:
                content = StudentPhotoService.read_photo(s.photo_path)
                digest = StudentPhotoService.compute_sha256(content)
            except FileNotFoundError:
                log.warning("Thiếu file ảnh, bỏ qua: %s (%s)", s.student_id, s.photo_path)
                missing.append(s.student_id)
                continue
            except PhotoValidationError as exc:
                log.error(
                    "Ảnh/đường dẫn không hợp lệ, bỏ qua: %s (%s): %s",
                    s.student_id, s.photo_path, exc,
                )
                errors.append(s.student_id)
                continue

            by_hash[digest].append(s)

        # 3. Hash đã có ở sinh viên đang hoạt động khác
        existing = {
            h for (h,) in db.session.query(Student.photo_sha256)
            .filter(Student.deleted_at.is_(None), Student.photo_sha256.isnot(None))
            .all()
        }

        # 4. Ghi hash cho ảnh không trùng, báo cáo ảnh trùng
        updated, duplicates = 0, []
        for digest, group in by_hash.items():
            if len(group) > 1 or digest in existing:
                ids = [s.student_id for s in group]
                duplicates.append((digest, ids, digest in existing))
                log.warning(
                    "TRÙNG ẢNH sha256=%s... -> %s%s",
                    digest[:12], ids,
                    " (đã có trong DB)" if digest in existing else "",
                )
                continue
            if not dry_run:
                group[0].photo_sha256 = digest
            updated += 1

        if not dry_run:
            db.session.commit()

        log.info(
            "%s: cập nhật %d | nhóm trùng %d | thiếu file %d | lỗi %d | ảnh trên thiết bị %d",
            "DRY-RUN" if dry_run else "XONG",
            updated, len(duplicates), len(missing), len(errors), len(skipped_remote),
        )
        for digest, ids, in_db in duplicates:
            log.info("  nhóm trùng: %s%s", ids, " + sinh viên đã có hash" if in_db else "")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    raise SystemExit(main(ap.parse_args().dry_run))