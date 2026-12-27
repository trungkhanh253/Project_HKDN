"""Schedule and attendance helpers for the Group 2 Android endpoints.

The existing Web attendance-summary implementation is intentionally untouched.
QR retains its own window rules; student summary uses the original Web calendar.
"""
import re
from datetime import datetime


def parse_time_slot(value):
    slot = (value or "").strip()

    # Chuẩn hóa các định dạng lịch học
    patterns = (
        # Thứ 3 - 09:30 đến 11:30
        # Thứ 3 - 09:30 - 11:30
        r"(Thứ\s*[2-7]|Chủ\s*nhật|CN)"
        r"\s*[-–]\s*"
        r"(\d{1,2}:\d{2})"
        r"\s*(?:đến|-|–)\s*"
        r"(\d{1,2}:\d{2})",

        # Thứ 3 (09:30 - 11:30)
        # Thứ 3 (09:30 đến 11:30)
        r"(Thứ\s*[2-7]|Chủ\s*nhật|CN)"
        r"\s*\(\s*"
        r"(\d{1,2}:\d{2})"
        r"\s*(?:đến|-|–)\s*"
        r"(\d{1,2}:\d{2})"
        r"\s*\)",
    )

    match = None

    for pattern in patterns:
        match = re.fullmatch(
            pattern,
            slot,
            re.IGNORECASE,
        )

        if match:
            break

    if not match:
        raise ValueError(
            f"Lịch học không hợp lệ: {slot}"
        )

    weekday_text = match.group(1).lower()
    weekday_text = re.sub(r"\s+", "", weekday_text)

    weekday_map = {
        "thứ2": 0,
        "thứ3": 1,
        "thứ4": 2,
        "thứ5": 3,
        "thứ6": 4,
        "thứ7": 5,
        "chủnhật": 6,
        "cn": 6,
    }

    weekday = weekday_map[weekday_text]

    start_time = datetime.strptime(
        match.group(2), "%H:%M"
    ).time()

    end_time = datetime.strptime(
        match.group(3), "%H:%M"
    ).time()

    return weekday, start_time, end_time



def _attendance_counts(present_dates, valid_dates, finished_dates):
    """Count present immediately on a valid date; only completed dates can be absent."""
    present_dates = present_dates & valid_dates
    present_count = len(present_dates)
    absent_count = len(finished_dates - present_dates)
    return present_count, absent_count, present_count + absent_count
