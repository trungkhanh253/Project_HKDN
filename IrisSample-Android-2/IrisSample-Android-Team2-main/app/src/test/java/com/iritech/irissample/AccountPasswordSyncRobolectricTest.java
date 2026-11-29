package com.iritech.irissample;

import android.database.Cursor;
import com.google.gson.JsonObject;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.model.SyncChange;
import java.util.Collections;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

/** Locks in current account behavior without enabling credential Pull. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class AccountPasswordSyncRobolectricTest {
    private static final String EMAIL = "tv5@example.invalid";
    private DatabaseHelper helper;
    private SQLiteSyncRepository repo;

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        helper = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        repo = new SQLiteSyncRepository(RuntimeEnvironment.getApplication());
        assertTrue(helper.insertAdmin(EMAIL, "test-only-old", "TV5", "", "", "", null, "", "TV5"));
    }

    @After public void tearDown() {
        repo.close();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private String storedPassword() {
        try (Cursor c = helper.getAdminByEmail(EMAIL)) {
            assertTrue(c.moveToFirst());
            return c.getString(c.getColumnIndexOrThrow("password"));
        }
    }

    private void acknowledge() {
        for (SyncChange change : repo.getPendingChanges(100)) {
            repo.markSynced(Collections.singletonList(change.getChangeId()));
        }
    }

    @Test public void creationUsesSaltedHashAndPushPreservesIt() {
        String stored = storedPassword();
        assertTrue(stored.startsWith("pbkdf2_sha256$210000$"));
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-old"));
        assertFalse(helper.verifyAdminPassword(EMAIL, "wrong"));
        assertFalse(stored.equals(PasswordHash.create("test-only-old")));
        JsonObject payload = repo.getPendingChanges(10).get(0).getPayload();
        assertTrue(stored.equals(payload.get("password").getAsString()));
        assertFalse(payload.has("reset_token"));
    }

    @Test public void twoAccountsWithSamePasswordUseDifferentSalts() {
        assertTrue(helper.insertSuperAdmin("tv5-other@example.invalid", "test-only-old",
                "Other", "", "", "", null, ""));
        try (Cursor c = helper.getAdminByEmail("tv5-other@example.invalid")) {
            assertTrue(c.moveToFirst());
            String other = c.getString(c.getColumnIndexOrThrow("password"));
            assertFalse(storedPassword().equals(other));
            assertTrue(PasswordHash.verify("test-only-old", other));
        }
    }

    @Test public void changePasswordCreatesOutboxAndProfileUpdateOmitsPassword() {
        acknowledge();
        assertTrue(helper.updateAdmin(EMAIL, "test-only-new", "TV5", "", "", "", null, ""));
        assertFalse(helper.verifyAdminPassword(EMAIL, "test-only-old"));
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-new"));
        assertTrue(storedPassword().equals(repo.getPendingChanges(10).get(0)
                .getPayload().get("password").getAsString()));
        acknowledge();
        assertTrue(helper.updateAdmin(EMAIL, null, "TV5 edited", "", "", "", null, ""));
        assertFalse(repo.getPendingChanges(10).get(0).getPayload().has("password"));
    }

    @Test public void resetConsumesTokenAndNeverPushesToken() {
        acknowledge();
        PasswordResetHelper reset = new PasswordResetHelper(helper);
        String token = reset.createPasswordResetToken(EMAIL);
        assertNotNull(token);
        assertTrue(reset.isResetTokenValid(EMAIL, token));
        for (SyncChange c : repo.getPendingChanges(10)) {
            assertFalse(c.getPayload().has("reset_token"));
            assertFalse(c.getPayload().has("password"));
        }
        acknowledge();
        assertTrue(reset.resetPassword(EMAIL, "test-only-reset", token));
        assertFalse(reset.isResetTokenValid(EMAIL, token));
        assertFalse(reset.resetPassword(EMAIL, "test-only-replay", token));
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-reset"));
        JsonObject payload = repo.getPendingChanges(10).get(0).getPayload();
        assertFalse(payload.has("reset_token"));
        assertTrue(storedPassword().equals(payload.get("password").getAsString()));
    }

    private SyncChange remote(long seq, String name) {
        SyncChange local = repo.getPendingChanges(10).get(0);
        JsonObject payload = local.getPayload().deepCopy();
        payload.addProperty("full_name", name);
        payload.addProperty("password", PasswordHash.create("test-only-remote"));
        payload.addProperty("reset_token", "test-only-remote-token");
        SyncChange change = new SyncChange("remote-" + seq, local.getUuid(), "admin", "UPDATE", payload, seq);
        change.setSeq(seq);
        return change;
    }

    @Test public void pullIgnoresCredentialsAndDoesNotCreateOutbox() {
        SyncChange change = remote(1, "Remote name");
        acknowledge();
        repo.applyPulledChanges(Collections.singletonList(change), 1);
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-old"));
        assertFalse(helper.verifyAdminPassword(EMAIL, "test-only-remote"));
        assertEquals(0, repo.getPendingCount());
        try (Cursor c = helper.getAdminByEmail(EMAIL)) {
            assertTrue(c.moveToFirst());
            assertEquals("Remote name", c.getString(c.getColumnIndexOrThrow("full_name")));
            assertTrue(c.isNull(c.getColumnIndexOrThrow("reset_token")));
        }
    }

    @Test public void pullDefersRowWithPendingLocalChange() {
        SyncChange change = remote(1, "Remote name");
        repo.applyPulledChanges(Collections.singletonList(change), 1);
        assertEquals(1, repo.getPendingCount());
        try (Cursor c = helper.getAdminByEmail(EMAIL)) {
            assertTrue(c.moveToFirst());
            assertEquals("TV5", c.getString(c.getColumnIndexOrThrow("full_name")));
        }
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-old"));
        acknowledge();
        repo.applyPulledChanges(Collections.emptyList(), 1);
        assertEquals(0, repo.getPendingCount());
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-old"));
    }

    @Test public void newPulledAccountHasNoLocalCredential() {
        SyncChange change = remote(1, "Remote name");
        helper.getWritableDatabase().delete("admin", "email=?", new String[]{EMAIL});
        helper.getWritableDatabase().delete("sync_outbox", null, null);
        repo.applyPulledChanges(Collections.singletonList(change), 1);
        assertNull(storedPassword());
        assertFalse(helper.verifyAdminPassword(EMAIL, "test-only-remote"));
        assertEquals(0, repo.getPendingCount());
    }

    @Test public void legacySha256IsVerifiedAndUpgraded() throws Exception {
        byte[] digest = java.security.MessageDigest.getInstance("SHA-256")
                .digest("test-only-legacy".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte b : digest) hex.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
        android.content.ContentValues values = new android.content.ContentValues();
        values.put("password", hex.toString());
        helper.getWritableDatabase().update("admin", values, "email=?", new String[]{EMAIL});
        acknowledge();
        assertFalse(helper.verifyAdminPassword(EMAIL, "wrong"));
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-legacy"));
        assertTrue(storedPassword().startsWith("pbkdf2_sha256$210000$"));
        assertEquals(1, repo.getPendingCount());
    }

    @Test public void adminAuthenticationRejectsLegacyPlaintext() {
        android.content.ContentValues values = new android.content.ContentValues();
        values.put("password", "test-only-plaintext");
        helper.getWritableDatabase().update("admin", values, "email=?", new String[]{EMAIL});
        assertFalse(helper.verifyAdminPassword(EMAIL, "test-only-plaintext"));
    }

    @Test public void resetRejectsTokenRevokedAfterValidation() {
        PasswordResetHelper reset = new PasswordResetHelper(helper);
        String token = reset.createPasswordResetToken(EMAIL);
        assertNotNull(token);
        PasswordResetHelper concurrentReset = new PasswordResetHelper(helper) {
            @Override public boolean isResetTokenValid(String email, String candidate) {
                boolean valid = super.isResetTokenValid(email, candidate);
                // Simulate another request consuming/revoking the token after the read.
                clearExpiredToken(email);
                return valid;
            }
        };
        assertFalse(concurrentReset.resetPassword(EMAIL, "test-only-revoked", token));
        assertTrue(helper.verifyAdminPassword(EMAIL, "test-only-old"));
        assertFalse(helper.verifyAdminPassword(EMAIL, "test-only-revoked"));
    }
}
