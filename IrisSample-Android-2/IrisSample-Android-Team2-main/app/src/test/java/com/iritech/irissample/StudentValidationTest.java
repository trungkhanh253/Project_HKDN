package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.*;

public class StudentValidationTest {
    @Test public void contactPolicyIsOptionalAndTrimsOutsideWhitespace() {
        assertTrue(StudentValidation.validEmail(null)); assertTrue(StudentValidation.validEmail("  "));
        assertTrue(StudentValidation.validEmail(" an@gmail.com "));
        assertTrue(StudentValidation.validPhone(" 0912345678 ")); assertTrue(StudentValidation.validPhone(""));
        for (String value : new String[]{"emailkhonghople", "test@", "a@b", "a b@gmail.com", "a@b .com"}) assertFalse(value, StudentValidation.validEmail(value));
        for (String value : new String[]{"abc123xyz", "0912a45678", "+84912345678", "123", "091 2345678"}) assertFalse(value, StudentValidation.validPhone(value));
    }
}
