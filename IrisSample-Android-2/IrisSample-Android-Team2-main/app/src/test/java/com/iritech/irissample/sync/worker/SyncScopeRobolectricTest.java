package com.iritech.irissample.sync.worker;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.content.Context;
import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class SyncScopeRobolectricTest {
    private static final String EMAIL = "scope_teacher@example.invalid";
    private Context context;
    private DatabaseHelper db;
    private AndroidSyncPrefs prefs;
    private SQLiteSyncRepository repo;

    @Before public void setUp() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        context.getSharedPreferences("attendance_sync_preferences", Context.MODE_PRIVATE)
                .edit().clear().commit();
        db = DatabaseHelper.getInstance(context);
        prefs = new AndroidSyncPrefs(context);
        repo = new SQLiteSyncRepository(context);
        prefs.setServerMode(true);
        prefs.setScopeSignature("old-scope");
        assertTrue(db.insertAdmin(EMAIL, "test-only-password", "Teacher",
                null, null, null, null, null, "GV-SCOPE"));
        db.setLastSeq(42);
        prefs.setLastSeq(42);
    }

    @After public void tearDown() {
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        context.getSharedPreferences("attendance_sync_preferences", Context.MODE_PRIVATE)
                .edit().clear().commit();
    }

    @Test public void changedScopePreservesPendingOutboxAndBlocksStaleRoleUntilCacheCanReset() {
        db.getWritableDatabase().execSQL("DELETE FROM sync_outbox");
        db.getWritableDatabase().execSQL("INSERT INTO sync_outbox(uuid,table_name,operation,updated_at) "
                + "VALUES('pending-1','admin','INSERT',1)");
        assertEquals(1, repo.getPendingCount());

        SyncWorkScheduler.applyScopeSignature(context, prefs, repo, "new-scope");
        assertTrue(prefs.isScopeInvalid());
        assertEquals(1, repo.getPendingCount());
        assertEquals("old-scope", prefs.getScopeSignature());
        assertNull(db.getAdminRole(EMAIL));
        assertEquals(42, db.getLastSeq());

        db.getWritableDatabase().execSQL("DELETE FROM sync_outbox");
        SyncWorkScheduler.applyScopeSignature(context, prefs, repo, "new-scope");
        assertFalse(prefs.isScopeInvalid());
        assertEquals("new-scope", prefs.getScopeSignature());
        assertEquals(0, db.getLastSeq());
        assertNull(db.getAdminIdByEmail(EMAIL));
    }

    @Test public void failedOutboxAlsoPreventsCacheDeletion() {
        db.getWritableDatabase().execSQL("DELETE FROM sync_outbox");
        db.getWritableDatabase().execSQL("INSERT INTO sync_outbox(uuid,table_name,operation,updated_at,status) "
                + "VALUES('failed-1','admin','INSERT',1,'FAILED')");

        SyncWorkScheduler.applyScopeSignature(context, prefs, repo, "new-scope");
        assertTrue(prefs.isScopeInvalid());
        assertEquals(1, repo.getFailedCount());
        assertNull(db.getAdminRole(EMAIL));

        SyncWorkScheduler.applyScopeSignature(context, prefs, repo, "old-scope");
        assertFalse(prefs.isScopeInvalid());
        assertEquals("ADMIN", db.getAdminRole(EMAIL));
        assertEquals(1, repo.getFailedCount());
    }
}
