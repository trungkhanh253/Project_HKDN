package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.*;

public class SubjectValidationTest {

    // ==================== TEST CASE TC-03-032: MÃ MÔN HỌC (SUBJECT_ID) ====================
    @Test
    public void testValidSubjectId() {
        assertTrue(SubjectValidator.isValidSubjectId("IT4501"));
        assertTrue(SubjectValidator.isValidSubjectId("QA39BASE01"));
        assertTrue(SubjectValidator.isValidSubjectId("MATH_101"));
        assertTrue(SubjectValidator.isValidSubjectId("ENG-102"));
        assertTrue(SubjectValidator.isValidSubjectId("CS50"));
    }

    @Test
    public void testInvalidSubjectIdWithSpecialChars() {
        // TC-03-032: Mã môn chứa ký tự đặc biệt
        assertFalse(SubjectValidator.isValidSubjectId("#$@!%"));
        assertFalse(SubjectValidator.isValidSubjectId("IT@4501"));
        assertFalse(SubjectValidator.isValidSubjectId("CS#101"));
    }

    @Test
    public void testInvalidSubjectIdWithSpacesOrInvalidLength() {
        assertFalse(SubjectValidator.isValidSubjectId("-MM001")); // Bắt đầu bằng dấu gạch ngang
        assertFalse(SubjectValidator.isValidSubjectId("_MM001")); // Bắt đầu bằng dấu gạch dưới
        assertFalse(SubjectValidator.isValidSubjectId("MM001-")); // Kết thúc bằng dấu gạch ngang
        assertFalse(SubjectValidator.isValidSubjectId("MM001_")); // Kết thúc bằng dấu gạch dưới
        assertFalse(SubjectValidator.isValidSubjectId("IT 4501")); // Chứa khoảng trắng
        assertFalse(SubjectValidator.isValidSubjectId("A")); // Quá ngắn < 2
        assertFalse(SubjectValidator.isValidSubjectId("")); // Rỗng
        assertFalse(SubjectValidator.isValidSubjectId(null)); // Null
        assertFalse(SubjectValidator.isValidSubjectId("VERYLONGSTRINGCONTAININGMORETHAN20CHARACTERS")); // Quá dài > 20
    }

    // ==================== TEST CASE TC-03-033: TÊN MÔN HỌC (SUBJECT_NAME) ====================
    @Test
    public void testValidSubjectName() {
        assertTrue(SubjectValidator.isValidSubjectName("Lập Trình Android"));
        assertTrue(SubjectValidator.isValidSubjectName("Mon doi chung TC39"));
        assertTrue(SubjectValidator.isValidSubjectName("Cơ Sở Dữ Liệu - Nâng Cao"));
        assertTrue(SubjectValidator.isValidSubjectName("Lập Trình C++"));
        assertTrue(SubjectValidator.isValidSubjectName("Toán Cao Cấp (Đại Số)"));
    }

    @Test
    public void testInvalidSubjectNameOnlySpecialChars() {
        // TC-03-033: Tên môn chỉ gồm ký tự đặc biệt
        assertFalse(SubjectValidator.isValidSubjectName("!@#$%^&*()"));
        assertFalse(SubjectValidator.isValidSubjectName("???"));
        assertFalse(SubjectValidator.isValidSubjectName("---"));
    }

    @Test
    public void testInvalidSubjectNameEmptyOrBlank() {
        assertFalse(SubjectValidator.isValidSubjectName("   "));
        assertFalse(SubjectValidator.isValidSubjectName(""));
        assertFalse(SubjectValidator.isValidSubjectName(null));
        assertFalse(SubjectValidator.isValidSubjectName("A")); // Quá ngắn < 2
    }

    // ==================== TEST CASE TC-03-037: KHUNG GIỜ HỌC (TIME_SLOT) ====================
    @Test
    public void testValidTimeSlot() {
        assertTrue(SubjectValidator.isValidTimeSlot("Thứ 2 - 07:00 đến 09:00"));
        assertTrue(SubjectValidator.isValidTimeSlot("Chủ nhật - 18:00 đến 20:00"));
        assertTrue(SubjectValidator.isValidTimeSlot("Thứ 2 - 23:50 đến 00:30"));
        assertTrue(SubjectValidator.isValidTimeSlot("Thứ 2, Thứ 4 - 7:30 đến 9:00"));
        assertTrue(SubjectValidator.isValidTimeSlot("Thứ 2, Thứ 6 - 7:00 đến 9:15"));
        assertTrue(SubjectValidator.isValidTimeSlot("")); // Rỗng là hợp lệ (tùy chọn)
        assertTrue(SubjectValidator.isValidTimeSlot(null)); // Null là hợp lệ (tùy chọn)
    }

    @Test
    public void testInvalidTimeSlotGarbageOrOnlySpecialChars() {
        // TC-03-037: Khung giờ chỉ gồm ký tự đặc biệt / rác
        assertFalse(SubjectValidator.isValidTimeSlot("@#$%^&*"));
        assertFalse(SubjectValidator.isValidTimeSlot("!!!!!"));
        assertFalse(SubjectValidator.isValidTimeSlot("Thứ 3 - Ca 2"));
        assertFalse(SubjectValidator.isValidTimeSlot("Thứ 2 - 25:00 đến 09:00"));
    }
}
