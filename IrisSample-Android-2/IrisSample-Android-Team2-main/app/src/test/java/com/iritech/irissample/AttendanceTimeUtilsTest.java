package com.iritech.irissample;

import org.junit.Test;
import static org.junit.Assert.assertEquals;

public class AttendanceTimeUtilsTest {
    @Test public void overnightClassHasWindowsAcrossMidnight() {
        AttendanceTimeUtils.TimeWindow window =
                AttendanceTimeUtils.parseTimeSlot("Thứ 2 - 23:50 đến 00:30");
        assertEquals(AttendanceTimeUtils.STATUS_CLOSED,
                AttendanceTimeUtils.evaluateCheckinWindow("23:49:59", window));
        assertEquals(AttendanceTimeUtils.STATUS_ON_TIME_WINDOW,
                AttendanceTimeUtils.evaluateCheckinWindow("00:05:00", window));
        assertEquals(AttendanceTimeUtils.STATUS_WAIT_END,
                AttendanceTimeUtils.evaluateCheckinWindow("00:20:00", window));
        assertEquals(AttendanceTimeUtils.STATUS_LATE_WINDOW,
                AttendanceTimeUtils.evaluateCheckinWindow("00:35:00", window));
        assertEquals(AttendanceTimeUtils.STATUS_CLOSED,
                AttendanceTimeUtils.evaluateCheckinWindow("00:46:00", window));
    }

    @Test public void parseDayOfWeekIdentifiesCorrectDays() {
        assertEquals(java.util.Calendar.MONDAY, AttendanceTimeUtils.parseDayOfWeek("Thứ 2 - 07:00 đến 09:00"));
        assertEquals(java.util.Calendar.FRIDAY, AttendanceTimeUtils.parseDayOfWeek("Thứ 6 - 13:00 đến 15:00"));
        assertEquals(java.util.Calendar.SUNDAY, AttendanceTimeUtils.parseDayOfWeek("Chủ nhật - 08:00 đến 10:00"));
        assertEquals(-1, AttendanceTimeUtils.parseDayOfWeek("Không hợp lệ"));
    }
}
