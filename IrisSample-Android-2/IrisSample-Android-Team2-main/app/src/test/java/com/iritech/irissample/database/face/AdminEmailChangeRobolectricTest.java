package com.iritech.irissample.database.face;

import android.content.Context;
import android.database.Cursor;
import com.iritech.irissample.DatabaseHelper;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class AdminEmailChangeRobolectricTest {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private Context context;

    @Before public void setUp() {
        context = RuntimeEnvironment.getApplication();
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        context.deleteDatabase(FaceDatabase.DATABASE_NAME);
    }

    @After public void tearDown() {
        worker.shutdownNow();
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        context.deleteDatabase(FaceDatabase.DATABASE_NAME);
    }

    @Test public void changingAdminEmailKeepsAccountIdAndRejectsDuplicate() throws Exception {
        worker.submit(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            assertTrue(db.insertSuperAdmin("super@example.com", "password", "Super", "", "", "", null, ""));
            assertTrue(db.insertAdmin("teacher@example.com", "password", "Teacher", "", "", "", null, "", "GV-QA"));
            FaceRepository repo = FaceRepository.getInstance(context);
            String id = db.getAdminIdByEmail("teacher@example.com");
            assertFalse(repo.updateAdmin("teacher@example.com", "renamed@example.com", null,
                    "Updated", "01/01/1990", "0912345678", "Nam", null, "Changed", null).isDuplicate());
            assertEquals(id, db.getAdminIdByEmail("renamed@example.com"));
            assertNull(db.getAdminIdByEmail("teacher@example.com"));
            try (Cursor cursor = db.getAdminByEmail("renamed@example.com")) {
                assertTrue(cursor.moveToFirst());
                assertEquals("Updated", cursor.getString(cursor.getColumnIndexOrThrow("full_name")));
                assertEquals("0912345678", cursor.getString(cursor.getColumnIndexOrThrow("phone")));
            }
            assertThrows(IllegalArgumentException.class, () -> repo.updateAdmin("renamed@example.com",
                    "super@example.com", null, "Other", "", "", "Nam", null, "", null));
            repo.students().saveWithPassword(new com.iritech.irissample.database.StudentEntity("S1", "Student", "student@example.com", "0912345679", null, "123456", null), null, false, false);
            assertThrows(IllegalArgumentException.class, () -> repo.updateAdmin("renamed@example.com",
                    "student@example.com", null, "Other", "", "", "Nam", null, "", null));
            assertEquals(id, db.getAdminIdByEmail("renamed@example.com"));
            try (Cursor cursor = db.getAdminByEmail("super@example.com")) {
                assertTrue(cursor.moveToFirst());
            }
            return null;
        }).get(60, TimeUnit.SECONDS);
    }
}
