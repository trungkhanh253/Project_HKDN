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


def validate_student_fields(
    full_name: Optional[str] = None,
    phone: Optional[str] = None,
    email: Optional[str] = None,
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

    return None
