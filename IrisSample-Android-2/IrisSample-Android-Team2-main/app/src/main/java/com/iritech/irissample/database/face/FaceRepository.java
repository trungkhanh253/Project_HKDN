package com.iritech.irissample.database.face;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.Log;
import androidx.annotation.WorkerThread;
import androidx.sqlite.db.SupportSQLiteDatabase;
import com.iritech.irissample.FaceMatchHelper;
import com.iritech.irissample.FacePhotoFiles;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.StudentRepository;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.locks.ReentrantLock;

/** One database and one registration lock for students and admin biometrics. */
public final class FaceRepository {
    private static final String TAG = "FaceRepository";
    private static volatile FaceRepository INSTANCE;
    private final Context context;
    private final FaceDatabase database;
    private final StudentRepository students;
    private final ReentrantLock registrationLock = new ReentrantLock();
    private boolean legacySynced;

    private FaceRepository(Context context) {
        this.context = context.getApplicationContext();
        database = FaceDatabase.getInstance(this.context);
        students = new StudentRepository(database);
    }

    public static FaceRepository getInstance(Context context) {
        if (INSTANCE == null) {
            synchronized (FaceRepository.class) {
                if (INSTANCE == null) INSTANCE = new FaceRepository(context);
            }
        }
        return INSTANCE;
    }

    static void resetInstance() { INSTANCE = null; }
    public StudentRepository students() { return students; }

    private static void validateType(String type) {
        if (!"students".equals(type) && !"admins".equals(type)) {
            throw new IllegalArgumentException("Unknown face user type: " + type);
        }
    }

    /** Snapshot for repeated RAM matching/benchmarking. No JPG access or inference. */
    @WorkerThread public List<FaceEmbeddingEntity> getEmbeddings(String type) {
        if (type != null) validateType(type);
        List<FaceEmbeddingEntity> result = new ArrayList<>();
        if (type == null || "students".equals(type)) result.addAll(database.studentDao().getFaceEmbeddings());
        if (type == null || "admins".equals(type)) result.addAll(database.faceEmbeddingDao().getByUserType("admins"));
        return result;
    }

    /** Invalid input raises an error; it must never be interpreted as permission to register. */
    @WorkerThread public DuplicateCheckResult checkDuplicateFace(float[] embedding, String type, String excludeId) {
        registrationLock.lock();
        try {
            return FaceMatcher.findBestMatch(embedding, getEmbeddings(type), type, excludeId);
        } finally { registrationLock.unlock(); }
    }

    @WorkerThread public float[] getEmbedding(String id, String type) {
        validateType(type);
        if ("students".equals(type)) {
            StudentEntity student = students.getById(id);
            return student == null ? null : student.embedding;
        }
        FaceEmbeddingEntity face = database.faceEmbeddingDao().getByEntityId(id, type);
        return face == null ? null : FaceEmbeddingConverter.toFloatArray(face.getEmbeddingBlob());
    }

    /** Check + student/embedding + enrollment commit share a registration lock and Room transaction. */
    @WorkerThread public boolean insertStudentWithoutFace(StudentEntity student) {
        if (student.studentId.trim().isEmpty()) throw new IllegalArgumentException("Mã sinh viên trống");
        if (student.embedding != null) throw new IllegalArgumentException("Use face registration to save an embedding");
        registrationLock.lock();
        try {
            if (students.getById(student.studentId) != null) return false;
            students.saveWithPassword(student, null, false, false);
            if (student.photoPath != null) legacySynced = false;
            return true;
        } finally { registrationLock.unlock(); }
    }

    @WorkerThread public DuplicateCheckResult saveStudent(StudentEntity student, String subjectId,
                                                          boolean edit, boolean newPhoto) {
        return saveStudentInternal(student, subjectId, edit, newPhoto, false);
    }

    @WorkerThread public DuplicateCheckResult saveStudentWithPassword(StudentEntity student, String subjectId,
                                                                      boolean edit, boolean newPhoto) {
        return saveStudentInternal(student, subjectId, edit, newPhoto, true);
    }

    private DuplicateCheckResult saveStudentInternal(StudentEntity student, String subjectId,
                                                     boolean edit, boolean newPhoto, boolean rawPassword) {
        registrationLock.lock();
        try {
            if (student.studentId.trim().isEmpty()) throw new IllegalArgumentException("Mã sinh viên trống");
            StudentEntity original = students.getById(student.studentId);
            String originalPhoto = original == null ? null : original.photoPath;
            if (newPhoto || (students.getById(student.studentId) == null && student.embedding != null)) {
                float[] previous = getEmbedding(student.studentId, "students");
                if (previous != null && !FaceSimilarityCalculator.isMatch(previous, student.embedding)) {
                    throw new IllegalArgumentException("Khuôn mặt không khớp với sinh viên hiện tại");
                }
                DuplicateCheckResult duplicate = checkDuplicateFace(student.embedding, "students", student.studentId);
                if (duplicate.isDuplicate()) return duplicate;
            }
            if (rawPassword) students.saveWithPassword(student, subjectId, edit, newPhoto);
            else students.save(student, subjectId, edit, newPhoto);
            deleteUnreferencedPhoto(originalPhoto);
            if (student.embedding == null && student.photoPath != null) legacySynced = false;
            return DuplicateCheckResult.noDuplicate();
        } finally { registrationLock.unlock(); }
    }

    @WorkerThread public boolean saveFaceEmbedding(String id, String type, String name, String path, float[] embedding) {
        validateType(type);
        byte[] blob = FaceEmbeddingConverter.fromFloatArray(embedding);
        if (id == null || id.trim().isEmpty() || blob == null) {
            throw new IllegalArgumentException("Invalid face identity or embedding");
        }
        registrationLock.lock();
        try {
            if ("students".equals(type)) return database.studentDao().updateEmbedding(id, blob) == 1;
            database.faceEmbeddingDao().insertOrUpdate(new FaceEmbeddingEntity(
                    id, type, name, path, blob, System.currentTimeMillis()));
            return true;
        } finally { registrationLock.unlock(); }
    }

    @WorkerThread public DuplicateCheckResult registerFaceIfNoDuplicate(String id, String type, String name,
                                                                        String path, float[] embedding) {
        registrationLock.lock();
        try {
            DuplicateCheckResult duplicate = checkDuplicateFace(embedding, type, id);
            if (duplicate.isDuplicate()) return duplicate;
            if (!saveFaceEmbedding(id, type, name, path, embedding)) {
                throw new IllegalStateException("Face owner does not exist");
            }
            return DuplicateCheckResult.noDuplicate();
        } finally { registrationLock.unlock(); }
    }

    /** Admin profile and its new embedding commit in the same physical database. */
    @WorkerThread public DuplicateCheckResult updateAdmin(String email, String newEmail, String password,
            String name, String dob, String phone, String gender, String path, String description, float[] embedding) {
        registrationLock.lock();
        try {
            String[] originalPhoto = {null};
            DuplicateCheckResult result = database.runInTransaction(() -> {
                SupportSQLiteDatabase db = database.getOpenHelper().getWritableDatabase();
                String id;
                try (Cursor cursor = db.query("SELECT admin_id,photo_path FROM admin WHERE email = ?", new Object[]{email})) {
                    if (!cursor.moveToFirst()) throw new IllegalStateException("Admin không còn tồn tại");
                    id = cursor.getString(0);
                    originalPhoto[0] = cursor.getString(1);
                }
                if (newEmail == null || !android.util.Patterns.EMAIL_ADDRESS.matcher(newEmail).matches()) {
                    throw new IllegalArgumentException("Email không hợp lệ");
                }
                try (Cursor duplicateEmail = db.query("SELECT admin_id FROM admin WHERE email = ? COLLATE NOCASE AND admin_id != ?",
                        new Object[]{newEmail, id})) {
                    if (duplicateEmail.moveToFirst()) throw new IllegalArgumentException("Email đã được sử dụng");
                }
                try (Cursor duplicateStudent = db.query("SELECT student_id FROM students WHERE email = ? COLLATE NOCASE",
                        new Object[]{newEmail})) {
                    if (duplicateStudent.moveToFirst()) throw new IllegalArgumentException("Email đã được sử dụng");
                }
                if (embedding != null) {
                    float[] previous = getEmbedding(id, "admins");
                    if (previous != null && !FaceSimilarityCalculator.isMatch(previous, embedding)) {
                        throw new IllegalArgumentException("Khuôn mặt không khớp với tài khoản hiện tại");
                    }
                    DuplicateCheckResult duplicate = checkDuplicateFace(embedding, "admins", id);
                    if (duplicate.isDuplicate()) return duplicate;
                }
                ContentValues values = new ContentValues();
                values.put("email", newEmail);
                values.put("full_name", name);
                values.put("date_of_birth", dob);
                values.put("phone", phone);
                values.put("gender", gender);
                values.put("description", description);
                if (path != null) values.put("photo_path", path);
                if (password != null && !password.isEmpty()) values.put("password", hashPassword(password));
                if (db.update("admin", SQLiteDatabase.CONFLICT_ABORT, values, "admin_id = ?", new Object[]{id}) != 1) {
                    throw new IllegalStateException("Không thể cập nhật Admin");
                }
                if (embedding != null) saveFaceEmbedding(id, "admins", name, path, embedding);
                else {
                    FaceEmbeddingEntity stored = database.faceEmbeddingDao().getByEntityId(id, "admins");
                    if (stored != null) {
                        stored.setFullName(name);
                        database.faceEmbeddingDao().insertOrUpdate(stored);
                    }
                }
                return DuplicateCheckResult.noDuplicate();
            });
            if (!result.isDuplicate()) deleteUnreferencedPhoto(originalPhoto[0]);
            return result;
        } finally { registrationLock.unlock(); }
    }

    private void deleteUnreferencedPhoto(String path) {
        if (path == null) return;
        try (Cursor references = database.getOpenHelper().getReadableDatabase().query(
                "SELECT 1 FROM students WHERE photo_path = ? UNION ALL SELECT 1 FROM admin WHERE photo_path = ? LIMIT 1",
                new Object[]{path, path})) {
            if (references.moveToFirst()) return;
            File old = new File(path).getCanonicalFile();
            String name = old.getName();
            if (!name.startsWith("avatar_") && !name.startsWith("face_") && !name.startsWith("temp_avatar_")) return;
            for (String type : new String[]{"students", "admins"}) {
                if (FacePhotoFiles.directory(context, type).getCanonicalFile().equals(old.getParentFile())) old.delete();
            }
        } catch (Exception e) {
            // Housekeeping must not turn a committed save into a reported failure.
            Log.w(TAG, "Could not remove an unused avatar", e);
        }
    }

    private static String hashPassword(String password) {
        return com.iritech.irissample.PasswordHash.create(password);
    }
    @WorkerThread public void deleteFaceEmbedding(String id, String type) {
        validateType(type);
        registrationLock.lock();
        try {
            if ("students".equals(type)) database.studentDao().updateEmbedding(id, null);
            else database.faceEmbeddingDao().deleteByEntityId(id, type);
        } finally { registrationLock.unlock(); }
    }

    /** Import the first CV1 database, then derive only missing legacy vectors. */
    @WorkerThread public void syncLegacyDataIfRequired(Context ignored, FaceMatchHelper helper) {
        registrationLock.lock();
        try {
            if (legacySynced) return;
            importPreviousFaceDatabase();
            for (StudentEntity student : database.studentDao().getAll()) {
                if (!FaceSimilarityCalculator.isValidEmbedding(student.embedding)) {
                    indexLegacyPhoto(student.studentId, "students", student.fullName, student.photoPath, helper);
                }
            }
            try (Cursor cursor = database.getOpenHelper().getReadableDatabase().query(
                    "SELECT admin_id,full_name,photo_path FROM admin")) {
                while (cursor.moveToNext()) {
                    String id = cursor.getString(0);
                    if (!FaceSimilarityCalculator.isValidEmbedding(getEmbedding(id, "admins"))) {
                        indexLegacyPhoto(id, "admins", cursor.getString(1), cursor.getString(2), helper);
                    }
                }
            }
            legacySynced = true;
        } finally { registrationLock.unlock(); }
    }

    private void importPreviousFaceDatabase() {
        SupportSQLiteDatabase db = database.getOpenHelper().getWritableDatabase();
        db.execSQL("CREATE TABLE IF NOT EXISTS cv1_import_state (id INTEGER NOT NULL PRIMARY KEY)");
        try (Cursor state = db.query("SELECT id FROM cv1_import_state WHERE id=1")) {
            if (state.moveToFirst()) return;
        }
        File oldFile = context.getDatabasePath("face_biometrics.db");
        database.runInTransaction(() -> {
            if (oldFile.exists()) {
                try (SQLiteDatabase old = SQLiteDatabase.openDatabase(oldFile.getPath(), null, SQLiteDatabase.OPEN_READONLY);
                     Cursor cursor = old.rawQuery("SELECT entity_id,user_type,full_name,photo_path,embedding_blob FROM face_embeddings", null)) {
                    while (cursor.moveToNext()) {
                        String id = cursor.getString(0), type = cursor.getString(1);
                        float[] vector = FaceEmbeddingConverter.toFloatArray(cursor.getBlob(4));
                        if (vector == null || (!"students".equals(type) && !"admins".equals(type))) continue;
                        boolean ownerExists;
                        try (Cursor owner = db.query("SELECT 1 FROM " + ("students".equals(type) ? "students WHERE student_id" : "admin WHERE admin_id")
                                + " = ?", new Object[]{id})) { ownerExists = owner.moveToFirst(); }
                        if (ownerExists && !FaceSimilarityCalculator.isValidEmbedding(getEmbedding(id, type))) {
                            saveFaceEmbedding(id, type, cursor.getString(2), cursor.getString(3), vector);
                        }
                    }
                }
            }
            db.execSQL("INSERT INTO cv1_import_state(id) VALUES(1)");
        });
    }

    private void indexLegacyPhoto(String id, String type, String name, String recordedPath, FaceMatchHelper helper) {
        File file = recordedPath == null ? null : new File(recordedPath);
        if (file == null || !file.isFile()) {
            File root = context.getExternalFilesDir(null);
            if (root == null) root = context.getFilesDir();
            file = new File(new File(root, type), "avatar_" + id + ".jpg");
            if (!file.isFile()) file = new File(new File(root, type), "face_" + id + ".jpg");
        }
        if (!file.isFile()) return; // Keep the student; enroll their face later if the photo is missing.
        Bitmap bitmap = null;
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(file.getPath(), bounds);
            bounds.inJustDecodeBounds = false;
            bounds.inSampleSize = 1;
            while (Math.max(bounds.outWidth, bounds.outHeight) / bounds.inSampleSize > 512) bounds.inSampleSize *= 2;
            bitmap = BitmapFactory.decodeFile(file.getPath(), bounds);
            if (bitmap == null) { Log.w(TAG, "Unreadable legacy face image for " + id); return; }
            float[] vector = helper.getFaceEmbedding(bitmap);
            if (!FaceSimilarityCalculator.isValidEmbedding(vector)) {
                throw new IllegalStateException("Không thể chuyển vector cũ: " + id);
            }
            saveFaceEmbedding(id, type, name, file.getPath(), vector);
        } finally { if (bitmap != null && !bitmap.isRecycled()) bitmap.recycle(); }
    }
}
