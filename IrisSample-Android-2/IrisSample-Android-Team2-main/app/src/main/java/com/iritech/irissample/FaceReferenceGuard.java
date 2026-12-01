package com.iritech.irissample;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.database.Cursor;

import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;

import java.io.File;

/** Attendance may only start when a previously enrolled reference face exists. */
public final class FaceReferenceGuard {
    private FaceReferenceGuard() { }

    public static boolean hasReferenceFace(Context context, DatabaseHelper db, String studentId) {
        if (context == null || db == null || studentId == null || studentId.trim().isEmpty()) {
            return false;
        }

        String photoPath = null;
        try (Cursor cursor = db.getReadableDatabase().rawQuery(
                "SELECT embedding, photo_path FROM students WHERE student_id = ? LIMIT 1",
                new String[]{studentId})) {
            if (!cursor.moveToFirst()) return false;
            byte[] blob = cursor.isNull(0) ? null : cursor.getBlob(0);
            if (FaceSimilarityCalculator.isValidEmbedding(FaceEmbeddingConverter.toFloatArray(blob))) {
                return true;
            }
            photoPath = cursor.isNull(1) ? null : cursor.getString(1);
        }

        if (hasReadableFile(photoPath)) return true;
        File root = context.getExternalFilesDir(null);
        if (root == null) root = context.getFilesDir();
        File dir = new File(root, FaceCaptureActivity.FOLDER_STUDENTS);
        return hasReadableFile(new File(dir, "avatar_" + studentId + ".jpg").getAbsolutePath())
                || hasReadableFile(new File(dir, "face_" + studentId + ".jpg").getAbsolutePath());
    }

    public static void showMissingReferenceDialog(Activity activity) {
        if (activity == null || activity.isFinishing()) return;
        new AlertDialog.Builder(activity)
                .setTitle("Chưa đăng ký khuôn mặt")
                .setMessage("Sinh viên chưa có khuôn mặt tham chiếu nên không thể điểm danh.\n\n"
                        + "Vui lòng đăng ký khuôn mặt ở màn hình sửa sinh viên trước khi điểm danh. "
                        + "Ảnh chụp trong lúc điểm danh không được dùng để xác thực danh tính.")
                .setPositiveButton("Đã hiểu", null)
                .show();
    }

    private static boolean hasReadableFile(String path) {
        return path != null && !path.trim().isEmpty() && new File(path).isFile();
    }
}
