"""Fixtures shared by tests and tests_local for pre-existing attendance data."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest


@pytest.fixture
def legacy_session():
    """Seed a historical session without exposing a session creation endpoint."""
    from app import db
    from app.models import AttendanceSession, SessionRoster, Subject

    def seed(app, subject_id, start, students=None):
        sid = str(uuid4())
        opened = students is not None
        with app.app_context():
            db.session.add(AttendanceSession(
                session_id=sid, subject_id=subject_id, title="Legacy attendance",
                starts_at=start, ends_at=start + timedelta(hours=1),
                state="OPEN" if opened else "DRAFT", version=int(opened),
                opened_at=start if opened else None,
                created_by=db.session.get(Subject, subject_id).instructor_id,
            ))
            db.session.flush()
            for student_id in students or ():
                db.session.add(SessionRoster(session_id=sid, student_id=student_id))
            db.session.commit()
        return sid

    return seed


@pytest.fixture
def legacy_state():
    """Prepare an existing record in the state needed by the next assertion."""
    from app import db
    from app.models import AttendanceSession

    def update(app, sid, state):
        with app.app_context():
            row = db.session.get(AttendanceSession, sid)
            row.state = state
            row.version += 1
            row.closed_at = datetime.utcnow() if state == "CLOSED" else None
            db.session.commit()

    return update
