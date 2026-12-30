"""
Các hàm kiểm tra tính hợp lệ (validation) cho dữ liệu sinh viên.
Khắc phục các lỗi:
- BUG-SRV-002: Chặn số điện thoại chứa chữ hoặc sai định dạng.
- BUG-SRV-003: Chặn họ tên sinh viên chứa chữ số hoặc ký tự đặc biệt.
- BUG-SRV-005: Chặn email sai định dạng.
"""
import re
from typing import Optional, Tuple

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_PHONE_ALLOWED_RE = re.compile(r"^[+\d][\d\s\-().]{6,19}$")


def validate_student_full_name(full_name: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Họ tên sinh viên chỉ cho phép chữ cái (bao gồm tiếng Việt có dấu),
    khoảng trắng, dấu gạch nối '-' và dấu nháy đơn '\''.
    Không chấp nhận chữ số hoặc ký tự đặc biệt (@#$%...).
    """
    if full_name is None or not str(full_name).strip():
        return False, "Họ tên sinh viên không được để trống."

    name = str(full_name).strip()
    has_letter = False
    for ch in name:
        if ch.isalpha():
            has_letter = True
        elif ch in (" ", "-", "'"):
            continue
        else:
            return (
                False,
                "Họ tên sinh viên không hợp lệ (chỉ được chứa chữ cái và khoảng trắng, không chứa chữ số hoặc ký tự đặc biệt).",
            )

    if not has_letter:
        return False, "Họ tên sinh viên phải chứa ít nhất một chữ cái."

    return True, None


def validate_student_phone(phone: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Số điện thoại (nếu có nhập) chỉ được chứa chữ số và các ký tự định dạng +, -, khoảng trắng, (), .
    Không được chứa chữ cái; độ dài chữ số từ 7 đến 15 số.
    """
    if phone is None:
        return True, None

    phone_str = str(phone).strip()
    if not phone_str:
        return True, None

    if any(ch.isalpha() for ch in phone_str) or not _PHONE_ALLOWED_RE.match(phone_str):
        return (
            False,
            "Số điện thoại không hợp lệ (không được chứa chữ cái hoặc ký tự đặc biệt, độ dài 7-15 chữ số).",
        )

    digit_count = sum(1 for ch in phone_str if ch.isdigit())
    if digit_count < 7 or digit_count > 15:
        return (
            False,
            "Số điện thoại phải có từ 7 đến 15 chữ số.",
        )

    return True, None


def validate_student_email(email: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Email (nếu có nhập) phải đúng định dạng chuẩn (ví dụ: ten@domain.com).
    """
    if email is None:
        return True, None

    email_str = str(email).strip()
    if not email_str:
        return True, None

    if ".." in email_str or not _EMAIL_RE.match(email_str):
        return False, "Địa chỉ email không đúng định dạng."

    return True, None


def validate_student_class_name(class_name: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Lớp sinh viên (nếu có nhập): phải là chuỗi tối đa 100 ký tự, không chứa ký tự điều khiển.
    """
    if class_name is None:
        return True, None

    if not isinstance(class_name, str):
        return False, "Trường class_name phải là chuỗi ký tự."

    text = class_name.strip()
    if not text:
        return True, None

    if len(text) > 100 or any(ord(ch) < 32 for ch in text):
        return False, "Tên lớp (class_name) không hợp lệ (tối đa 100 ký tự, không chứa ký tự điều khiển)."

    return True, None


def validate_subject_credits(credits) -> Tuple[bool, Optional[int], Optional[str]]:
    """
    Số tín chỉ môn học (nếu có nhập): số nguyên từ 1 đến 30 (hoặc None).
    """
    if credits is None:
        return True, None, None

    if isinstance(credits, bool):
        return False, None, "Số tín chỉ (credits) phải là số nguyên dương từ 1 đến 30."

    if isinstance(credits, str):
        stripped = credits.strip()
        if not stripped:
            return True, None, None
        if not stripped.lstrip("-").isdigit():
            return False, None, "Số tín chỉ (credits) phải là số nguyên dương từ 1 đến 30."
        value = int(stripped)
    elif isinstance(credits, int):
        value = credits
    else:
        return False, None, "Số tín chỉ (credits) phải là số nguyên dương từ 1 đến 30."

    if value < 1 or value > 30:
        return False, None, "Số tín chỉ (credits) phải nằm trong khoảng từ 1 đến 30."

    return True, value, None


def validate_subject_description(description) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Mô tả môn học (nếu có nhập): chuỗi tối đa 2000 ký tự (hoặc None).
    """
    if description is None:
        return True, None, None

    if not isinstance(description, str):
        return False, None, "Mô tả môn học (description) phải là chuỗi ký tự."

    text = description.strip()
    if not text:
        return True, None, None

    if len(text) > 2000:
        return False, None, "Mô tả môn học (description) không được vượt quá 2000 ký tự."

    return True, text, None


_TIME_RANGE_RE = re.compile(
    r"(\d{1,2}:\d{2})\s*(?:đến|-|–)\s*(\d{1,2}:\d{2})",
    re.IGNORECASE,
)


def validate_subject_time_slot(time_slot) -> Tuple[bool, Optional[str]]:
    """
    Kiểm tra tính hợp lệ của lịch học (time_slot) khi tạo/cập nhật môn học (BUG-API-01).
    Nếu có cặp giờ bắt đầu - kết thúc:
    - Giờ bắt đầu và kết thúc phải hợp lệ (HH:MM) và khác nhau.
    - Ca học qua đêm (giờ kết thúc < giờ bắt đầu) chỉ cho phép bắt đầu từ 18:00
      và kết thúc không quá 06:00 (khớp với schedule() trong group2_attendance_service).
    """
    if time_slot is None:
        return True, None

    if not isinstance(time_slot, str):
        return False, "Lịch học (time_slot) phải là chuỗi ký tự."

    text = time_slot.strip()
    if not text:
        return True, None

    from datetime import datetime

    match = _TIME_RANGE_RE.search(text)
    if not match:
        return True, None

    try:
        start_time = datetime.strptime(match.group(1), "%H:%M").time()
        end_time = datetime.strptime(match.group(2), "%H:%M").time()
    except ValueError:
        return False, "Giờ học trong lịch (time_slot) không đúng định dạng HH:MM."

    if end_time == start_time:
        return False, "Giờ kết thúc phải khác giờ bắt đầu."

    if end_time < start_time and (start_time.hour < 18 or end_time.strftime("%H:%M") > "06:00"):
        return (
            False,
            "Khung giờ học qua đêm không hợp lệ. Ca qua đêm chỉ được bắt đầu từ 18:00 và kết thúc không quá 06:00.",
        )

    return True, None


def validate_student_fields(
    full_name: Optional[str] = None,
    phone: Optional[str] = None,
    email: Optional[str] = None,
    class_name: Optional[str] = None,
    require_full_name: bool = True,
) -> Optional[str]:
    """
    Kiểm tra tổng hợp các trường thông tin sinh viên.
    Trả về chuỗi thông báo lỗi đầu tiên nếu có, hoặc None nếu tất cả hợp lệ.
    """
    if require_full_name or full_name is not None:
        ok, err = validate_student_full_name(full_name)
        if not ok:
            return err

    if phone is not None:
        ok, err = validate_student_phone(phone)
        if not ok:
            return err

    if email is not None:
        ok, err = validate_student_email(email)
        if not ok:
            return err

    if class_name is not None:
        ok, err = validate_student_class_name(class_name)
        if not ok:
            return err

    return None
