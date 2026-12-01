package com.iritech.irissample;

import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.view.View;
import android.widget.TextView;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.shadows.ShadowAlertDialog;
import org.robolectric.annotation.Config;
import java.util.Arrays;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class AttendanceReferenceRobolectricTest {
    private static final String SUPER_EMAIL = "attendance_ref_super_qa@example.invalid";
    private static final String SUBJECT_ID = "QA_REF_SUBJECT";

    private Context context;
    private DatabaseHelper db;

    @Before public void setUp() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(context);
        assertTrue(db.insertSuperAdmin(SUPER_EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        insertSubject();
        AccessPolicy.signIn(SUPER_EMAIL);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
    }

    @Test public void studentWithoutReferenceCannotOpenAttendanceCamera() {
        insertStudent("QA_ATT_NO_REF", null);

        StudentListActivity activity = launchStudentList();
        selectFirstStudent(activity);
        assertTrue(activity.findViewById(R.id.btnIdentify).performClick());

        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        TextView message = dialog.findViewById(android.R.id.message);
        assertNotNull(message);
        assertTrue(message.getText().toString().contains("khuôn mặt tham chiếu"));
        assertNull(Shadows.shadowOf(activity).getNextStartedActivityForResult());
        assertEquals(0, countRows(DatabaseHelper.TABLE_CHECKIN_HISTORY));
        assertNull(studentColumn("QA_ATT_NO_REF", DatabaseHelper.COL_PHOTO_PATH));
        assertNull(studentColumn("QA_ATT_NO_REF", DatabaseHelper.COL_FACE_EMBEDDING));
    }

    @Test public void studentWithReferenceReachesPasswordStep() {
        insertStudent("QA_ATT_HAS_REF", vector());

        StudentListActivity activity = launchStudentList();
        selectFirstStudent(activity);
        assertTrue(activity.findViewById(R.id.btnIdentify).performClick());

        AlertDialog dialog = ShadowAlertDialog.getLatestAlertDialog();
        assertNotNull(dialog);
        assertEquals("Nhập mật khẩu", Shadows.shadowOf(dialog).getTitle().toString());
    }

    private StudentListActivity launchStudentList() {
        Intent intent = new Intent(context, StudentListActivity.class)
                .putExtra("subject_id", SUBJECT_ID)
                .putExtra("USER_EMAIL", SUPER_EMAIL)
                .putExtra("USER_ROLE", "SUPER_ADMIN");
        StudentListActivity activity = Robolectric.buildActivity(StudentListActivity.class, intent).setup().get();
        assertFalse(activity.isFinishing());
        return activity;
    }

    private void selectFirstStudent(StudentListActivity activity) {
        assertNotNull(activity.adapter);
        View row = activity.adapter.getView(0, null, activity.listViewStudents);
        row.findViewById(R.id.layoutRoot).performClick();
    }

    private void insertSubject() {
        ContentValues subject = new ContentValues();
        subject.put(DatabaseHelper.COL_SUBJECT_ID, SUBJECT_ID);
        subject.put(DatabaseHelper.COL_SUBJECT_NAME, "QA Reference Subject");
        subject.put(DatabaseHelper.COL_TIME_SLOT, "Thứ 2 - 7:00 đến 9:00");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_SUBJECTS, null, subject);
    }

    private void insertStudent(String studentId, float[] embedding) {
        ContentValues student = new ContentValues();
        student.put(DatabaseHelper.COL_STUDENT_ID, studentId);
        student.put(DatabaseHelper.COL_FULL_NAME, "QA " + studentId);
        student.put(DatabaseHelper.COL_CHECKIN_PASSWORD, "1234");
        if (embedding != null) {
            student.put(DatabaseHelper.COL_FACE_EMBEDDING,
                    FaceEmbeddingConverter.fromFloatArray(embedding));
        }
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, student);

        ContentValues enrollment = new ContentValues();
        enrollment.put(DatabaseHelper.COL_STUDENT_ID, studentId);
        enrollment.put(DatabaseHelper.COL_SUBJECT_ID, SUBJECT_ID);
        enrollment.put(DatabaseHelper.COL_ENROLLMENT_STATUS, "Enrolled");
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_ENROLLMENTS, null, enrollment);
    }

    private int countRows(String table) {
        try (Cursor cursor = db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM " + table, null)) {
            return cursor.moveToFirst() ? cursor.getInt(0) : 0;
        }
    }

    private String studentColumn(String studentId, String column) {
        try (Cursor cursor = db.getReadableDatabase().rawQuery(
                "SELECT " + column + " FROM students WHERE student_id = ?", new String[]{studentId})) {
            if (!cursor.moveToFirst() || cursor.isNull(0)) return null;
            return cursor.getString(0);
        }
    }

    private static float[] vector() {
        float[] values = new float[FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE];
        Arrays.fill(values, 0.1f);
        values[0] = 0.5f;
        return values;
    }
}
