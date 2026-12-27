from app import db
from app.models import Admin
from app.repositories.base_repository import BaseRepository
import sqlalchemy as sa

class AdminRepository(BaseRepository):
    @staticmethod
    def get_by_id(admin_id: str, include_deleted: bool = False):
        query = Admin.query.filter_by(admin_id=admin_id)
        if not include_deleted:
            query = query.filter(Admin.deleted_at.is_(None))
        return query.first()

    @staticmethod
    def get_by_email(email: str, include_deleted: bool = False):
        if not email:
            return None
        query = Admin.query.filter(sa.func.lower(Admin.email) == email.strip().lower())
        if not include_deleted:
            query = query.filter(Admin.deleted_at.is_(None))
        return query.first()

    @staticmethod
    def count_active_super_admins(exclude_admin_id: str = None) -> int:
        query = Admin.query.filter(
            Admin.deleted_at.is_(None),
            Admin.is_active.is_(True),
            Admin.role == "SUPER_ADMIN",
        )
        if exclude_admin_id:
            query = query.filter(Admin.admin_id != exclude_admin_id)
        return query.count()

    @staticmethod
    def update_admin(admin_id: str, data: dict):
        admin = Admin.query.filter_by(admin_id=admin_id, deleted_at=None).first()
        if not admin:
            return None

        allowed_fields = (
            "full_name",
            "email",
            "phone",
            "date_of_birth",
            "gender",
            "description",
            "admin_code",
            "role",
            "is_active",
            "is_first_login",
            "password",
        )
        bump_auth = False
        for field in allowed_fields:
            if field in data:
                new_val = data[field]
                if field in ("role", "is_active", "password") and getattr(admin, field) != new_val:
                    bump_auth = True
                setattr(admin, field, new_val)

        if bump_auth:
            admin.auth_version = int(admin.auth_version or 0) + 1

        admin.updated_at = BaseRepository.get_current_time()
        db.session.commit()
        return admin

    @staticmethod
    def soft_delete_admin(admin_id: str):
        admin = Admin.query.filter_by(admin_id=admin_id, deleted_at=None).first()
        if not admin:
            return None

        now = BaseRepository.get_current_time()
        admin.deleted_at = now
        admin.is_active = False
        admin.auth_version = int(admin.auth_version or 0) + 1
        admin.updated_at = now
        db.session.commit()
        return admin

    @staticmethod
    def list_paginated(q: str = None, sort: str = None, limit: int = 10, offset: int = 0):
        query = Admin.query.filter(Admin.deleted_at.is_(None))

        if q and q.strip():
            kw = f"%{q.strip()}%"
            query = query.filter(
                sa.or_(
                    Admin.admin_id.ilike(kw),
                    Admin.email.ilike(kw),
                    Admin.full_name.ilike(kw),
                    Admin.phone.ilike(kw),
                    Admin.admin_code.ilike(kw),
                )
            )

        total = query.count()

        if sort:
            parts = sort.split(":")
            field_name = parts[0].strip().lower()
            order_dir = parts[1].strip().lower() if len(parts) > 1 else "asc"
            col = getattr(Admin, field_name, None)
            if col is not None:
                query = query.order_by(col.desc() if order_dir == "desc" else col.asc())
            else:
                query = query.order_by(Admin.admin_id.asc())
        else:
            query = query.order_by(Admin.admin_id.asc())

        items = query.offset(offset).limit(limit).all()
        return items, total
