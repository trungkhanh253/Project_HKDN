package com.iritech.irissample;

import java.text.Normalizer;
import java.util.regex.Pattern;

/**
 * Tiện ích hỗ trợ tìm kiếm và so khớp chuỗi tiếng Việt không phân biệt hoa thường và dấu.
 */
public final class VietnameseStringUtils {

    private static final Pattern DIACRITICS_AND_COMBINING =
            Pattern.compile("\\p{InCombiningDiacriticalMarks}+");

    private VietnameseStringUtils() {}

    /**
     * Chuyển chuỗi tiếng Việt có dấu thành không dấu (lower-case).
     * Ví dụ: "Nguyễn Văn Đạt" -> "nguyen van dat"
     */
    public static String stripAccents(String s) {
        if (s == null) return "";
        String normalized = Normalizer.normalize(s.toLowerCase(), Normalizer.Form.NFD);
        String withoutAccents = DIACRITICS_AND_COMBINING.matcher(normalized).replaceAll("");
        return withoutAccents.replace('đ', 'd').replace('Đ', 'd');
    }

    /**
     * So khớp tìm kiếm xem chuỗi nguồn (source) có chứa từ khóa (query) hay không,
     * tự động hỗ trợ cả có dấu lẫn gõ không dấu không phân biệt chữ hoa/chữ thường.
     *
     * @param source Chuỗi văn bản nguồn (tên môn học, mã sinh viên, họ tên, email...)
     * @param query Từ khóa do người dùng nhập vào thanh tìm kiếm
     * @return true nếu từ khóa rỗng hoặc khớp
     */
    public static boolean containsIgnoreCaseAndAccents(String source, String query) {
        if (query == null || query.trim().isEmpty()) return true;
        if (source == null || source.trim().isEmpty()) return false;

        String q = query.trim().toLowerCase();
        String s = source.toLowerCase();

        // 1. Kiểm tra khớp trực tiếp (nhanh nhất)
        if (s.contains(q)) return true;

        // 2. Kiểm tra khớp khi bỏ dấu tiếng Việt (ví dụ: gõ "toan" vẫn tìm thấy "Toán")
        return stripAccents(s).contains(stripAccents(q));
    }
}
