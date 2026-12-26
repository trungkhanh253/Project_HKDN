
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.checkins import (
    _parse_attendance_date,
    _get_scheduled_session_dates,
)


VN_TZ = timezone(timedelta(hours=7))

NOW = datetime(
    2026, 12, 12, 16, 0,
    tzinfo=VN_TZ,
)


def make_subject(
    time_slot="Thứ 3 - 18:00 đến 20:15",
    start="24/11/2026",
    end="22/02/2027",
):
    return SimpleNamespace(
        time_slot=time_slot,
        semester_start_date=start,
        semester_end_date=end,
    )


# TEST 01: Ngày định dạng DD/MM/YYYY
def test_parse_vietnamese_date():
    assert _parse_attendance_date(
        "24/11/2026"
    ) == date(2026, 11, 24)


# TEST 02: Ngày định dạng YYYY-MM-DD
def test_parse_iso_date():
    assert _parse_attendance_date(
        "2026-11-24"
    ) == date(2026, 11, 24)


# TEST 03: Ngày không hợp lệ
def test_invalid_date():
    with pytest.raises(ValueError):
        _parse_attendance_date("31/02/2026")


# TEST 04: Môn học thứ 2
def test_monday_sessions():
    subject = make_subject(
        time_slot="Thứ 2 - 7:00 đến 9:15"
    )

    result = _get_scheduled_session_dates(
        subject, now=NOW
    )

    assert result == {
        date(2026, 11, 30),
        date(2026, 12, 7),
    }


# TEST 05: Môn học thứ 3
def test_tuesday_sessions():
    subject = make_subject()

    result = _get_scheduled_session_dates(
        subject, now=NOW
    )

    assert result == {
        date(2026, 11, 24),
        date(2026, 12, 1),
        date(2026, 12, 8),
    }


# TEST 06: Lọc theo khoảng ngày
def test_filter_date_range():
    subject = make_subject()

    result = _get_scheduled_session_dates(
        subject,
        date_from="2026-12-01",
        date_to="2026-12-12",
        now=NOW,
    )

    assert result == {
        date(2026, 12, 1),
        date(2026, 12, 8),
    }


# TEST 07: Không tính buổi học tương lai
def test_exclude_future_sessions():
    subject = make_subject()

    result = _get_scheduled_session_dates(
        subject,
        date_to="2027-02-22",
        now=NOW,
    )

    assert len(result) == 3


# TEST 08: Buổi học hôm nay chưa kết thúc
def test_session_not_finished():
    subject = make_subject()

    now = datetime(
        2026, 12, 8, 19, 0,
        tzinfo=VN_TZ,
    )

    result = _get_scheduled_session_dates(
        subject, now=now
    )

    assert len(result) == 2
    assert date(2026, 12, 8) not in result


# TEST 09: Buổi học hôm nay đã kết thúc
def test_session_finished():
    subject = make_subject()

    now = datetime(
        2026, 12, 8, 20, 16,
        tzinfo=VN_TZ,
    )

    result = _get_scheduled_session_dates(
        subject, now=now
    )

    assert len(result) == 3
    assert date(2026, 12, 8) in result


# TEST 10: Học kỳ chưa bắt đầu
def test_semester_not_started():
    subject = make_subject(
        start="01/01/2027"
    )

    result = _get_scheduled_session_dates(
        subject, now=NOW
    )

    assert result == set()


# TEST 11: Lịch học không hợp lệ
def test_invalid_time_slot():
    subject = make_subject(
        time_slot="INVALID"
    )

    with pytest.raises(ValueError):
        _get_scheduled_session_dates(
            subject, now=NOW
        )


# TEST 12: Ngày học kỳ không hợp lệ
def test_invalid_semester_range():
    subject = make_subject(
        start="22/02/2027",
        end="24/11/2026",
    )

    with pytest.raises(ValueError):
        _get_scheduled_session_dates(
            subject, now=NOW
        )


# TEST 13: Không tính quá ngày kết thúc học kỳ
def test_semester_end_limit():
    subject = make_subject(
        end="01/12/2026"
    )

    result = _get_scheduled_session_dates(
        subject, now=NOW
    )

    assert result == {
        date(2026, 11, 24),
        date(2026, 12, 1),
    }


# TEST 14: Bao gồm buổi học hôm nay chưa kết thúc khi include_ongoing=True
def test_include_ongoing_session():
    subject = make_subject()

    now = datetime(
        2026, 12, 8, 19, 0,
        tzinfo=VN_TZ,
    )

    finished = _get_scheduled_session_dates(
        subject, now=now
    )
    valid = _get_scheduled_session_dates(
        subject, now=now, include_ongoing=True
    )

    assert date(2026, 12, 8) not in finished
    assert date(2026, 12, 8) in valid
    assert valid - finished == {date(2026, 12, 8)}

