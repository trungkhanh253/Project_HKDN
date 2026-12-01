package com.iritech.irissample;

import android.app.AlertDialog;
import android.content.Intent;
import android.widget.ListView;
import android.widget.EditText;
import android.os.Looper;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class ExistingStudentEnrollmentRobolectricTest {
    private static final String EMAIL = "enroll@example.invalid";
    private org.robolectric.android.controller.ActivityController<StudentListActivity> controller;
    private DatabaseHelper db;

    @Before public void setup() {
        com.iritech.irissample.database.face.FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA", "", "", "", null, ""));
        AccessPolicy.signIn(EMAIL);
        db.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('QA','QA')");
        for (String id : new String[]{"S1", "S2", "S3"}) {
            db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES(?, 'Same Name')", new Object[]{id});
        }
        db.getWritableDatabase().execSQL("INSERT INTO enrollments(student_id,subject_id) VALUES('S1','QA')");
    }

    @After public void cleanup() {
        if (controller != null) controller.pause().stop().destroy();
        AccessPolicy.signOut();
        com.iritech.irissample.database.face.FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private StudentListActivity launch() {
        controller = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", EMAIL).putExtra("subject_id", "QA")).setup();
        return controller.get();
    }

    @Test public void subjectOffersExistingStudentsAndKeepsManualCreation() {
        StudentListActivity activity = launch();
        activity.findViewById(R.id.btnAddStudent).performClick();
        AlertDialog options = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull("Subject should offer manual creation and existing students", options);
        assertEquals(2, options.getListView().getCount());
        options.getListView().performItemClick(null, 0, 0);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        Intent intent = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(AddStudentActivity.class.getName(), intent.getComponent().getClassName());
        assertEquals("QA", intent.getStringExtra("subject_id"));
    }

    @Test public void existingPickerExcludesEnrolledAndPreservesSelectionWhileSearching() {
        StudentListActivity activity = launch();
        activity.findViewById(R.id.btnAddStudent).performClick();
        AlertDialog options = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(options);
        options.getListView().performItemClick(null, 1, 1);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        AlertDialog picker = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        ListView list = picker.findViewById(android.R.id.list);
        assertEquals(2, list.getCount());
        assertFalse(list.getAdapter().getItem(0).toString().contains("S1"));
        list.performItemClick(null, 0, 0);
        EditText search = picker.findViewById(android.R.id.input);
        search.setText("S3");
        assertEquals(1, list.getCount());
        list.performItemClick(null, 0, 0);
        search.setText("");
        assertTrue(list.isItemChecked(0));
        assertTrue(list.isItemChecked(1));
        assertTrue(picker.getButton(AlertDialog.BUTTON_POSITIVE).isEnabled());
    }

    @Test public void addingExistingStudentsOnlyCreatesMemberships() throws Exception {
        StudentListActivity activity = launch();
        ExistingStudentEnrollmentDialog.show(activity, "QA", () -> { });
        AlertDialog picker = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        ListView list = picker.findViewById(android.R.id.list);
        list.performItemClick(null, 0, 0);
        list.performItemClick(null, 1, 1);
        picker.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
        for (int attempt = 0; attempt < 6000 && picker.isShowing(); attempt++) {
            Shadows.shadowOf(Looper.getMainLooper()).idle();
            Thread.sleep(10);
        }
        assertFalse("Enrollment should finish", picker.isShowing());
        try (android.database.Cursor rows = db.getReadableDatabase().rawQuery(
                "SELECT (SELECT COUNT(*) FROM students), (SELECT COUNT(*) FROM enrollments WHERE subject_id='QA')", null)) {
            assertTrue(rows.moveToFirst());
            assertEquals(3, rows.getInt(0));
            assertEquals(3, rows.getInt(1));
        }
        try (android.database.Cursor rows = db.getReadableDatabase().rawQuery(
                "SELECT full_name FROM students WHERE student_id='S2'", null)) {
            assertTrue(rows.moveToFirst());
            assertEquals("Same Name", rows.getString(0));
        }
    }

    @Test public void adminCanChooseForOwnedSubjectButCannotChooseForOtherSubject() {
        String admin = "enroll-admin@example.invalid";
        assertTrue(db.insertAdmin(admin, "test-only-password", "Admin", null, null, null, null, null, "ENROLL-QA"));
        String ownerId = db.getAdminIdByEmail(admin);
        db.getWritableDatabase().execSQL("UPDATE subjects SET instructor_id=?,created_by=? WHERE subject_id='QA'",
                new Object[]{ownerId, ownerId});
        AccessPolicy.signIn(admin);
        controller = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", admin).putExtra("subject_id", "QA")).setup();
        ExistingStudentEnrollmentDialog.show(controller.get(), "QA", () -> { });
        AlertDialog picker = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(picker.findViewById(android.R.id.list));
        picker.dismiss();
        db.getWritableDatabase().execSQL("UPDATE subjects SET instructor_id=NULL,created_by=NULL WHERE subject_id='QA'");
        ExistingStudentEnrollmentDialog.show(controller.get(), "QA", () -> { });
        assertFalse(picker.isShowing());
    }
}
