package com.iritech.irissample;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Versioned PBKDF2-HMAC-SHA256 credentials; HmacSHA256 is available on minSdk 23. */
public final class CheckinCredential {
    private static final String PREFIX = "$checkin$";
    private static final int ITERATIONS = 600_000;
    private static final SecureRandom RANDOM = new SecureRandom();
    private CheckinCredential() { }

    public static boolean encoded(String value) { return value != null && value.startsWith("$"); }
    public static boolean isSyncHash(String value) {
        if (value == null) return false;
        String[] parts = value.split("\\$", -1);
        if (parts.length == 4 && parts[0].equals("pbkdf2_sha256")
                && parts[1].matches("[0-9]{6,7}")) {
            int rounds = Integer.parseInt(parts[1]);
            return rounds >= 100_000 && rounds <= 1_000_000
                    && parts[2].matches("[A-Za-z0-9+/]{21}[AQgw]==")
                    && parts[3].matches("[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=");
        }
        if (parts.length == 6 && parts[0].isEmpty() && parts[1].equals("checkin")
                && parts[2].equals("1") && parts[3].matches("[0-9]{6,7}")) {
            int rounds = Integer.parseInt(parts[3]);
            return rounds >= 600_000 && rounds <= 1_200_000
                    && parts[4].matches("[0-9a-fA-F]{32}") && parts[5].matches("[0-9a-fA-F]{64}");
        }
        return false;
    }

    public static String hash(String password) {
        if (password == null || password.isEmpty()) throw new IllegalArgumentException("Mật khẩu trống");
        byte[] salt = new byte[16];
        RANDOM.nextBytes(salt);
        byte[] derived = derive(password, salt, ITERATIONS);
        try { return PREFIX + "1$" + ITERATIONS + "$" + hex(salt) + "$" + hex(derived); }
        finally { Arrays.fill(derived, (byte) 0); }
    }
    public static boolean verify(String password, String stored) {
        if (password == null || password.isEmpty() || stored == null || stored.isEmpty()) return false;
        if (!encoded(stored)) return MessageDigest.isEqual(password.getBytes(StandardCharsets.UTF_8), stored.getBytes(StandardCharsets.UTF_8));
        try {
            String[] parts = stored.split("\\$", -1);
            if (parts.length != 6 || !parts[1].equals("checkin") || !parts[2].equals("1")) return false;
            int iterations = Integer.parseInt(parts[3]);
            if (iterations < 600_000 || iterations > 1_200_000) return false;
            byte[] salt = unhex(parts[4], 16), expected = unhex(parts[5], 32);
            byte[] actual = derive(password, salt, iterations);
            try { return MessageDigest.isEqual(expected, actual); }
            finally { Arrays.fill(actual, (byte) 0); }
        } catch (IllegalArgumentException invalid) { return false; }
    }
    // RFC 8018, one 32-byte block. Avoids API-26-only PBKDF2WithHmacSHA256 provider.
    static byte[] derive(String password, byte[] salt, int iterations) {
        byte[] key = password.getBytes(StandardCharsets.UTF_8);
        try {
            Mac mac;
            try {
                mac = Mac.getInstance("HmacSHA256", "SunJCE");
            } catch (Throwable ignored) {
                mac = Mac.getInstance("HmacSHA256");
            }
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            byte[] input = Arrays.copyOf(salt, salt.length + 4);
            input[input.length - 1] = 1;
            byte[] u = mac.doFinal(input), result = u.clone();
            for (int i = 1; i < iterations; i++) {
                byte[] next = mac.doFinal(u);
                Arrays.fill(u, (byte) 0);
                u = next;
                for (int j = 0; j < result.length; j++) result[j] ^= u[j];
            }
            Arrays.fill(u, (byte) 0);
            return result;
        } catch (GeneralSecurityException unavailable) {
            throw new IllegalStateException("Không thể xử lý mật khẩu an toàn", unavailable);
        } finally { Arrays.fill(key, (byte) 0); }
    }
    static String hex(byte[] bytes) {
        char[] chars = new char[bytes.length * 2];
        String digits = "0123456789abcdef";
        for (int i = 0; i < bytes.length; i++) { chars[i * 2] = digits.charAt((bytes[i] & 255) >>> 4); chars[i * 2 + 1] = digits.charAt(bytes[i] & 15); }
        return new String(chars);
    }
    private static byte[] unhex(String text, int length) {
        if (text.length() != length * 2 || !text.matches("[0-9a-f]+")) throw new IllegalArgumentException("Invalid credential");
        byte[] bytes = new byte[length];
        for (int i = 0; i < length; i++) bytes[i] = (byte) Integer.parseInt(text.substring(i * 2, i * 2 + 2), 16);
        return bytes;
    }
}
