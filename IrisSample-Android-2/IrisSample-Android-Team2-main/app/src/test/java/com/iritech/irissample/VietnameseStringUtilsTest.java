package com.iritech.irissample;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class VietnameseStringUtilsTest {

    @Test
    public void testStripAccents() {
        assertEquals("nguyen van dat", VietnameseStringUtils.stripAccents("Nguyễn Văn Đạt"));
        assertEquals("toan roi rac", VietnameseStringUtils.stripAccents("Toán rời rạc"));
        assertEquals("lap trinh di dong", VietnameseStringUtils.stripAccents("Lập trình di động"));
        assertEquals("", VietnameseStringUtils.stripAccents(null));
        assertEquals("", VietnameseStringUtils.stripAccents(""));
    }

    @Test
    public void testContainsIgnoreCaseAndAccents() {
        // Khớp có dấu lẫn không dấu
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Nguyễn Văn An", "nguyen"));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Nguyễn Văn An", "an"));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Toán rời rạc", "toan"));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Toán rời rạc", "TOÁN"));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Đỗ Đức Thắng", "duc"));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Đỗ Đức Thắng", "thang"));

        // Không khớp
        assertFalse(VietnameseStringUtils.containsIgnoreCaseAndAccents("Nguyễn Văn An", "toan"));
        assertFalse(VietnameseStringUtils.containsIgnoreCaseAndAccents(null, "toan"));

        // Query rỗng luôn khớp
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Nguyễn Văn An", ""));
        assertTrue(VietnameseStringUtils.containsIgnoreCaseAndAccents("Nguyễn Văn An", null));
    }
}
