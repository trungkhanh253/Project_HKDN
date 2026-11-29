package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class SubjectInstructorAssignmentRobolectricTest {

    private Context context;
    private DatabaseHelper dbHelper;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        dbHelper = DatabaseHelper.getInstance(context);

        assertTrue(dbHelper.insertSuperAdmin("super@example.com", "password123", "Super User", "01/01/1990", "0912345678", "Nam", null, ""));
    }

    @After
    public void tearDown() {
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
    }

    @Test
    public void getAllInstructorsIncludesSuperAdminWhenNoAdminsExist() {
        try (Cursor cursor = dbHelper.getAllInstructors()) {
            assertNotNull(cursor);
            assertTrue("Phải tìm thấy ít nhất tài khoản Super Admin", cursor.moveToFirst());
            assertEquals("super@example.com", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_EMAIL)));
            assertEquals("SUPER_ADMIN", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE)));
        }
    }

    @Test
    public void getAllInstructorsIncludesBothAdminAndSuperAdmin() {
        assertTrue(dbHelper.insertAdmin("teacher@example.com", "password123", "Teacher A", "01/01/1992", "0987654321", "Nữ", null, "", "GV01"));

        try (Cursor cursor = dbHelper.getAllInstructors()) {
            assertNotNull(cursor);
            assertEquals(2, cursor.getCount());

            assertTrue(cursor.moveToFirst());
            assertEquals("teacher@example.com", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_EMAIL)));
            assertEquals("ADMIN", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE)));

            assertTrue(cursor.moveToNext());
            assertEquals("super@example.com", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_EMAIL)));
            assertEquals("SUPER_ADMIN", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE)));
        }
    }

    @Test
    public void assignAndUnassignInstructorWorksCorrectly() {
        String superAdminId = dbHelper.getAdminIdByEmail("super@example.com");
        long rowId = dbHelper.createSubject("SUB01", "Lap trinh Android", "T2: 08:00 đến 10:00", superAdminId, null);
        assertTrue(rowId > 0);

        try (Cursor c = dbHelper.getSubjectById("SUB01")) {
            assertTrue(c.moveToFirst());
            assertEquals("UNASSIGNED", c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_STATUS)));
            assertNull(c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID)));
        }

        assertTrue(dbHelper.assignInstructor("SUB01", superAdminId));
        try (Cursor c = dbHelper.getSubjectById("SUB01")) {
            assertTrue(c.moveToFirst());
            assertEquals("ASSIGNED", c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_STATUS)));
            assertEquals(superAdminId, c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID)));
        }

        assertTrue(dbHelper.assignInstructor("SUB01", null));
        try (Cursor c = dbHelper.getSubjectById("SUB01")) {
            assertTrue(c.moveToFirst());
            assertEquals("UNASSIGNED", c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_STATUS)));
            assertNull(c.getString(c.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID)));
        }
    }
}
