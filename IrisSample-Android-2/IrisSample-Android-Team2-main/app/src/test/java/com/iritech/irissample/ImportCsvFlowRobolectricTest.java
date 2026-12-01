package com.iritech.irissample;

import android.app.Activity;
import android.content.Intent;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class ImportCsvFlowRobolectricTest {
    private static final String EMAIL = "csv-flow@example.invalid";
    private static final String ADMIN = "csv-admin@example.invalid";
    private org.robolectric.android.controller.ActivityController<ImportCsvActivity> controller;

    @Before public void setup() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA", "", "", "", null, ""));
        assertTrue(db.insertAdmin(ADMIN, "test-only-password", "Admin", null, null, null, null, null, "CSV-QA"));
        String adminId = db.getAdminIdByEmail(ADMIN);
        assertTrue(db.createSubject("CSV-OWN", "Owned", null, adminId, adminId) != -1);
        assertTrue(db.createSubject("CSV-OTHER", "Other", null, db.getAdminIdByEmail(EMAIL), null) != -1);
        AccessPolicy.signIn(EMAIL);
    }

    @After public void cleanup() {
        if (controller != null) controller.pause().stop().destroy();
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private ImportCsvActivity launch() {
        controller = Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent().putExtra("USER_EMAIL", EMAIL)).setup();
        return controller.get();
    }

    @Test public void opensDocumentPickerImmediately() {
        ImportCsvActivity activity = launch();
        org.robolectric.shadows.ShadowActivity.IntentForResult picker =
                Shadows.shadowOf(activity).getNextStartedActivityForResult();
        assertNotNull("Import should open file selection without another button", picker);
        assertEquals(Intent.ACTION_OPEN_DOCUMENT, picker.intent.getAction());
        assertTrue(picker.intent.hasCategory(Intent.CATEGORY_OPENABLE));
    }

    @Test public void cancelReturnsToCaller() {
        ImportCsvActivity activity = launch();
        activity.onActivityResult(1, Activity.RESULT_CANCELED, null);
        assertTrue(activity.isFinishing());
    }

    @Test public void adminOpensPickerForOwnedSubjectAndCanCancel() {
        AccessPolicy.signIn(ADMIN);
        controller = Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent().putExtra("USER_EMAIL", ADMIN).putExtra("subject_id", "CSV-OWN")).setup();
        ImportCsvActivity activity = controller.get();
        assertNotNull(Shadows.shadowOf(activity).getNextStartedActivityForResult());
        activity.onActivityResult(1, Activity.RESULT_CANCELED, null);
        assertTrue(activity.isFinishing());
    }

    @Test public void adminCannotImportOtherAdminsSubject() {
        AccessPolicy.signIn(ADMIN);
        controller = Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent().putExtra("USER_EMAIL", ADMIN).putExtra("subject_id", "CSV-OTHER")).setup();
        assertTrue(controller.get().isFinishing());
        assertNull(Shadows.shadowOf(controller.get()).getNextStartedActivityForResult());
    }

    @Test public void superAdminOpensPickerForAnySubject() {
        controller = Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent().putExtra("USER_EMAIL", EMAIL).putExtra("subject_id", "CSV-OTHER")).setup();
        assertNotNull(Shadows.shadowOf(controller.get()).getNextStartedActivityForResult());
    }
}
