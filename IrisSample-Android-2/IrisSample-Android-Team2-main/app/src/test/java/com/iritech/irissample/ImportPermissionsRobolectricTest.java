package com.iritech.irissample;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class ImportPermissionsRobolectricTest {
    private static final String SUPER_EMAIL = "super_import_qa@example.invalid";
    private static final String TEACHER_EMAIL = "teacher_import_qa@example.invalid";
    private DatabaseHelper db;

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(SUPER_EMAIL, "test-only-password", "Super", "", "", "", null, ""));
        assertTrue(db.insertAdmin(TEACHER_EMAIL, "test-only-password", "Teacher", null, null, null, null, null, "GV-QA"));
        String teacherId = db.getAdminIdByEmail(TEACHER_EMAIL);
        assertTrue(db.createSubject("OWN-101", "Owned", null, teacherId, teacherId) != -1);
        assertTrue(db.createSubject("OTHER-101", "Other", null, db.getAdminIdByEmail(SUPER_EMAIL), null) != -1);
    }

    @After public void tearDown() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void onlySuperAdminImportsTeachers() {
        assertTrue(ImportPermissions.canImportTeachers(db, SUPER_EMAIL));
        assertFalse(ImportPermissions.canImportTeachers(db, TEACHER_EMAIL));
        assertFalse(ImportPermissions.canImportTeachers(db, null));
    }

    @Test public void teacherAndSuperAdminImportSubjects() {
        assertTrue(ImportPermissions.canImportSubjects(db, SUPER_EMAIL));
        assertTrue(ImportPermissions.canImportSubjects(db, TEACHER_EMAIL));
        assertFalse(ImportPermissions.canImportSubjects(db, null));
    }

    @Test public void teacherImportsStudentsOnlyForOwnedSubject() {
        assertTrue(ImportPermissions.canImportStudents(db, TEACHER_EMAIL, "OWN-101"));
        assertFalse(ImportPermissions.canImportStudents(db, TEACHER_EMAIL, "OTHER-101"));
        assertFalse(ImportPermissions.canImportStudents(db, TEACHER_EMAIL, null));
        assertTrue(ImportPermissions.canImportStudents(db, SUPER_EMAIL, "OTHER-101"));
        assertTrue(ImportPermissions.canImportStudents(db, SUPER_EMAIL, null));
        assertFalse(ImportPermissions.canImportStudents(db, null, "OWN-101"));
    }
}
