from datetime import date, datetime
from uuid import uuid4

import pytest


def test_overnight_clock_and_retry_use_same_slot(client, app):
    from app import db
    from app.class_slots import ClassSlots, slot
    from app.models import Subject
    from app.qr_routes import _window, VN
    from app.repositories.checkin_repository import CheckinRepository, CancelledCheckin

    with app.app_context():
        course = db.session.get(Subject, "shared")
        course.time_slot = "Thứ 2 - 22:00 đến 01:00"
        day = date(2024, 1, 8)
        data = dict(sessions=["20240108", "20240108 23:30", "20240108 00:20"],
                    ignored=[], excused={}, joined={})
        db.session.add(ClassSlots(course=course.uuid, data=data, version=1))
        db.session.commit()
        assert slot(data, day, "22:01", course) == "20240108"
        assert slot(data, day, "00:05:00", course) == "20240108 23:30"
        assert slot(data, day, "00:20", course) == "20240108 00:20"
        start, _ = _window(course, datetime(2024, 1, 9, 0, 22, tzinfo=VN))
        assert start == datetime(2024, 1, 9, 0, 20, tzinfo=VN)
        record = CheckinRepository.record_checkin
        uid = str(uuid4())
        assert record("A", "shared", "23:40", day.isoformat(), uid)[1]
        assert not record("A", "shared", "00:05", day.isoformat())[1]
        with pytest.raises(CancelledCheckin):
            record("A", "shared", "00:21", day.isoformat(), uid)
        db.session.rollback()
        assert record("A", "shared", "00:21", day.isoformat())[1]
