package com.iritech.irissample;

import android.app.AlertDialog;
import android.content.Intent;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import androidx.cardview.widget.CardView;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceRepository;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import java.lang.reflect.Field;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.*;
import static org.junit.Assert.*;

/** Exercises submission callbacks without starting native face initialization or the legacy FAB. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StudentNameFormRobolectricTest {
    private static final String EMAIL = "name_qa@example.invalid";
    private final List<ExecutorService> workers = new ArrayList<>();
    @Before public void setup() {
        FaceDatabase.closeInstance(); DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        DatabaseHelper.getInstance(RuntimeEnvironment.getApplication())
                .insertSuperAdmin(EMAIL, "qa-password", "QA", "", "", "", null, "");
        AccessPolicy.signIn(EMAIL);
    }
    @After public void cleanup() {
        for (ExecutorService worker : workers) worker.shutdownNow();
        AccessPolicy.signOut(); FaceDatabase.closeInstance(); DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }
    private void set(Object target, String name, Object value) throws Exception {
        Field field = target.getClass().getDeclaredField(name); field.setAccessible(true); field.set(target, value);
    }
    private ExecutorService worker(Object target, String name) throws Exception {
        Field field = target.getClass().getDeclaredField(name); field.setAccessible(true);
        ExecutorService worker = (ExecutorService) field.get(target); workers.add(worker); return worker;
    }
    private EditText field(android.content.Context context, String value) {
        EditText input = new EditText(context); input.setText(value); return input;
    }
    @Test public void addSaveCallbackPersistsNormalizedNameAndDisplaysIt() throws Exception {
        AddStudentActivity activity = Robolectric.buildActivity(AddStudentActivity.class, new Intent()).get();
        EditText name = field(activity, "Nguyễn, Văn An");
        set(activity, "edtStudentId", field(activity, "S1")); set(activity, "edtStudentName", name);
        set(activity, "edtStudentEmail", field(activity, "an@gmail.com"));
        set(activity, "edtStudentPhone", field(activity, "0912345678"));
        set(activity, "edtCheckinPassword", field(activity, "123456"));
        set(activity, "btnSaveStudent", new Button(activity)); set(activity, "cardAvatar", new CardView(activity));
        ExecutorService worker = worker(activity, "worker");
        java.lang.reflect.Method save = AddStudentActivity.class.getDeclaredMethod("saveStudent"); save.setAccessible(true); save.invoke(activity);
        assertEquals("Nguyễn Văn An", name.getText().toString());
        StudentEntity saved = worker.submit(() -> FaceRepository.getInstance(activity).students().getById("S1")).get(60, TimeUnit.SECONDS);
        assertNotNull(saved); assertEquals("Nguyễn Văn An", saved.fullName);
        assertEquals("an@gmail.com", saved.email); assertEquals("0912345678", saved.phone);
        assertTrue(CheckinCredential.verify("123456", saved.checkinPassword));
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertEquals(android.app.Activity.RESULT_OK, Shadows.shadowOf(activity).getResultCode());
    }
    @Test public void addingRemovedStudentReenrollsWithoutOverwritingProfile() throws Exception {
        DatabaseHelper helper = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        helper.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('REJOIN','Rejoin')");
        helper.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name,checkin_password) VALUES('S1','Original','123456')");
        helper.getWritableDatabase().execSQL("INSERT INTO enrollments(student_id,subject_id) VALUES('S1','REJOIN')");
        assertTrue(helper.unenrollStudentFromSubject("S1", "REJOIN"));
        AddStudentActivity activity = Robolectric.buildActivity(AddStudentActivity.class, new Intent()).get();
        set(activity, "subjectId", "REJOIN");
        set(activity, "edtStudentId", field(activity, "S1"));
        set(activity, "edtStudentName", field(activity, "Replacement"));
        set(activity, "edtStudentEmail", field(activity, ""));
        set(activity, "edtStudentPhone", field(activity, ""));
        set(activity, "edtCheckinPassword", field(activity, "654321"));
        set(activity, "btnSaveStudent", new Button(activity));
        set(activity, "cardAvatar", new CardView(activity));
        ExecutorService worker = worker(activity, "worker");
        java.lang.reflect.Method save = AddStudentActivity.class.getDeclaredMethod("saveStudent");
        save.setAccessible(true); save.invoke(activity);
        StudentEntity saved = worker.submit(() -> FaceRepository.getInstance(activity).students().getById("S1")).get(60, TimeUnit.SECONDS);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertEquals(android.app.Activity.RESULT_OK, Shadows.shadowOf(activity).getResultCode());
        assertEquals("Original", saved.fullName);
        assertEquals("123456", saved.checkinPassword);
        try (android.database.Cursor c = helper.getReadableDatabase().rawQuery(
                "SELECT COUNT(*) FROM enrollments WHERE student_id='S1' AND subject_id='REJOIN'", null)) {
            assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0));
        }
    }

    private void collectFields(View view, List<EditText> fields) {
        if (view instanceof EditText) fields.add((EditText) view);
        else if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int i = 0; i < group.getChildCount(); i++) collectFields(group.getChildAt(i), fields);
        }
    }
    @Test public void managementDialogStaysOpenAndDoesNotSaveSeparatorOnlyName() throws Exception {
        StudentManagementActivity activity = Robolectric.buildActivity(StudentManagementActivity.class, new Intent()).get();
        set(activity, "dbHelper", DatabaseHelper.getInstance(activity));
        ExecutorService worker = worker(activity, "studentWorker");
        java.lang.reflect.Method show = StudentManagementActivity.class.getDeclaredMethod("showAddEditDialog", StudentManagementActivity.StudentItem.class);
        show.setAccessible(true); show.invoke(activity, new Object[]{null});
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        AlertDialog dialog = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog();
        List<EditText> fields = new ArrayList<>(); collectFields(dialog.getWindow().getDecorView(), fields);
        assertEquals(5, fields.size());
        fields.get(0).setText("S1"); fields.get(1).setText(",; \u00a0;"); fields.get(4).setText("123456");
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).performClick(); Shadows.shadowOf(Looper.getMainLooper()).idle();
        assertTrue("Invalid form must keep its dialog open", dialog.isShowing());
        assertNotNull(fields.get(1).getError()); assertTrue("Name must receive focus", fields.get(1).hasFocus());
        assertNull(worker.submit(() -> FaceRepository.getInstance(activity).students().getById("S1")).get(30, TimeUnit.SECONDS));
        dialog.dismiss();
    }
}
