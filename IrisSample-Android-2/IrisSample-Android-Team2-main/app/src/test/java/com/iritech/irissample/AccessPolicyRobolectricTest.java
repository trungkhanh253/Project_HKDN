package com.iritech.irissample;

import static org.junit.Assert.*;

import android.content.Intent;
import android.content.ContentValues;
import android.content.Context;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class AccessPolicyRobolectricTest {
    private static final String SUPER = "policy_super@example.invalid";
    private static final String TEACHER = "policy_teacher@example.invalid";
    private DatabaseHelper db;

    @Before public void setUp() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(SUPER, "test-only-password", "Super", "", "", "", null, ""));
        assertTrue(db.insertAdmin(TEACHER, "test-only-password", "Teacher", null, null, null, null, null, "GV-QA"));
        String teacherId = db.getAdminIdByEmail(TEACHER);
        assertTrue(db.createSubject("OWN", "Owned", null, teacherId, teacherId) != -1);
        assertTrue(db.createSubject("OTHER", "Other", null, db.getAdminIdByEmail(SUPER), null) != -1);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void noSessionDeniesEveryActionEvenWhenIntentClaimsSuperAdmin() {
        for (AccessPolicy.Action action : AccessPolicy.Action.values()) {
            assertFalse(action.name(), AccessPolicy.can(db, action, "OWN"));
        }
        assertTrue(Robolectric.buildActivity(AdminListActivity.class,
                new Intent().putExtra("USER_EMAIL", SUPER)).setup().get().isFinishing());
    }

    @Test public void teacherCannotUseAnotherCourseIdButCanOpenGlobalStudentList() {
        AccessPolicy.signIn(TEACHER);
        for (AccessPolicy.Action action : new AccessPolicy.Action[]{
                AccessPolicy.Action.SUBJECT_VIEW, AccessPolicy.Action.SUBJECT_EDIT,
                AccessPolicy.Action.STUDENT_VIEW, AccessPolicy.Action.STUDENT_EDIT,
                AccessPolicy.Action.STUDENT_IMPORT, AccessPolicy.Action.STUDENT_UNENROLL,
                AccessPolicy.Action.ATTENDANCE}) {
            assertTrue(action.name(), AccessPolicy.can(db, action, "OWN"));
            assertFalse(action.name(), AccessPolicy.can(db, action, "OTHER"));
            assertFalse(action.name(), AccessPolicy.can(db, action, null));
        }
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.DEMO, null));
        assertTrue(Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER).putExtra("subject_id", "OTHER"))
                .setup().get().isFinishing());
    }

    @Test public void teacherGlobalAddStudentChoosesOwnedSubject() {
        AccessPolicy.signIn(TEACHER);
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER)).setup().get();

        activity.findViewById(R.id.btnAddStudent).performClick();
        android.app.AlertDialog dialog = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        dialog.getListView().performItemClick(null, 0, 0);

        Intent next = org.robolectric.Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(next);
        assertEquals(AddStudentActivity.class.getName(), next.getComponent().getClassName());
        assertEquals("OWN", next.getStringExtra("subject_id"));
    }

    @Test public void teacherGlobalEditStudentChoosesEnrolledSubject() {
        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        student.put(DatabaseHelper.COL_FULL_NAME, "Student");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);
        ContentValues enrollment = new ContentValues();
        enrollment.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        enrollment.put(DatabaseHelper.COL_SUBJECT_ID, "OWN");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_ENROLLMENTS, null, enrollment);
        AccessPolicy.signIn(TEACHER);
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER)).setup().get();

        android.widget.ListView list = activity.findViewById(R.id.listViewStudents);
        android.view.View row = list.getAdapter().getView(0, null, list);
        row.findViewById(R.id.btnEdit).performClick();
        android.app.AlertDialog dialog = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        dialog.getListView().performItemClick(null, 0, 0);

        Intent next = org.robolectric.Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(next);
        assertEquals(AddStudentActivity.class.getName(), next.getComponent().getClassName());
        assertEquals("OWN", next.getStringExtra("subject_id"));
        assertEquals("S1", next.getStringExtra("student_id"));
    }

    @Test public void teacherGlobalDeletePromptsToUnenrollOnly() {
        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        student.put(DatabaseHelper.COL_FULL_NAME, "Student");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);
        ContentValues enrollment = new ContentValues();
        enrollment.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        enrollment.put(DatabaseHelper.COL_SUBJECT_ID, "OWN");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_ENROLLMENTS, null, enrollment);
        AccessPolicy.signIn(TEACHER);
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER)).setup().get();

        android.widget.ListView list = activity.findViewById(R.id.listViewStudents);
        android.view.View row = list.getAdapter().getView(0, null, list);
        row.findViewById(R.id.btnDelete).performClick();
        android.app.AlertDialog picker = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(picker);
        picker.getListView().performItemClick(null, 0, 0);
        android.app.AlertDialog confirmation = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        assertTrue(confirmation.findViewById(android.R.id.message) instanceof android.widget.TextView);
        assertTrue(((android.widget.TextView) confirmation.findViewById(android.R.id.message))
                .getText().toString().contains("môn học hiện tại"));
    }

    @Test public void onlySuperAdminMaySendEmail() {
        AccessPolicy.signIn(SUPER);
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_VIEW, "OWN"));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_VIEW, "OTHER"));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.EMAIL_SEND, "OWN"));
        AccessPolicy.signIn(TEACHER);
        assertFalse(AccessPolicy.can(db, AccessPolicy.Action.EMAIL_SEND, "OWN"));
    }

    @Test public void sessionSurvivesProcessStateLossAndLogoutClearsIt() {
        Context context = RuntimeEnvironment.getApplication();
        AccessPolicy.signIn(SUPER);
        AccessPolicy.saveSession(context);
        AccessPolicy.signOut();
        AccessPolicy.restoreSession(context);
        assertEquals(SUPER, AccessPolicy.email());
        context.getSharedPreferences("login_session", Context.MODE_PRIVATE).edit()
                .putLong("signed_in_at", 1L).commit();
        AccessPolicy.restoreSession(context);
        assertNull(AccessPolicy.email());
        AccessPolicy.signIn(SUPER);
        AccessPolicy.saveSession(context);
        AccessPolicy.clearSession(context);
        AccessPolicy.restoreSession(context);
        assertNull(AccessPolicy.email());
    }

    @Test public void roleChangeTakesEffectWithoutSigningInAgain() {
        AccessPolicy.signIn(SUPER, "SUPER_ADMIN", db.getAdminIdByEmail(SUPER));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null));

        ContentValues account = new ContentValues();
        account.put(DatabaseHelper.COL_ADMIN_ROLE, "ADMIN");
        assertEquals(1, db.getWritableDatabase().update(DatabaseHelper.TABLE_ADMIN,
                account, DatabaseHelper.COL_ADMIN_EMAIL + " = ?", new String[]{SUPER}));

        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null));
        assertTrue(AccessPolicy.can(db, AccessPolicy.Action.SUBJECT_CREATE, null));
        assertFalse(AccessPolicy.can(db, AccessPolicy.Action.SUBJECT_VIEW, "OWN"));
    }

    @Test public void globalStudentListCannotWriteAttendanceWithoutSubject() throws Exception {
        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        student.put(DatabaseHelper.COL_FULL_NAME, "Student");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);
        AccessPolicy.signIn(SUPER);
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class,
                new Intent().putExtra("USER_EMAIL", SUPER)).setup().get();

        java.lang.reflect.Method markAttendance = StudentListActivity.class
                .getDeclaredMethod("markAttendance", String.class);
        markAttendance.setAccessible(true);
        markAttendance.invoke(activity, "S1");

        try (android.database.Cursor rows = db.getReadableDatabase().rawQuery(
                "SELECT COUNT(*) FROM " + DatabaseHelper.TABLE_CHECKIN_HISTORY, null)) {
            assertTrue(rows.moveToFirst());
            assertEquals(0, rows.getInt(0));
        }
    }

    @Test public void forgedIntentEmailCannotOpenAnotherProfile() {
        AccessPolicy.signIn(TEACHER);
        assertTrue(Robolectric.buildActivity(ProfileActivity.class,
                new Intent().putExtra("USER_EMAIL", SUPER)).setup().get().isFinishing());
    }

    @Test public void teacherCannotOpenTeacherAdministrationOrBackup() {
        AccessPolicy.signIn(TEACHER);
        assertTrue(Robolectric.buildActivity(AdminListActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER)).setup().get().isFinishing());
        assertTrue(Robolectric.buildActivity(BackupRestoreActivity.class,
                new Intent().putExtra("USER_EMAIL", TEACHER)).setup().get().isFinishing());
    }

    @Test public void superAdminCannotEditAnotherSuperAdminThroughTeacherScreen() {
        AccessPolicy.signIn(SUPER);
        assertTrue(Robolectric.buildActivity(AdminDetailActivity.class,
                new Intent().putExtra("SUPER_ADMIN_EMAIL", SUPER)
                        .putExtra("TARGET_ADMIN_EMAIL", SUPER)).setup().get().isFinishing());
    }

    @Test public void teacherCannotEditStudentOnlyEnrolledInAnotherCourse() {
        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        student.put(DatabaseHelper.COL_FULL_NAME, "Student");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);
        ContentValues enrollment = new ContentValues();
        enrollment.put(DatabaseHelper.COL_STUDENT_ID, "S1");
        enrollment.put(DatabaseHelper.COL_SUBJECT_ID, "OTHER");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_ENROLLMENTS, null, enrollment);
        AccessPolicy.signIn(TEACHER);
        assertFalse(AccessPolicy.canEditStudent(db, "OWN", "S1"));
        assertTrue(AccessPolicy.canEditStudent(db, "OWN", "NEW"));
        enrollment.put(DatabaseHelper.COL_SUBJECT_ID, "OWN");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_ENROLLMENTS, null, enrollment);
        assertTrue(AccessPolicy.canEditStudent(db, "OWN", "S1"));
        AccessPolicy.signIn(SUPER);
        assertTrue(AccessPolicy.canEditStudent(db, null, "S1"));
    }

    @Test public void loginActivityResumesSavedSessionWithoutSigningOut() {
        android.app.Application app = RuntimeEnvironment.getApplication();
        Shadows.shadowOf(app).grantPermissions(
                android.Manifest.permission.CAMERA,
                android.Manifest.permission.WRITE_EXTERNAL_STORAGE,
                android.Manifest.permission.READ_EXTERNAL_STORAGE,
                android.Manifest.permission.READ_PHONE_STATE,
                android.Manifest.permission.ACCESS_NETWORK_STATE);
        AccessPolicy.signIn(SUPER);
        AccessPolicy.saveSession(app);
        AccessPolicy.signOut();
        AccessPolicy.restoreSession(app);

        LoginActivity activity = Robolectric.buildActivity(LoginActivity.class).create().get();
        assertEquals(SUPER, AccessPolicy.email());
        assertTrue(activity.isFinishing());
        Intent next = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(MainActivity.class.getName(), next.getComponent().getClassName());
    }
}
