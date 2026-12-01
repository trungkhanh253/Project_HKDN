package com.iritech.irissample;

import android.util.Base64;
import android.os.Build;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import javax.crypto.SecretKeyFactory;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.crypto.spec.PBEKeySpec;

/** Salted password hashes shared by local admin and checkin credentials. */
public final class PasswordHash {
    private static final int ITERATIONS = 210_000;
    private PasswordHash() { }

    public static String create(String password) {
        if (password == null) return null;
        byte[] salt = new byte[16];
        new SecureRandom().nextBytes(salt);
        byte[] digest = derive(password, salt, ITERATIONS);
        return "pbkdf2_sha256$" + ITERATIONS + "$"
                + Base64.encodeToString(salt, Base64.NO_WRAP) + "$"
                + Base64.encodeToString(digest, Base64.NO_WRAP);
    }

    public static boolean verify(String password, String stored) {
        if (password == null || stored == null) return false;
        if (stored.startsWith("pbkdf2_sha256$")) {
            try {
                String[] parts = stored.split("\\$");
                if (parts.length != 4) return false;
                int iterations = Integer.parseInt(parts[1]);
                if (iterations < 100_000 || iterations > 1_000_000) return false;
                byte[] salt = Base64.decode(parts[2], Base64.DEFAULT);
                byte[] expected = Base64.decode(parts[3], Base64.DEFAULT);
                return salt.length == 16 && expected.length == 32
                        && MessageDigest.isEqual(derive(password, salt, iterations), expected);
            } catch (RuntimeException e) {
                return false;
            }
        }
        if (stored.matches("(?i)[0-9a-f]{64}")) {
            try {
                byte[] hash = MessageDigest.getInstance("SHA-256")
                        .digest(password.getBytes(StandardCharsets.UTF_8));
                return MessageDigest.isEqual(hash, hexDecode(stored));
            } catch (Exception e) { throw new IllegalStateException(e); }
        }
        return MessageDigest.isEqual(password.getBytes(StandardCharsets.UTF_8),
                stored.getBytes(StandardCharsets.UTF_8));
    }

    public static boolean isHash(String value) {
        return value != null && (value.startsWith("pbkdf2_sha256$")
                || value.matches("(?i)[0-9a-f]{64}"));
    }

    private static byte[] derive(String password, byte[] salt, int iterations) {
        try {
            if (Build.VERSION.SDK_INT < 26) {
                // Android only provides PBKDF2WithHmacSHA256 through SecretKeyFactory on API 26+.
                return deriveWithMac(password, salt, iterations);
            }
            PBEKeySpec spec = new PBEKeySpec(password.toCharArray(), salt, iterations, 256);
            try { return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256")
                    .generateSecret(spec).getEncoded(); }
            finally { spec.clearPassword(); }
        } catch (Exception e) { throw new IllegalStateException(e); }
    }

    private static byte[] deriveWithMac(String password, byte[] salt, int iterations) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        byte[] key = password.getBytes(StandardCharsets.UTF_8);
        mac.init(new SecretKeySpec(key.length == 0 ? new byte[]{0} : key, "HmacSHA256"));
        byte[] block = new byte[salt.length + 4];
        System.arraycopy(salt, 0, block, 0, salt.length);
        block[block.length - 1] = 1;
        byte[] result = mac.doFinal(block);
        byte[] previous = result;
        for (int i = 1; i < iterations; i++) {
            previous = mac.doFinal(previous);
            for (int j = 0; j < result.length; j++) result[j] ^= previous[j];
        }
        return result;
    }

    private static byte[] hexDecode(String hex) {
        byte[] bytes = new byte[hex.length() / 2];
        for (int i = 0; i < bytes.length; i++) {
            bytes[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return bytes;
    }
}
