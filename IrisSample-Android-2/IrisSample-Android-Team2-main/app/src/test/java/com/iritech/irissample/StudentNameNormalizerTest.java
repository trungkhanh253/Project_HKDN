package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.*;

public class StudentNameNormalizerTest {
    @Test public void tc01Comma() {
        assertEquals("Nguyễn Văn An", StudentNameNormalizer.normalize("Nguyễn, Văn An"));
    }
    @Test public void tc02Semicolon() {
        assertEquals("Trần Thị Bình", StudentNameNormalizer.normalize("Trần; Thị Bình"));
    }
    @Test public void tc03RepeatedSeparatorsAndSpaces() {
        assertEquals("Lê Văn Minh", StudentNameNormalizer.normalize("Lê,; Văn,, Minh"));
        assertEquals("Lê Văn Minh", StudentNameNormalizer.normalize("  Lê  Văn   Minh  "));
    }
    @Test public void unicodeWhitespaceCollapsesAndNormalizationIsIdempotent() {
        String input = "\t Nguyễn\u00a0,\u2003Văn\n\r;\u202fAn\u3000";
        String normalized = StudentNameNormalizer.normalize(input);
        assertEquals("Nguyễn Văn An", normalized);
        assertEquals(normalized, StudentNameNormalizer.normalize(normalized));
    }
    @Test public void tc09PreservesVietnameseCaseQuotesAndOtherUnicodeExactly() {
        String input = "Đỗ \"Ánh\" Ngọc-Hà O’Neil \uD840\uDC00";
        assertEquals(input, StudentNameNormalizer.normalize(input));
        String decomposed = "Nguye\u0302\u0303n Va\u0306n An";
        assertEquals(decomposed, StudentNameNormalizer.normalize(decomposed));
        assertEquals("Nguyễn Văn An", StudentNameNormalizer.normalize("Nguyễn Văn An"));
    }
    @Test public void nullBlankOrSeparatorsOnlyBecomeEmptyAndAreInvalid() {
        for (String input : new String[]{null, "", " \t\n", ",; ,;;", "\u00a0;\u2003,"}) {
            assertEquals("", StudentNameNormalizer.normalize(input));
            assertThrows(IllegalArgumentException.class,
                    () -> StudentValidation.requireValid("S1", input, "", ""));
        }
    }
}
