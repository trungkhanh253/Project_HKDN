package com.iritech.irissample;

import android.app.AlertDialog;
import android.content.Intent;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class MockCheckinAccessRobolectricTest {
    private static final String ADMIN_EMAIL = "demo_qa@example.invalid";

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        assertTrue(DatabaseHelper.getInstance(RuntimeEnvironment.getApplication())
                .insertSuperAdmin(ADMIN_EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        AccessPolicy.signIn(ADMIN_EMAIL);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void directLaunchWithoutSuperAdminIdentityIsRejected() {
        MockCheckinActivity activity = Robolectric.buildActivity(MockCheckinActivity.class).setup().get();
        assertTrue(activity.isFinishing());
    }

    @Test public void superAdminMustConfirmRealAttendanceChanges() {
        Intent intent = new Intent().putExtra("USER_EMAIL", ADMIN_EMAIL);
        MockCheckinActivity activity = Robolectric.buildActivity(MockCheckinActivity.class, intent).setup().get();
        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        assertTrue(((android.widget.TextView) dialog.findViewById(android.R.id.message))
                .getText().toString().contains("dữ liệu điểm danh thật"));
        assertFalse(activity.isFinishing());
        dialog.getButton(AlertDialog.BUTTON_NEGATIVE).performClick();
        org.robolectric.Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
        assertTrue(activity.isFinishing());
    }

    @Test public void adminCanOpenDemoAfterConfirmingRealAttendanceChanges() {
        String email = "demo_regular@example.invalid";
        assertTrue(DatabaseHelper.getInstance(RuntimeEnvironment.getApplication())
                .insertAdmin(email, "test-only-password", "QA Teacher", null, null, null, null, null, "GV-DEMO"));
        AccessPolicy.signIn(email);
        Intent intent = new Intent().putExtra("USER_EMAIL", email);
        MockCheckinActivity activity = Robolectric.buildActivity(MockCheckinActivity.class, intent).setup().get();
        assertFalse(activity.isFinishing());
        assertNotNull(ShadowAlertDialog.getLatestAlertDialog());
    }

    @Test public void teacherDemoShowsOnlyAssignedSubjects() {
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        String email = "demo_regular@example.invalid";
        assertTrue(db.insertAdmin(email, "test-only-password", "QA Teacher", null, null, null, null, null, "GV-DEMO"));
        String teacherId = db.getAdminIdByEmail(email);
        assertTrue(db.createSubject("OWN", "Owned", null, teacherId, teacherId) != -1);
        assertTrue(db.createSubject("OTHER", "Other", null, db.getAdminIdByEmail(ADMIN_EMAIL), null) != -1);
        AccessPolicy.signIn(email);
        MockCheckinActivity activity = Robolectric.buildActivity(MockCheckinActivity.class,
                new Intent().putExtra("USER_EMAIL", email)).setup().get();
        ShadowAlertDialog.getLatestAlertDialog().getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        org.robolectric.Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
        android.widget.Spinner spinner = activity.findViewById(R.id.spinnerSubject);
        assertEquals(1, spinner.getCount());
        assertEquals("Owned", spinner.getItemAtPosition(0).toString());
    }
}
