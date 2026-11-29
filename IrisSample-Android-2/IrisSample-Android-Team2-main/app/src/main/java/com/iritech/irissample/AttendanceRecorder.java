package com.iritech.irissample;

import android.content.Context;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** Single transactional writer used after face verification. */
final class AttendanceRecorder {
    static boolean record(Context context, String studentId, String subjectId) {
        DatabaseHelper helper = DatabaseHelper.getInstance(context);
        if (!AccessPolicy.can(helper, AccessPolicy.Action.ATTENDANCE, subjectId)
                || !AccessPolicy.canEditStudent(helper, subjectId, studentId))
            throw new SecurityException("Không có quyền điểm danh");
        SimpleDateFormat date = new SimpleDateFormat("dd/MM/yyyy", Locale.ROOT);
        SimpleDateFormat time = new SimpleDateFormat("HH:mm:ss", Locale.ROOT);
        date.setTimeZone(TimeZone.getTimeZone("Asia/Ho_Chi_Minh"));
        time.setTimeZone(date.getTimeZone());
        Date now = new Date();
        SQLiteDatabase db = helper.getWritableDatabase();
        db.beginTransaction();
        try {
            try (Cursor enrolled = db.rawQuery("SELECT 1 FROM enrollments WHERE student_id=? AND subject_id=?",
                    new String[]{studentId, subjectId})) {
                if (!enrolled.moveToFirst()) throw new IllegalStateException("Sinh viên không thuộc môn học");
            }
            try (Cursor existing = db.rawQuery("SELECT 1 FROM checkin_history WHERE student_id=? AND subject_id=? AND checkin_date=?",
                    new String[]{studentId, subjectId, date.format(now)})) {
                if (existing.moveToFirst()) return false;
            }
            ContentValues row = new ContentValues();
            row.put("student_id", studentId); row.put("subject_id", subjectId);
            row.put("checkin_date", date.format(now)); row.put("checkin_time", time.format(now));
            db.insertOrThrow("checkin_history", null, row);
            db.setTransactionSuccessful();
            return true;
        } finally { db.endTransaction(); }
    }
}
