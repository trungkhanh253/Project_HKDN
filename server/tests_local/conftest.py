"""In-process integration tests backed exclusively by a fresh local cluster."""
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory

import fakeredis
import pgserver
import pytest
from flask_migrate import upgrade
from sqlalchemy import text
from sqlalchemy.engine import make_url


SERVER = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def app():
    with pytest.MonkeyPatch.context() as patch, TemporaryDirectory(prefix="hkdn-tests-") as tmp:
        patch.syspath_prepend(str(SERVER))
        patch.delenv("DATABASE_URL", raising=False)
        for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"):
            patch.delenv(key, raising=False)
        cluster = pgserver.get_server(Path(tmp))
        try:
            uri = cluster.get_uri()
            url = make_url(uri)
            loopback = url.host == "127.0.0.1" and url.port and not url.query
            # pgserver on Unix disables TCP and binds inside the temporary cluster.
            unix = (not url.host and set(url.query) == {"host"}
                    and Path(url.query["host"]).resolve() == Path(tmp).resolve())
            if not (loopback or unix):
                raise RuntimeError("Expected a private pgserver test cluster")
            patch.setenv("DATABASE_URL", uri)
            patch.setenv("SECRET_KEY", secrets.token_hex(32))
            patch.setenv("REQUIRE_ADMIN_FACE_ENROLLED", "false")

            from app import create_app, db, routes
            from app.services import token_revocation_service

            cache = fakeredis.FakeStrictRedis(decode_responses=True)
            patch.setattr(token_revocation_service, "_get_redis_client", lambda: cache)
            patch.setattr(routes, "_get_redis_conn", lambda: cache)
            application = create_app()
            application.testing = True
            with application.app_context():
                engine = db.engine
                if os.environ["DATABASE_URL"] != uri or engine.url != url.set(
                    drivername="postgresql+psycopg2"
                ):
                    raise RuntimeError("Refusing to use a different database URL")
                with engine.connect() as conn:
                    directory = conn.scalar(text("SHOW data_directory"))
                    if not Path(directory).samefile(tmp):
                        raise RuntimeError("Refusing to migrate a non-test cluster")
                upgrade(directory=str(SERVER / "migrations"))
            try:
                yield application
            finally:
                engine.dispose()
                cache.close()
        finally:
            cluster.cleanup()


@pytest.fixture
def client(app):
    from app import db
    from app.auth import hash_password
    from app.models import Admin, CheckinHistory, Enrollment, Student, Subject

    with app.app_context():
        # Requests commit independently. Reset only the disposable cluster.
        db.session.execute(text("TRUNCATE audit_events, admin, students, subjects CASCADE"))
        for uid, role in (("root", "SUPER_ADMIN"), ("lecturer", "ADMIN")):
            db.session.add(Admin(
                admin_id=uid, email=f"{uid}@example.test", role=role,
                full_name=f"Test {uid}", password=hash_password("staff-pass"),
                is_first_login=0,
            ))
        for sid in ("A", "B"):
            db.session.add(Student(
                student_id=sid, full_name=f"Student {sid}", email=f"{sid}@contact.test",
            ))
        db.session.flush()

        for code in ("shared", "unscheduled", "private"):
            db.session.add(Subject(
                subject_id=code, subject_name=f"Course {code}", instructor_id="lecturer",
                created_by="root", semester_start_date="2024-01-01",
                semester_end_date="2024-01-14",
                time_slot="TBD" if code == "unscheduled" else "Thứ 2 - 09:00 - 10:00",
            ))
        db.session.flush()
        for sid, code in (("A", "shared"), ("A", "unscheduled"),
                          ("B", "shared"), ("B", "private")):
            db.session.add(Enrollment(
                student_id=sid, subject_id=code, enrollment_status="Enrolled",
            ))
        db.session.flush()
        # Only Jan 1 and Jan 8 are Mondays. A's Tuesday belongs in history only.
        for sid, code, day in (("A", "shared", "01"), ("A", "shared", "02"),
                               ("B", "shared", "08"), ("B", "private", "01")):
            db.session.add(CheckinHistory(
                student_id=sid, subject_id=code, checkin_date=f"2024-01-{day}",
                checkin_time="09:05",
            ))
        db.session.commit()
    return app.test_client()


@pytest.fixture(autouse=True)
def fake_face_service(monkeypatch):
    """Mock only the boundary to external Face-service (not the verification)."""
    from io import BytesIO
    from PIL import Image
    from app.services import student_face_verification, student_registration_service

    class Service:
        mock = False

        def get_threshold(self, _model):
            return 0.4

        def extract_embeddings(self, image_bytes, *, model, include_192, **kwargs):
            with Image.open(BytesIO(image_bytes)) as image:
                r, g, b = image.convert("RGB").getpixel((0, 0))
            vector = [0.0] * 512
            vector[1 if g > r and g > b else 0] = 0.8732165
            return dict(model=model, embedding=vector, dim=512,
                        embedding_192=[1.0] * 192 if include_192 else None)

    service = Service()
    monkeypatch.setattr(student_face_verification, "get_face_service_client", lambda: service)
    monkeypatch.setattr(student_registration_service, "get_face_service_client", lambda: service)
    return service
