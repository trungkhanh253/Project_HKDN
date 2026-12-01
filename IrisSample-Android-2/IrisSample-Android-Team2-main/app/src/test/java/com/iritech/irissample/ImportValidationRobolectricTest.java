package com.iritech.irissample;

import org.junit.After;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class ImportValidationRobolectricTest {
    @After public void cleanUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void duplicateTeacherCodeIsRejectedAcrossDifferentEmails() {
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertAdmin("one@example.com", "password", "One", "", "", "", null, "", "GV202612345"));
        assertFalse(db.insertAdmin("two@example.com", "password", "Two", "", "", "", null, "", "GV202612345"));
    }

    @Test public void timeSlotRequiresRealOrderedTimes() {
        assertTrue(AttendanceTimeUtils.isValidTimeSlot("Thứ 2 - 7:00 đến 9:00"));
        assertFalse(AttendanceTimeUtils.isValidTimeSlot("Thứ 2 - 25:00 đến 9:00"));
        assertFalse(AttendanceTimeUtils.isValidTimeSlot("Thứ 2 - 9:00 đến 7:00"));
        assertFalse(AttendanceTimeUtils.isValidTimeSlot("abc"));
    }
}
