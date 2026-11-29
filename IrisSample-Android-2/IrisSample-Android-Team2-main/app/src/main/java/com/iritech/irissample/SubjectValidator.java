package com.iritech.irissample;

/**
 * Utility class chứa các quy tắc kiểm thực (Validation) cho dữ liệu môn học
 */
public final class SubjectValidator {

    private static final String SUBJECT_ID_REGEX = "^(?=.{2,20}$)[a-zA-Z0-9][a-zA-Z0-9_-]*[a-zA-Z0-9]$";
    private static final String CONTAINS_ALPHANUMERIC_REGEX = ".*[\\p{L}\\p{N}].*";

    private SubjectValidator() {
        // Private constructor to prevent instantiation
    }

    /**
     * Kiểm tra tính hợp lệ của Mã môn học (subject_id)
     * - Không null/rỗng
     * - Độ dài 2-20 ký tự
     * - Bắt đầu và kết thúc bằng chữ cái không dấu (a-z, A-Z) hoặc chữ số (0-9)
     * - Ở giữa cho phép chứa chữ cái, chữ số, dấu gạch ngang (-) hoặc gạch dưới (_)
     * - Không chứa khoảng trắng hoặc ký tự đặc biệt, không bắt đầu/kết thúc bằng - hoặc _
     */
    public static boolean isValidSubjectId(String id) {
        if (id == null) return false;
        String trimmed = id.trim();
        return trimmed.matches(SUBJECT_ID_REGEX);
    }

    /**
     * Kiểm tra tính hợp lệ của Tên môn học (subject_name)
     * - Không null/rỗng
     * - Độ dài từ 2 đến 100 ký tự
     * - Phải chứa ít nhất 1 chữ cái (bao gồm chữ Tiếng Việt có dấu) hoặc chữ số
     * - Không được là chuỗi chỉ gồm toàn ký tự đặc biệt hoặc khoảng trắng
     */
    public static boolean isValidSubjectName(String name) {
        if (name == null) return false;
        String trimmed = name.trim();
        if (trimmed.length() < 2 || trimmed.length() > 100) return false;
        return trimmed.matches(CONTAINS_ALPHANUMERIC_REGEX);
    }

    /**
     * Kiểm tra tính hợp lệ của Khung giờ học (time_slot)
     * - Cho phép null hoặc rỗng (tùy chọn)
     * - Nếu nhập: tối đa 100 ký tự và bắt buộc chứa ít nhất 1 chữ cái hoặc chữ số
     * - Không cho phép chuỗi rác chỉ gồm ký tự đặc biệt
     */
    public static boolean isValidTimeSlot(String timeSlot) {
        if (timeSlot == null || timeSlot.trim().isEmpty()) return true;
        return AttendanceTimeUtils.isValidTimeSlot(timeSlot.trim());
    }
}
