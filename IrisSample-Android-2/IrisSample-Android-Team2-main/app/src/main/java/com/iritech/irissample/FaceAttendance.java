package com.iritech.irissample;

import android.content.Context;
import android.graphics.Bitmap;
import com.iritech.irissample.database.face.FaceRepository;

/** The image pipeline requires both the student's password and their enrolled face. */
final class FaceAttendance {
    static boolean verifyAndRecord(Context context, String studentId, String subjectId,
                                   String password, Bitmap croppedFace) {
        DatabaseHelper db = DatabaseHelper.getInstance(context);
        if (!FaceReferenceGuard.hasReferenceFace(context, db, studentId)
                || db.verifyCheckinPassword(studentId, password) == null) return false;
        float[] reference = FaceRepository.getInstance(context).getEmbedding(studentId, "students");
        if (!FaceVerification.matches(FaceMatchHelper.getInstance(context), reference, croppedFace)) return false;
        return AttendanceRecorder.record(context, studentId, subjectId);
    }
}
