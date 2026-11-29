package com.iritech.irissample;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Looper;
import com.iritech.irissample.database.face.FaceDatabase;
import java.io.File;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.TimeUnit;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class ImportCsvActivityRobolectricTest {
    private static final String SUPER_EMAIL = "csv_super_qa@example.invalid";

    @Before public void setUp() {
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        assertTrue(DatabaseHelper.getInstance(RuntimeEnvironment.getApplication())
                .insertSuperAdmin(SUPER_EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        AccessPolicy.signIn(SUPER_EMAIL);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private void deliverAndWait(ImportCsvActivity activity, Uri uri) throws Exception {
        activity.onActivityResult(1, Activity.RESULT_OK, new Intent().setData(uri));
        Field field = ImportCsvActivity.class.getDeclaredField("worker");
        field.setAccessible(true);
        ((ExecutorService) field.get(activity)).submit(() -> {}).get(10, TimeUnit.SECONDS);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
    }

    private Uri csv(String contents) throws Exception {
        File file = File.createTempFile("qa_student_", ".csv", RuntimeEnvironment.getApplication().getCacheDir());
        file.deleteOnExit();
        Files.write(file.toPath(), contents.getBytes(StandardCharsets.UTF_8));
        return Uri.fromFile(file);
    }

    private ImportCsvActivity authorizedActivity() {
        return Robolectric.buildActivity(ImportCsvActivity.class,
                new Intent(RuntimeEnvironment.getApplication(), ImportCsvActivity.class)
                        .putExtra("USER_EMAIL", SUPER_EMAIL)).setup().get();
    }

    @Test public void importsQuotedVietnameseNameAndKeepsFirstDuplicate() throws Exception {
        ImportCsvActivity activity = authorizedActivity();
        deliverAndWait(activity, csv("student_id,full_name,phone,email,photo_path\n"
                + "QA_S1,\"Nguyễn, An\",0912345678,a@example.invalid,\n"
                + "QA_S1,Changed,0912345679,b@example.invalid,\n"));
        try (Cursor rows = DatabaseHelper.getInstance(activity).getAllStudents()) {
            assertEquals(1, rows.getCount());
            assertTrue(rows.moveToFirst());
            assertEquals("Nguyễn An", rows.getString(rows.getColumnIndexOrThrow(DatabaseHelper.COL_FULL_NAME)));
            assertEquals("QA_S1", rows.getString(rows.getColumnIndexOrThrow(DatabaseHelper.COL_STUDENT_ID)));
            assertEquals("0912345678", rows.getString(rows.getColumnIndexOrThrow(DatabaseHelper.COL_PHONE)));
            assertEquals("a@example.invalid", rows.getString(rows.getColumnIndexOrThrow(DatabaseHelper.COL_EMAIL)));
        }
        org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog().getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertEquals(Activity.RESULT_OK, Shadows.shadowOf(activity).getResultCode());
    }

    @Test public void headerOnlyReturnsAfterResultAndUnreadableFileReturnsToCaller() throws Exception {
        ImportCsvActivity activity = authorizedActivity();
        deliverAndWait(activity, csv("student_id,full_name\n"));
        assertFalse(activity.isFinishing());
        org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog()
                .getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertTrue(activity.isFinishing());
        activity = authorizedActivity();
        deliverAndWait(activity, Uri.fromFile(new File(activity.getCacheDir(), "missing_qa.csv")));
        assertTrue(activity.isFinishing());
        try (Cursor rows = DatabaseHelper.getInstance(activity).getAllStudents()) {
            assertEquals(0, rows.getCount());
        }
    }

    @Test public void missingIdentityCannotOpenStudentImport() {
        ImportCsvActivity activity = Robolectric.buildActivity(ImportCsvActivity.class).setup().get();
        assertTrue(activity.isFinishing());
    }
    @Test public void managementEntryPointKeepsValidRowsAndReportsPhysicalErrors() throws Exception {
        StudentManagementActivity activity = Robolectric.buildActivity(StudentManagementActivity.class,
                new Intent().putExtra("USER_EMAIL", SUPER_EMAIL)).get();
        // Exercise the real import entry point without inflating the pre-existing incompatible Material FAB.
        Field db = StudentManagementActivity.class.getDeclaredField("dbHelper"); db.setAccessible(true);
        db.set(activity, DatabaseHelper.getInstance(activity));
        Field email = StudentManagementActivity.class.getDeclaredField("currentUserEmail"); email.setAccessible(true);
        email.set(activity, SUPER_EMAIL);
        java.lang.reflect.Method method = StudentManagementActivity.class.getDeclaredMethod("importFromCsv", Uri.class);
        method.setAccessible(true);
        method.invoke(activity, csv("student_id,full_name,phone,email\n"
                + "SV300,\"Nguyễn, Văn An\",0912345678,an@gmail.com\n"
                + "BAD,Invalid,abc123xyz,test@\n"
                + "SV301,\"Lê \"\"Minh\"\", Khoa\",0912345679,khoa@gmail.com\n"));
        Field field = StudentManagementActivity.class.getDeclaredField("studentWorker"); field.setAccessible(true);
        ((ExecutorService) field.get(activity)).submit(() -> {}).get(30, TimeUnit.SECONDS);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        try (Cursor rows = DatabaseHelper.getInstance(activity).getAllStudents()) {
            assertEquals(2, rows.getCount());
            java.util.Map<String, String[]> actual = new java.util.HashMap<>();
            while (rows.moveToNext()) actual.put(rows.getString(rows.getColumnIndexOrThrow("student_id")),
                    new String[]{rows.getString(rows.getColumnIndexOrThrow("full_name")),
                            rows.getString(rows.getColumnIndexOrThrow("phone")), rows.getString(rows.getColumnIndexOrThrow("email"))});
            assertArrayEquals(new String[]{"Nguyễn Văn An", "0912345678", "an@gmail.com"}, actual.get("SV300"));
            assertArrayEquals(new String[]{"Lê \"Minh\" Khoa", "0912345679", "khoa@gmail.com"}, actual.get("SV301"));
        }
        android.app.AlertDialog dialog = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        String message = Shadows.shadowOf(dialog).getMessage().toString();
        assertTrue(message.contains("Dòng 3:")); assertTrue(message.contains("Thêm mới: 2"));
    }
}
