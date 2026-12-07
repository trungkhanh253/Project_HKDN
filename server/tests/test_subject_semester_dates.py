"""
Unit & API tests xác minh sửa lỗi BUG-SRV-001 và SRV-VAL-020:
- BUG-SRV-001: Kiểm tra định dạng, tính hợp lệ (ngày tồn tại) và thứ tự ngày học kỳ khi thêm/sửa môn học.
- SRV-VAL-020: Chặn năm quá khứ xa (ví dụ 1999-2002) hoặc ngoài phạm vi năm học hợp lệ.
"""
from datetime import date
import uuid
import pytest

from app.repositories.subject_repository import (
    MAX_SEMESTER_FUTURE_YEARS,
    parse_semester_date,
    validate_semester_dates,
)


# ============================================================================
# PHẦN 1: UNIT TESTS (Chạy độc lập không cần Server / Docker)
# ============================================================================

def test_valid_iso_and_dmy_semester_dates():
    y = date.today().year
    start_iso, end_iso = validate_semester_dates(f"{y}-09-01", f"{y}-12-31")
    assert start_iso == f"{y}-09-01"
    assert end_iso == f"{y}-12-31"

    start_dmy, end_dmy = validate_semester_dates(f"1/9/{y}", f"30/11/{y}")
    assert start_dmy == f"01/09/{y}"
    assert end_dmy == f"30/11/{y}"

    # Học kỳ vắt qua năm mới
    start_cross, end_cross = validate_semester_dates(f"{y}-09-01", f"{y + 1}-01-15")
    assert start_cross == f"{y}-09-01"
    assert end_cross == f"{y + 1}-01-15"

    # Cho phép để trống (optional)
    assert validate_semester_dates(None, None) == (None, None)
    assert validate_semester_dates("", "   ") == (None, None)


@pytest.mark.parametrize(
    "bad_value",
    [
        "abc",
        "123456",
        "@#$%",
        "2026.09.01",
        "2026-02-30",
        "30/02/2026",
        "2026-13-01",
        "32/01/2026",
        20260901,
    ],
)
def test_invalid_format_or_nonexistent_date_rejected(bad_value):
    """BUG-SRV-001: Chặn chữ, số ngẫu nhiên, ký tự đặc biệt và ngày không tồn tại."""
    with pytest.raises(ValueError):
        parse_semester_date(bad_value, "Ngày bắt đầu học kỳ")


def test_end_date_before_start_date_rejected():
    """BUG-SRV-001: Chặn ngày kết thúc trước ngày bắt đầu."""
    y = date.today().year
    with pytest.raises(ValueError, match="không được trước"):
        validate_semester_dates(f"{y}-09-15", f"{y}-09-14")

    with pytest.raises(ValueError, match="không được trước"):
        validate_semester_dates(f"15/09/{y}", f"01/08/{y}")


def test_partial_update_checks_order_against_existing():
    """BUG-SRV-001: Khi PUT chỉ gửi 1 trường ngày, vẫn kiểm tra thứ tự với trường còn lại trong DB."""
    y = date.today().year
    with pytest.raises(ValueError, match="không được trước"):
        validate_semester_dates(
            None,
            f"{y}-08-01",
            existing_start=f"{y}-09-01",
            existing_end=f"{y}-12-31",
            start_provided=False,
            end_provided=True,
        )

    with pytest.raises(ValueError, match="không được trước"):
        validate_semester_dates(
            f"{y + 1}-02-01",
            None,
            existing_start=f"{y}-09-01",
            existing_end=f"{y}-12-31",
            start_provided=True,
            end_provided=False,
        )


def test_far_past_and_far_future_years_rejected():
    """SRV-VAL-020: Chặn năm quá khứ xa (1999-2002), năm quá khứ trước năm hiện tại và tương lai quá xa."""
    y = date.today().year
    with pytest.raises(ValueError, match="phạm vi hợp lệ|không hợp lệ"):
        validate_semester_dates("1/1/1999", "1/1/2002")

    with pytest.raises(ValueError, match="phạm vi hợp lệ|không hợp lệ"):
        validate_semester_dates("1999-01-01", "2002-01-01")

    with pytest.raises(ValueError, match="phạm vi hợp lệ|không hợp lệ"):
        validate_semester_dates(f"{y - 1}-09-01", f"{y}-01-15")

    with pytest.raises(ValueError, match="phạm vi hợp lệ|không hợp lệ"):
        validate_semester_dates(
            f"{y + MAX_SEMESTER_FUTURE_YEARS + 2}-01-01",
            f"{y + MAX_SEMESTER_FUTURE_YEARS + 2}-06-01",
        )


# ============================================================================
# PHẦN 2: API INTEGRATION TESTS (Chạy trên Server Docker thực tế)
# ============================================================================

@pytest.mark.api
def test_api_create_and_update_subject_semester_dates(api, auth, v1):
    y = date.today().year
    subject_id = f"SUBJ_DATE_{uuid.uuid4().hex[:8].upper()}"

    # 1. POST với dữ liệu ngày rác / không tồn tại / ngược thứ tự / quá khứ xa -> 422
    invalid_cases = [
        ("abc", f"{y}-12-01"),
        ("@#$%", f"{y}-12-01"),
        ("999999", f"{y}-12-01"),
        (f"{y}-02-30", f"{y}-12-01"),
        (f"{y}-10-01", f"{y}-09-01"),
        ("1/1/1999", "1/1/2002"),
        ("1999-01-01", "2002-01-01"),
    ]
    for start_val, end_val in invalid_cases:
        res = api.post(
            f"{v1}/subjects",
            headers=auth,
            json={
                "subject_id": subject_id,
                "subject_name": "Mon Test Validate Ngay",
                "semester_start_date": start_val,
                "semester_end_date": end_val,
            },
            timeout=10,
        )
        assert res.status_code == 422, f"Expected 422 for ({start_val}, {end_val}), got {res.status_code}: {res.text}"
        assert res.json().get("error", {}).get("code") == "VALIDATION_ERROR"

    # 2. POST với ngày hợp lệ -> 201
    r_create = api.post(
        f"{v1}/subjects",
        headers=auth,
        json={
            "subject_id": subject_id,
            "subject_name": "Mon Test Hop Le",
            "semester_start_date": f"{y}-09-01",
            "semester_end_date": f"{y}-12-31",
        },
        timeout=10,
    )
    assert r_create.status_code == 201, r_create.text
    created = r_create.json()
    assert created["semester_start_date"] == f"{y}-09-01"
    assert created["semester_end_date"] == f"{y}-12-31"

    try:
        # 3. PUT với năm quá khứ xa 1/1/1999 - 1/1/2002 (SRV-VAL-020) -> 422 và KHÔNG ghi đè DB
        r_past = api.put(
            f"{v1}/subjects/{subject_id}",
            headers=auth,
            json={
                "semester_start_date": "1/1/1999",
                "semester_end_date": "1/1/2002",
            },
            timeout=10,
        )
        assert r_past.status_code == 422, r_past.text

        # 4. PUT với ngày kết thúc trước ngày bắt đầu hiện có trong DB (BUG-SRV-001) -> 422
        r_order = api.put(
            f"{v1}/subjects/{subject_id}",
            headers=auth,
            json={"semester_end_date": f"{y}-08-15"},
            timeout=10,
        )
        assert r_order.status_code == 422, r_order.text

        # 5. PUT với định dạng rác -> 422
        r_bad = api.put(
            f"{v1}/subjects/{subject_id}",
            headers=auth,
            json={"semester_start_date": "@#$%"},
            timeout=10,
        )
        assert r_bad.status_code == 422, r_bad.text

        # Xác nhận DB vẫn giữ nguyên ngày hợp lệ ban đầu
        r_get = api.get(f"{v1}/subjects/{subject_id}", headers=auth, timeout=10)
        assert r_get.status_code == 200
        subj_after_invalid = r_get.json()["subject"]
        assert subj_after_invalid["semester_start_date"] == f"{y}-09-01"
        assert subj_after_invalid["semester_end_date"] == f"{y}-12-31"

        # 6. PUT cập nhật ngày hợp lệ dạng DD/MM/YYYY -> 200
        r_ok = api.put(
            f"{v1}/subjects/{subject_id}",
            headers=auth,
            json={
                "semester_start_date": f"15/09/{y}",
                "semester_end_date": f"20/12/{y}",
            },
            timeout=10,
        )
        assert r_ok.status_code == 200, r_ok.text
        updated = r_ok.json()
        assert updated["semester_start_date"] == f"15/09/{y}"
        assert updated["semester_end_date"] == f"20/12/{y}"
    finally:
        api.delete(f"{v1}/subjects/{subject_id}", headers=auth, timeout=10)
