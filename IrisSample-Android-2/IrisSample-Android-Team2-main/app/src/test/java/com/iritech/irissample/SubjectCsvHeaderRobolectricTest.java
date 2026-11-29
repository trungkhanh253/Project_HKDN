package com.iritech.irissample;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class SubjectCsvHeaderRobolectricTest {
    private static final String ADMIN_EMAIL = "subject_csv_qa@example.invalid";

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        assertTrue(DatabaseHelper.getInstance(RuntimeEnvironment.getApplication())
                .insertSuperAdmin(ADMIN_EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
    }

    @After public void tearDown() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void acceptsSubjectSamplesWithOptionalInstructor() {
        assertTrue(SubjectListActivity.isSubjectCsvHeader("subject_id,subject_name,time_slot"));
        assertTrue(SubjectListActivity.isSubjectCsvHeader("\uFEFFsubject_id,subject_name,time_slot,instructor_id"));
    }

    @Test public void rejectsAdminAndStudentSamples() {
        assertFalse(SubjectListActivity.isSubjectCsvHeader("email,full_name,password,phone,admin_code"));
        assertFalse(SubjectListActivity.isSubjectCsvHeader("student_id,full_name,phone,email,photo_path"));
        assertFalse(SubjectListActivity.isSubjectCsvHeader("subject_id,subject_name"));
    }

    @Test public void importingWrongSamplesDoesNotCreateSubjects() throws Exception {
        SubjectListActivity activity = Robolectric.buildActivity(SubjectListActivity.class,
                new Intent(RuntimeEnvironment.getApplication(), SubjectListActivity.class)
                        .putExtra("USER_EMAIL", ADMIN_EMAIL)).get();
        importCsv(activity, "email,full_name,password,phone,admin_code\n"
                + "teacher@example.invalid,Teacher,Pass123,123,GV1\n");
        importCsv(activity, "student_id,full_name,phone,email,photo_path\n"
                + "SV001,Student,123,student@example.invalid,\n");
        try (Cursor rows = DatabaseHelper.getInstance(activity).getAllSubjectsWithInstructor()) {
            assertEquals(0, rows.getCount());
        }
    }

    private void importCsv(SubjectListActivity activity, String contents) throws Exception {
        File file = File.createTempFile("qa_subject_", ".csv", activity.getCacheDir());
        Files.write(file.toPath(), contents.getBytes(StandardCharsets.UTF_8));
        activity.onActivityResult(100, Activity.RESULT_OK, new Intent().setData(Uri.fromFile(file)));
    }
}
