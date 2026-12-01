package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.*;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;

public class CheckinCredentialTest {
    @Test public void matchesPbkdf2Sha256VectorAndProvider() throws Exception {
        byte[] salt = "salt".getBytes(java.nio.charset.StandardCharsets.UTF_8);
        assertEquals("120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b", CheckinCredential.hex(CheckinCredential.derive("password", salt, 1)));
        byte[] expected = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                .generateSecret(new PBEKeySpec("password".toCharArray(), salt, 4096, 256)).getEncoded();
        assertArrayEquals(expected, CheckinCredential.derive("password", salt, 4096));
    }
    @Test public void randomSaltsAndCorrectWrongPasswords() {
        String first = CheckinCredential.hash("123456"), second = CheckinCredential.hash("123456");
        assertNotEquals(first, second);
        assertTrue(CheckinCredential.verify("123456", first));
        assertFalse(CheckinCredential.verify("654321", first));
        assertFalse(CheckinCredential.verify(first, first));
    }
    @Test public void malformedUnsupportedAndBlankFailClosed() {
        for (String value : new String[]{"$checkin$1$600000$bad$bad", "$checkin$9$600000$x$y", "$other$1", "$checkin$1$2147483647$x$y", ""})
            assertFalse(CheckinCredential.verify(value, value));
        assertFalse(CheckinCredential.verify("", ""));
        assertTrue(CheckinCredential.verify("123456", "123456"));
        assertFalse(CheckinCredential.verify("wrong", "123456"));
    }
    @Test public void hashShapedUserInputIsHashedAsPassword() {
        String supplied = "$checkin$1$600000$bad$bad";
        String stored = CheckinCredential.hash(supplied);
        assertNotEquals(supplied, stored);
        assertTrue(CheckinCredential.verify(supplied, stored));
    }
}
