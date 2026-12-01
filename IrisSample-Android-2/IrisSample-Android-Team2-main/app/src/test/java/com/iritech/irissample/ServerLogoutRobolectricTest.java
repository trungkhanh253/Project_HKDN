package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import com.iritech.irissample.auth.AuthTokenStore;
import com.iritech.irissample.sync.api.SyncApiFactory;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.manager.SyncManager;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class ServerLogoutRobolectricTest {
    private Context context;
    private AndroidSyncPrefs prefs;
    private DatabaseHelper db;

    @Before public void setup() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        context.getSharedPreferences("attendance_sync_preferences", 0).edit().clear().commit();
        SyncManager.resetInstanceForTesting();
        SyncApiFactory.clearCache();
        prefs = new AndroidSyncPrefs(context);
        prefs.setServerMode(true);
        prefs.setServerUrl("http://127.0.0.1:1/");
        assertTrue(prefs.saveServerLogin("access", "refresh", "OWNER"));
        db = DatabaseHelper.getInstance(context);
        db.setLastSeq(50);
        AccessPolicy.signIn("owner@example.invalid");
        AccessPolicy.saveSession(context);
    }

    @After public void cleanup() {
        AccessPolicy.clearSession(context);
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        context.getSharedPreferences("attendance_sync_preferences", 0).edit().clear().commit();
        SyncManager.resetInstanceForTesting();
        SyncApiFactory.clearCache();
    }

    @Test public void offlineLogoutDoesNotClearSessionOrPendingChanges() {
        db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('UNSENT','Keep')");
        db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('FAILED','Keep too')");
        SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
        repo.markFailed(java.util.Collections.singletonList(repo.getPendingChanges(10).get(0).getChangeId()), "offline");
        assertEquals(1, repo.getPendingCount());
        assertEquals(1, repo.getFailedCount());

        try {
            ServerSessionCoordinator.logout(context);
            fail("Logout must wait for pending changes to sync");
        } catch (IllegalStateException expected) {
            assertTrue(expected.getMessage().contains("Đồng bộ chưa hoàn tất"));
        }

        assertEquals("access", prefs.getAuthToken());
        assertEquals("refresh", prefs.getRefreshToken());
        assertTrue(prefs.isAutoSyncEnabled());
        assertEquals("owner@example.invalid", AccessPolicy.email());
        AccessPolicy.signOut();
        AccessPolicy.restoreSession(context);
        assertEquals("owner@example.invalid", AccessPolicy.email());
        assertEquals("OWNER", prefs.getServerAccountId());
        assertEquals(50, db.getLastSeq());
        assertEquals(2, repo.getPendingCount());
        assertEquals(0, repo.getFailedCount());
        try (Cursor c = db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM students", null)) {
            assertTrue(c.moveToFirst());
            assertEquals(2, c.getInt(0));
        }
    }

    @Test public void refreshStartedBeforeLogoutCannotRestoreTokens() {
        AuthTokenStore stale = AuthTokenStore.persisted(context);
        ServerSessionCoordinator.logout(context);
        stale.setAuthToken("late-access");
        stale.setRefreshToken("late-refresh");
        assertEquals("", prefs.getAuthToken());
        assertEquals("", prefs.getRefreshToken());
    }

    @Test public void logoutWithoutPendingChangesClearsSession() {
        ServerSessionCoordinator.logout(context);
        assertEquals("", prefs.getAuthToken());
        assertEquals("", prefs.getRefreshToken());
        assertFalse(prefs.isAutoSyncEnabled());
        assertNull(AccessPolicy.email());
        assertEquals("OWNER", prefs.getServerAccountId());
    }
}
