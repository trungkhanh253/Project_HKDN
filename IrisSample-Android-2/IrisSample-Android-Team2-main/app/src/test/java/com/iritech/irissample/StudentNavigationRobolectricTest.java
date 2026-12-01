package com.iritech.irissample;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.view.View;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.Shadows;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StudentNavigationRobolectricTest {
    private static final String SUPER_EMAIL = "student_nav_super_qa@example.invalid";

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        ensureSuperAdmin();
        AccessPolicy.signIn(SUPER_EMAIL);
    }

    @After public void cleanup() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private void ensureSuperAdmin() {
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        if (db.getAdminRole(SUPER_EMAIL) == null) {
            assertTrue(db.insertSuperAdmin(SUPER_EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        }
    }

    @Test public void studentMenuOpensListOnSingleClick() {
        Intent start = new Intent().putExtra("USER_EMAIL", SUPER_EMAIL).putExtra("USER_ROLE", "SUPER_ADMIN");
        MainActivity activity = Robolectric.buildActivity(MainActivity.class, start).setup().get();
        assertTrue(activity.findViewById(R.id.cardSinhVien).performClick());
        Intent launched = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(StudentListActivity.class.getName(), launched.getComponent().getClassName());
    }

    @Test public void repeatedStudentMenuClicksOpenOnlyOneList() {
        Intent start = new Intent().putExtra("USER_EMAIL", SUPER_EMAIL).putExtra("USER_ROLE", "SUPER_ADMIN");
        MainActivity activity = Robolectric.buildActivity(MainActivity.class, start).setup().get();
        Intent initial;
        while ((initial = Shadows.shadowOf(activity).getNextStartedActivity()) != null) {
            assertEquals("android.content.pm.action.REQUEST_PERMISSIONS", initial.getAction());
        }
        for (int i = 0; i < 20; i++) {
            activity.findViewById(R.id.cardSinhVien).performClick();
        }
        Intent launched = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(StudentListActivity.class.getName(), launched.getComponent().getClassName());
        assertEquals(SUPER_EMAIL, launched.getStringExtra("USER_EMAIL"));
        assertEquals("SUPER_ADMIN", launched.getStringExtra("USER_ROLE"));
        assertFalse(launched.hasExtra("subject_id"));
        assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
    }

    @Test public void importButtonOpensCsvScreenWithSubject() {
        ensureSuperAdmin();
        Intent start = new Intent().putExtra("subject_id", "SUBJECT_1")
                .putExtra("USER_EMAIL", SUPER_EMAIL);
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class, start).setup().get();
        assertTrue(activity.findViewById(R.id.btnImportCsv).performClick());
        Intent launched = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(ImportCsvActivity.class.getName(), launched.getComponent().getClassName());
        assertEquals("SUBJECT_1", launched.getStringExtra("subject_id"));
        assertEquals(SUPER_EMAIL, launched.getStringExtra("USER_EMAIL"));
    }

    @Test public void csvPickerOpensDirectlyAndCancelReturnsToCaller() {
        ensureSuperAdmin();
        ImportCsvActivity activity = Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent(RuntimeEnvironment.getApplication(), ImportCsvActivity.class)
                        .putExtra("USER_EMAIL", SUPER_EMAIL)).setup().get();
        Intent picker = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(Intent.ACTION_OPEN_DOCUMENT, picker.getAction());
        assertEquals("*/*", picker.getType());
        assertFalse(picker.hasExtra(Intent.EXTRA_MIME_TYPES));
        assertTrue(picker.hasCategory(Intent.CATEGORY_OPENABLE));
        activity.onActivityResult(1, Activity.RESULT_CANCELED, null);
        assertTrue(activity.isFinishing());
    }

    @Test public void successfulCsvImportReloadsStudentList() {
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", SUPER_EMAIL)).setup().get();
        assertFalse(activity.studentIds.contains("QA_IMPORT_REFRESH"));

        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, "QA_IMPORT_REFRESH");
        student.put(DatabaseHelper.COL_FULL_NAME, "QA Import Refresh");
        DatabaseHelper.getInstance(activity).getWritableDatabase()
                .insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);

        activity.onActivityResult(1001, Activity.RESULT_OK, null);
        assertTrue(activity.studentIds.contains("QA_IMPORT_REFRESH"));
    }
}
