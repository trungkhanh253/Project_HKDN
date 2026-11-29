package com.iritech.irissample;

import android.content.Intent;
import android.os.Looper;
import android.widget.TextView;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class StudentListPaginationRobolectricTest {
    private static final String EMAIL = "paging@example.invalid";
    private DatabaseHelper db;
    private org.robolectric.android.controller.ActivityController<StudentListActivity> controller;

    @Before public void setup() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA", "", "", "", null, ""));
        AccessPolicy.signIn(EMAIL);
        db.applyRemote(() -> {
            db.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('PAGE','Page')");
            for (int i = 0; i < 45; i++) {
                String id = String.format(java.util.Locale.ROOT, "S%02d", i);
                db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES(?, 'Test')", new Object[]{id});
                db.getWritableDatabase().execSQL("INSERT INTO enrollments(student_id,subject_id) VALUES(?,'PAGE')", new Object[]{id});
            }
        });
    }

    @After public void cleanup() {
        if (controller != null) controller.pause().stop().destroy();
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private StudentListActivity launch(boolean subject) {
        Intent intent = new Intent().putExtra("USER_EMAIL", EMAIL);
        if (subject) intent.putExtra("subject_id", "PAGE");
        controller = Robolectric.buildActivity(StudentListActivity.class, intent).setup();
        StudentListActivity activity = controller.get();
        activity.getWindow().getDecorView().layout(0, 0, 1080, 1920);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        return activity;
    }

    private android.view.View control(StudentListActivity activity, String name) {
        int id = activity.getResources().getIdentifier(name, "id", activity.getPackageName());
        assertNotEquals("Missing pagination control: " + name, 0, id);
        return activity.findViewById(id);
    }

    private void reload(StudentListActivity activity, String subject) throws Exception {
        java.lang.reflect.Method reload = StudentListActivity.class.getDeclaredMethod("reloadStudents", String.class);
        reload.setAccessible(true); reload.invoke(activity, subject);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
    }

    @Test public void pagingAndSearchCoverAllStudents() {
        StudentListActivity activity = launch(false);
        assertEquals(20, activity.adapter.getCount());
        assertFalse(control(activity, "btnPreviousStudentPage").isEnabled());
        control(activity, "btnNextStudentPage").performClick();
        assertEquals("S20", activity.adapter.getStudentId(0));
        control(activity, "btnNextStudentPage").performClick();
        assertEquals(5, activity.adapter.getCount());
        assertFalse(control(activity, "btnNextStudentPage").isEnabled());
        activity.edtSearch.setText("S44");
        assertEquals(1, activity.adapter.getCount());
        assertFalse(control(activity, "btnPreviousStudentPage").isEnabled());
        activity.edtSearch.setText("No match");
        assertEquals(0, activity.adapter.getCount());
        assertFalse(control(activity, "btnNextStudentPage").isEnabled());
    }

    @Test public void unchangedGlobalRefreshKeepsPageAndDoesNotNotify() throws Exception {
        verifyRefresh(false);
    }

    @Test public void sameNamesAcrossPagesAreDistinctStudentsWithoutDuplicateRows() {
        StudentListActivity activity = launch(false);
        java.util.Set<String> ids = new java.util.HashSet<>();
        do {
            for (int i = 0; i < activity.adapter.getCount(); i++) {
                assertTrue("A student must appear only once", ids.add(activity.adapter.getStudentId(i)));
            }
            if (!control(activity, "btnNextStudentPage").isEnabled()) break;
            control(activity, "btnNextStudentPage").performClick();
        } while (true);
        assertEquals(45, ids.size());
    }

    @Test public void rowsShowStudentCodeAndPageRange() {
        StudentListActivity activity = launch(false);
        android.view.View row = activity.adapter.getView(0, null, activity.listViewStudents);
        int codeId = activity.getResources().getIdentifier("tvStudentCode", "id", activity.getPackageName());
        assertNotEquals("Student code should distinguish identical names", 0, codeId);
        assertTrue(((TextView) row.findViewById(codeId)).getText().toString().contains("S00"));
        control(activity, "btnNextStudentPage").performClick();
        String range = ((TextView) control(activity, "tvStudentPageRange")).getText().toString();
        assertTrue(range.contains("21–40"));
        assertTrue(range.contains("45"));
    }

    @Test public void unchangedSubjectRefreshKeepsAdapterAndScroll() throws Exception {
        verifyRefresh(true);
    }

    private void verifyRefresh(boolean subject) throws Exception {
        StudentListActivity activity = launch(subject);
        control(activity, "btnNextStudentPage").performClick();
        StudentAdapter original = activity.adapter;
        java.util.concurrent.atomic.AtomicInteger notifications = new java.util.concurrent.atomic.AtomicInteger();
        original.registerDataSetObserver(new android.database.DataSetObserver() {
            @Override public void onChanged() { notifications.incrementAndGet(); }
        });
        activity.listViewStudents.setSelectionFromTop(6, -17);
        Shadows.shadowOf(Looper.getMainLooper()).idle();
        int first = activity.listViewStudents.getFirstVisiblePosition();
        reload(activity, subject ? "PAGE" : null);
        assertSame(original, activity.adapter);
        assertEquals(0, notifications.get());
        assertEquals(first, activity.listViewStudents.getFirstVisiblePosition());
        assertEquals(20, activity.adapter.getCount());
        assertTrue(((TextView) control(activity, "tvStudentPage")).getText().toString().contains("2/3"));
    }
}
