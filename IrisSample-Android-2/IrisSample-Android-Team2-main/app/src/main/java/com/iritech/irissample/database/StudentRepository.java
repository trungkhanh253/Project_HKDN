package com.iritech.irissample.database;

import android.content.ContentValues;
import android.database.sqlite.SQLiteDatabase;
import androidx.annotation.WorkerThread;
import com.iritech.irissample.database.face.FaceDatabase;

/** Student data and embedding live in the SAME row in attendance.db. */
public final class StudentRepository {
    private final FaceDatabase database;
    public StudentRepository(FaceDatabase database) { this.database = database; }

    @WorkerThread public StudentEntity getById(String id) {
        return database.studentDao().getById(id);
    }

    @WorkerThread public void enrollExisting(String studentId, String subjectId) {
        if (subjectId == null || subjectId.trim().isEmpty()) return;
        database.runInTransaction(() -> {
            if (database.studentDao().getById(studentId) == null)
                throw new IllegalArgumentException("Sinh viên không tồn tại");
            ContentValues values = new ContentValues();
            values.put("student_id", studentId);
            values.put("subject_id", subjectId);
            values.put("enrollment_status", "Not Enrolled");
            database.getOpenHelper().getWritableDatabase().insert(
                    "enrollments", SQLiteDatabase.CONFLICT_IGNORE, values);
        });
    }

    /** Called under FaceRepository's registration lock, after duplicate validation. */
    @WorkerThread public void save(StudentEntity input, String subjectId, boolean edit, boolean newPhoto) {
        saveInternal(input, subjectId, edit, newPhoto, false);
    }

    /** Untrusted form/CSV input: hash-shaped strings are also new passwords. */
    @WorkerThread public void saveWithPassword(StudentEntity input, String subjectId, boolean edit, boolean newPhoto) {
        saveInternal(input, subjectId, edit, newPhoto, true);
    }

    private void saveInternal(StudentEntity input, String subjectId, boolean edit, boolean newPhoto, boolean rawPassword) {
        input.fullName = com.iritech.irissample.StudentNameNormalizer.normalize(input.fullName);
        com.iritech.irissample.StudentValidation.requireValid(input.studentId, input.fullName, input.email, input.phone);
        input.email = com.iritech.irissample.StudentValidation.trim(input.email);
        input.phone = com.iritech.irissample.StudentValidation.trim(input.phone);
        String supplied = input.checkinPassword;
        StudentEntity previous = database.studentDao().getById(input.studentId);
        boolean keep = previous != null && (supplied == null || supplied.isEmpty()
                || (!rawPassword && java.util.Objects.equals(supplied, previous.checkinPassword)));
        if (!rawPassword && !keep && com.iritech.irissample.CheckinCredential.encoded(supplied))
            throw new IllegalStateException("Credential đã thay đổi; hãy tải lại sinh viên");
        String replacement = keep ? null : (supplied == null || supplied.isEmpty() ? ""
                : com.iritech.irissample.CheckinCredential.hash(supplied));
        database.runInTransaction(() -> {
            StudentDao dao = database.studentDao();
            StudentEntity old = dao.getById(input.studentId);
            if (edit && old == null) throw new IllegalStateException("Sinh viên không còn tồn tại");
            input.checkinPassword = keep && old != null ? old.checkinPassword : replacement;
            if (old == null) {
                dao.insert(input);
            } else {
                StudentEntity saved = edit ? input : old;
                saved.uuid = old.uuid;
                saved.updatedAt = old.updatedAt;
                if (newPhoto) {
                    saved.photoPath = input.photoPath;
                    saved.embedding = input.embedding;
                } else {
                    saved.photoPath = old.photoPath;
                    saved.embedding = old.embedding;
                }
                if (dao.update(saved) != 1) throw new IllegalStateException("Không thể cập nhật sinh viên");
            }
            if (!edit && subjectId != null && !subjectId.trim().isEmpty()) {
                ContentValues values = new ContentValues();
                values.put("student_id", input.studentId);
                values.put("subject_id", subjectId);
                values.put("enrollment_status", "Not Enrolled");
                // IGNORE only an already existing enrollment; FK/other errors still fail the transaction.
                database.getOpenHelper().getWritableDatabase().insert(
                        "enrollments", SQLiteDatabase.CONFLICT_IGNORE, values);
            }
        });
    }
}
