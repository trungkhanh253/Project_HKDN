package com.iritech.irissample;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class TeacherCsvHeaderRobolectricTest {
    @Test public void acceptsTeacherSampleAndOptionalColumns() {
        assertTrue(AdminListActivity.isTeacherCsvHeader("email,full_name,password,phone,admin_code"));
        assertTrue(AdminListActivity.isTeacherCsvHeader("\uFEFFemail,full_name,password"));
    }

    @Test public void rejectsStudentAndSubjectSamples() {
        assertFalse(AdminListActivity.isTeacherCsvHeader("student_id,full_name,phone,email,photo_path"));
        assertFalse(AdminListActivity.isTeacherCsvHeader("subject_id,subject_name,time_slot"));
        assertFalse(AdminListActivity.isTeacherCsvHeader("email,full_name"));
    }
}
