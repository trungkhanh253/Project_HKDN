package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class UserErrorMessagesTest {
    @Test public void preservesValidationAndDuplicateHeaders() {
        assertEquals("Email không hợp lệ", UserErrorMessages.from(
                new IllegalArgumentException("Email không hợp lệ"), "Không thể lưu"));
        assertEquals("File CSV có cột trùng tên: full_name", UserErrorMessages.from(
                new IllegalArgumentException("File CSV có cột trùng tên: full_name"), "Không thể nhập"));
    }

    @Test public void hidesTechnicalDetailsAndHandlesMissingMessages() {
        assertEquals("Không thể lưu", UserErrorMessages.from(new Exception("SQL constraint failed"), "Không thể lưu"));
        assertEquals("Không thể lưu", UserErrorMessages.from(new Exception(), "Không thể lưu"));
        assertEquals("Không thể lưu", UserErrorMessages.from(null, "Không thể lưu"));
    }
}
