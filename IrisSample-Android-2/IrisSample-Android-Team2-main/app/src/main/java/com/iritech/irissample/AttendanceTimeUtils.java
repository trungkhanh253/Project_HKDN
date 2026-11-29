package com.iritech.irissample;

import java.util.Calendar;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Tính khung giờ điểm danh dựa trên ca học (time_slot) của môn học.
 * Định dạng time_slot: "Thứ 2 - 7:00 đến 9:00"
 *
 * Quy tắc:
 * - [Bắt đầu, Bắt đầu+15p]     : ON_TIME_WINDOW - cho điểm danh đúng giờ
 * - (Bắt đầu+15p, Kết thúc]    : WAIT_END        - chặn, chờ cuối buổi
 * - (Kết thúc, Kết thúc+15p]   : LATE_WINDOW     - cho điểm danh muộn
 * - Ngoài các khung trên       : CLOSED          - chặn, ngoài giờ điểm danh
 */
public class AttendanceTimeUtils {

    public static boolean isValidTimeSlot(String slot) {
        if (slot == null || !slot.trim().matches("(?i)^(?:(?:thứ\\s*[2-7]|chủ nhật)(?:\\s*,\\s*(?:thứ\\s*[2-7]|chủ nhật))*)\\s*-\\s*\\d{1,2}:\\d{2}\\s+đến\\s+\\d{1,2}:\\d{2}$"))
            return false;
        String[] times = slot.substring(slot.indexOf('-') + 1).trim().split("(?i)\\s+đến\\s+");
        int start = validMinuteOfDay(times[0]);
        int end = validMinuteOfDay(times[1]);
        return start >= 0 && end >= 0
                && (end > start || (start >= 18 * 60 && end <= 6 * 60));
    }

    private static int validMinuteOfDay(String time) {
        String[] parts = time.split(":");
        int hour = Integer.parseInt(parts[0]);
        int minute = Integer.parseInt(parts[1]);
        return hour < 24 && minute < 60 ? hour * 60 + minute : -1;
    }

    /**
     * Lấy giá trị Calendar.DAY_OF_WEEK từ chuỗi time_slot (ví dụ: "Thứ 2 - ...", "Chủ nhật - ...").
     * Trả về Calendar.SUNDAY (1) đến Calendar.SATURDAY (7), hoặc -1 nếu không hợp lệ.
     */
    public static int parseDayOfWeek(String timeSlot) {
        if (!isValidTimeSlot(timeSlot)) return -1;
        String dayPart = timeSlot.substring(0, timeSlot.indexOf('-')).trim().toLowerCase(Locale.ROOT);
        if (dayPart.contains("chủ nhật") || dayPart.contains("chu nhat")) {
            return Calendar.SUNDAY;
        }
        for (int d = 2; d <= 7; d++) {
            if (dayPart.contains("thứ " + d) || dayPart.contains("thứ" + d)
                    || dayPart.contains("thu " + d) || dayPart.contains("thu" + d)) {
                return d;
            }
        }
        return -1;
    }

    /**
     * Kiểm tra xem hôm nay có phải là ngày diễn ra ca học theo time_slot hay không (theo múi giờ VN).
     */
    public static boolean isScheduledToday(String timeSlot) {
        if (!isValidTimeSlot(timeSlot)) return true;
        String dayPart = timeSlot.substring(0, timeSlot.indexOf('-')).trim().toLowerCase(Locale.ROOT);
        Calendar cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Ho_Chi_Minh"));
        int today = cal.get(Calendar.DAY_OF_WEEK);
        if (today == Calendar.SUNDAY && (dayPart.contains("chủ nhật") || dayPart.contains("chu nhat"))) {
            return true;
        }
        for (int d = 2; d <= 7; d++) {
            if (today == d && (dayPart.contains("thứ " + d) || dayPart.contains("thứ" + d)
                    || dayPart.contains("thu " + d) || dayPart.contains("thu" + d))) {
                return true;
            }
        }
        return false;
    }

    public static final String STATUS_ON_TIME_WINDOW = "ON_TIME_WINDOW";
    public static final String STATUS_WAIT_END        = "WAIT_END";
    public static final String STATUS_LATE_WINDOW     = "LATE_WINDOW";
    public static final String STATUS_CLOSED          = "CLOSED";

    public static class TimeWindow {
        public final String startTime;   // giờ bắt đầu ca học
        public final String onTimeLimit; // startTime + 15p
        public final String endTime;     // giờ kết thúc ca học
        public final String lateLimit;   // endTime + 15p

        public TimeWindow(String startTime, String onTimeLimit, String endTime, String lateLimit) {
            this.startTime = startTime;
            this.onTimeLimit = onTimeLimit;
            this.endTime = endTime;
            this.lateLimit = lateLimit;
        }
    }

    /**
     * Parse "Thứ 2 - 7:00 đến 9:00" -> khung giờ điểm danh.
     * Invalid slots are rejected so attendance never silently uses the wrong window.
     */
    public static TimeWindow parseTimeSlot(String timeSlotStr) {
        if (!isValidTimeSlot(timeSlotStr)) {
            throw new IllegalArgumentException("Khung giờ học không hợp lệ");
        }
        String[] parts = timeSlotStr.substring(timeSlotStr.indexOf('-') + 1)
                .trim().split("(?i)\\s+đến\\s+");
        String startTime = toHms(parts[0].trim());
        String endTime = toHms(parts[1].trim());

        String onTimeLimit = addMinutes(startTime, 15);
        String lateLimit = addMinutes(endTime, 15);
        return new TimeWindow(startTime, onTimeLimit, endTime, lateLimit);
    }

    private static String toHms(String hourMinStr) {
        String[] hm = hourMinStr.split(":");
        int hour = Integer.parseInt(hm[0].trim());
        int min = Integer.parseInt(hm[1].trim());
        return String.format(Locale.getDefault(), "%02d:%02d:00", hour, min);
    }

    private static String addMinutes(String hms, int minutesToAdd) {
        String[] p = hms.split(":");
        int hour = Integer.parseInt(p[0]);
        int min = Integer.parseInt(p[1]) + minutesToAdd;
        hour += min / 60;
        min = min % 60;
        hour = hour % 24; // đề phòng ca học gần nửa đêm
        return String.format(Locale.getDefault(), "%02d:%02d:00", hour, min);
    }

    /** Giờ hiện tại theo giờ VN, dạng "HH:mm:ss" để so sánh chuỗi trực tiếp. */
    public static String getCurrentTimeHms() {
        Calendar cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Ho_Chi_Minh"));
        return String.format(Locale.getDefault(), "%02d:%02d:%02d",
                cal.get(Calendar.HOUR_OF_DAY),
                cal.get(Calendar.MINUTE),
                cal.get(Calendar.SECOND));
    }

    /** Xác định trạng thái điểm danh tại thời điểm hiện tại so với khung giờ ca học. */
    public static String evaluateCheckinWindow(String currentTimeHms, TimeWindow w) {
        int start = toSeconds(w.startTime);
        int current = afterStart(toSeconds(currentTimeHms), start);
        int onTimeLimit = afterStart(toSeconds(w.onTimeLimit), start);
        int end = afterStart(toSeconds(w.endTime), start);
        int lateLimit = afterStart(toSeconds(w.lateLimit), start);
        if (current <= onTimeLimit) {
            return STATUS_ON_TIME_WINDOW;
        }
        if (current <= end) {
            return STATUS_WAIT_END;
        }
        if (current <= lateLimit) {
            return STATUS_LATE_WINDOW;
        }
        return STATUS_CLOSED;
    }

    private static int toSeconds(String hms) {
        String[] parts = hms.split(":");
        return Integer.parseInt(parts[0]) * 3600 + Integer.parseInt(parts[1]) * 60
                + Integer.parseInt(parts[2]);
    }

    private static int afterStart(int seconds, int start) {
        return seconds < start ? seconds + 24 * 3600 : seconds;
    }
}
