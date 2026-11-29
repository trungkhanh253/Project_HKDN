package com.iritech.irissample;

/** Shared contact policy for forms, CSV and persistence. */
public final class StudentValidation {
    private StudentValidation() { }
    public static String trim(String value) { return value == null ? "" : value.trim(); }
    public static boolean validEmail(String value) {
        String email = trim(value);
        return email.isEmpty() || email.matches("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$");
    }
    public static boolean validPhone(String value) {
        String phone = trim(value);
        return phone.isEmpty() || phone.matches("^0[0-9]{9}$");
    }
    public static void requireValid(String id, String name, String email, String phone) {
        if (trim(id).isEmpty() || StudentNameNormalizer.normalize(name).isEmpty()) throw new IllegalArgumentException("Thiếu mã hoặc tên sinh viên");
        if (!validEmail(email)) throw new IllegalArgumentException("Email không hợp lệ");
        if (!validPhone(phone)) throw new IllegalArgumentException("Số điện thoại phải gồm 10 chữ số, bắt đầu bằng 0");
    }
}
