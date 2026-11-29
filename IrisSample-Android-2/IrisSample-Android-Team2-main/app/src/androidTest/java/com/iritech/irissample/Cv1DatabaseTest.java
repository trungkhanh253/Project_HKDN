package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.database.*;
import com.iritech.irissample.database.face.*;
import org.junit.*;
import org.junit.runner.RunWith;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.*;
import static org.junit.Assert.*;

/** Uses a dedicated cache directory, never the user's attendance database. */
@RunWith(AndroidJUnit4.class)
public class Cv1DatabaseTest {
    private Context context;
    private FaceRepository repo;
    private float[] vector(int axis) { float[] v = new float[192]; v[axis] = 1f; return v; }
    private StudentEntity student(String id, int axis) {
        return new StudentEntity(id, "Student " + id, "student@example.test", "0123456789",
                "/no/photo.jpg", "123456", vector(axis));
    }
    @Before public void setup() {
        context = new Cv1TestContext(InstrumentationRegistry.getInstrumentation().getTargetContext());
        assertTrue(context.getDatabasePath("attendance.db").getPath().contains("cv1-instrumentation"));
        FaceDatabase.closeInstance();
        context.deleteDatabase("attendance.db");
        context.deleteDatabase("face_biometrics.db");
        repo = FaceRepository.getInstance(context);
    }
    @After public void cleanup() {
        FaceDatabase.closeInstance();
        context.deleteDatabase("attendance.db");
        context.deleteDatabase("face_biometrics.db");
    }
    @Test public void studentAndVectorShareOneRowAndLegacyReadersSeeThem() {
        assertFalse(repo.saveStudent(student("S1", 0), null, false, true).isDuplicate());
        StudentEntity saved = repo.students().getById("S1");
        assertArrayEquals(vector(0), saved.embedding, 0);
        try (DatabaseHelper legacy = new DatabaseHelper(context);
             Cursor c = legacy.getReadableDatabase().rawQuery("SELECT full_name,length(embedding) FROM students WHERE student_id='S1'", null)) {
            assertTrue(c.moveToFirst()); assertEquals("Student S1", c.getString(0)); assertEquals(768, c.getInt(1));
        }
        assertTrue(repo.checkDuplicateFace(vector(0), "students", null).isDuplicate());
    }
    @Test public void editingMetadataPreservesFaceAndPhoto() {
        repo.saveStudent(student("S1", 0), null, false, true);
        StudentEntity edit = student("S1", 1); edit.fullName = "Renamed"; edit.photoPath = null; edit.embedding = null;
        repo.saveStudent(edit, null, true, false);
        assertEquals("Renamed", repo.students().getById("S1").fullName);
        assertEquals("/no/photo.jpg", repo.students().getById("S1").photoPath);
        assertArrayEquals(vector(0), repo.getEmbedding("S1", "students"), 0);
    }
    @Test public void photoIsKeptOnRollbackAndRemovedOnlyAfterSuccessfulReplacement() throws Exception {
        java.io.File oldPhoto = java.io.File.createTempFile("avatar_", ".jpg", FacePhotoFiles.directory(context, "students"));
        java.io.File newPhoto = java.io.File.createTempFile("avatar_", ".jpg", FacePhotoFiles.directory(context, "students"));
        StudentEntity old = student("S1", 0); old.photoPath = oldPhoto.getPath();
        repo.saveStudent(old, null, false, true);
        StudentEntity replacement = student("S1", 0); replacement.photoPath = newPhoto.getPath();
        assertThrows(RuntimeException.class, () -> repo.saveStudent(replacement, "missing", false, true));
        assertTrue(oldPhoto.exists());
        assertEquals(oldPhoto.getPath(), repo.students().getById("S1").photoPath);
        repo.saveStudent(replacement, null, true, true);
        assertFalse(oldPhoto.exists()); assertTrue(newPhoto.exists());
        newPhoto.delete();
    }
    @Test public void adminProfileAndVectorCommitTogetherAndRejectDuplicates() {
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            helper.getWritableDatabase().execSQL("INSERT INTO admin(admin_id,email,password,full_name) VALUES('A1','one@example.test','hash','One')");
            helper.getWritableDatabase().execSQL("INSERT INTO admin(admin_id,email,password,full_name) VALUES('A2','two@example.test','hash','Two')");
            repo.saveFaceEmbedding("A1", "admins", "One", null, vector(0));
            assertTrue(repo.updateAdmin("two@example.test", "two@example.test", null,
                    "Changed", null, null, null, null, null, vector(0)).isDuplicate());
            assertNull(repo.getEmbedding("A2", "admins"));
            assertThrows(RuntimeException.class, () -> repo.updateAdmin("two@example.test", "one@example.test", null,
                    "Changed", null, null, null, null, null, vector(1)));
            assertNull(repo.getEmbedding("A2", "admins"));
            assertFalse(repo.updateAdmin("two@example.test", "new@example.test", "NewPassword",
                    "Changed", null, null, null, null, null, vector(1)).isDuplicate());
            assertTrue(helper.verifyAdminPassword("new@example.test", "NewPassword"));
            assertTrue(helper.hasFaceEmbedding("A2", "admins"));
        }
    }
    @Test public void duplicateIsRejectedBeforeAnyStudentIsWritten() {
        repo.saveStudent(student("S1", 0), null, false, true);
        assertTrue(repo.saveStudent(student("S2", 0), null, false, true).isDuplicate());
        assertNull(repo.students().getById("S2"));
    }
    @Test public void invalidEmbeddingCannotRegister() {
        StudentEntity invalid = student("bad", 0); invalid.embedding = new float[192];
        assertThrows(IllegalArgumentException.class, () -> repo.saveStudent(invalid, null, false, true));
        assertNull(repo.students().getById("bad"));
    }
    @Test public void newEmbeddingCannotBypassDuplicateCheckViaMetadataFlag() {
        repo.saveStudent(student("S1", 0), null, false, true);
        assertTrue(repo.saveStudent(student("S2", 0), null, false, false).isDuplicate());
        assertNull(repo.students().getById("S2"));
    }
    @Test public void encryptedBackupRestoreKeepsVectorsAndRollsBackBadPassword() {
        repo.saveStudent(student("S1", 0), null, false, true);
        BackupRestoreHelper backup = new BackupRestoreHelper(context);
        java.io.File file = backup.backupDatabase("test-password");
        assertNotNull(file);
        assertFalse(backup.restoreDatabase(file, "wrong-password"));
        repo = FaceRepository.getInstance(context);
        assertNotNull(repo.students().getById("S1"));
        try (DatabaseHelper helper = new DatabaseHelper(context)) { helper.deleteStudent("S1"); }
        assertTrue(backup.restoreDatabase(file, "test-password"));
        repo = FaceRepository.getInstance(context);
        assertArrayEquals(vector(0), repo.getEmbedding("S1", "students"), 0);
        file.delete();
    }
    @Test public void enrollmentFailureRollsBackStudentAndEmbedding() {
        assertThrows(RuntimeException.class, () -> repo.saveStudent(student("S1", 0), "missing_subject", false, true));
        assertNull(repo.students().getById("S1"));
    }
    @Test public void existingEnrollmentStatusIsNotReplaced() {
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            helper.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('M1','Math')");
        }
        repo.saveStudent(student("S1", 0), "M1", false, true);
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            helper.getWritableDatabase().execSQL("UPDATE enrollments SET enrollment_status='Enrolled' WHERE student_id='S1'");
        }
        repo.saveStudent(student("S1", 1), "M1", false, false);
        try (DatabaseHelper helper = new DatabaseHelper(context);
             Cursor c = helper.getReadableDatabase().rawQuery("SELECT enrollment_status FROM enrollments", null)) {
            assertTrue(c.moveToFirst()); assertEquals("Enrolled", c.getString(0));
        }
    }
    @Test public void concurrentProductionRegistrationsSaveExactlyOne() throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(8);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Boolean>> results = new ArrayList<>();
        try {
            for (int i = 0; i < 8; i++) {
                final String id = "S" + i;
                results.add(pool.submit(() -> { start.await(); return repo.saveStudent(student(id, 0), null, false, true).isDuplicate(); }));
            }
            start.countDown();
            int duplicates = 0;
            for (Future<Boolean> result : results) if (result.get(30, TimeUnit.SECONDS)) duplicates++;
            assertEquals(7, duplicates);
            assertEquals(1, FaceDatabase.getInstance(context).studentDao().getAll().size());
        } finally { pool.shutdownNow(); }
    }
    @Test public void deleteStudentRemovesVectorButUnenrollDoesNot() {
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            helper.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('M1','Math')");
        }
        repo.saveStudent(student("S1", 0), "M1", false, true);
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            assertTrue(helper.unenrollStudentFromSubject("S1", "M1"));
            assertTrue(repo.checkDuplicateFace(vector(0), "students", null).isDuplicate());
            assertTrue(helper.deleteStudent("S1"));
        }
        assertFalse(repo.checkDuplicateFace(vector(0), "students", null).isDuplicate());
    }
    @Test public void equalAdminAndStudentIdsRemainIndependentAndAdminDeleteCleansVector() {
        repo.saveStudent(student("same", 0), null, false, true);
        try (DatabaseHelper helper = new DatabaseHelper(context)) {
            helper.getWritableDatabase().execSQL("INSERT INTO admin(admin_id,email,password,full_name) VALUES('same','a@example.test','hash','Admin')");
            repo.saveFaceEmbedding("same", "admins", "Admin", null, vector(1));
            assertArrayEquals(vector(0), repo.getEmbedding("same", "students"), 0);
            assertArrayEquals(vector(1), repo.getEmbedding("same", "admins"), 0);
            assertTrue(helper.deleteAdmin("same"));
        }
        assertNull(repo.getEmbedding("same", "admins"));
        assertNotNull(repo.getEmbedding("same", "students"));
    }
    private void makeVersion20(boolean invalidId) {
        FaceDatabase.closeInstance();
        try (DatabaseHelper bootstrap = new DatabaseHelper(context)) { bootstrap.getWritableDatabase(); }
        try (SQLiteDatabase old = SQLiteDatabase.openDatabase(context.getDatabasePath("attendance.db").getPath(), null, SQLiteDatabase.OPEN_READWRITE)) {
            old.execSQL("DROP TABLE students");
            old.execSQL("CREATE TABLE students(student_id TEXT PRIMARY KEY,full_name TEXT,email TEXT,phone TEXT,photo_path TEXT,checkin_password TEXT)");
            old.execSQL("INSERT INTO students VALUES(?, 'Legacy Name','legacy@example.test','0123',NULL,'pwd')", new Object[]{invalidId ? null : "legacy"});
            old.execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('M1','Math')");
            if (!invalidId) {
                old.execSQL("INSERT INTO enrollments(student_id,subject_id,enrollment_status) VALUES('legacy','M1','Enrolled')");
                old.execSQL("INSERT INTO checkin_history(student_id,subject_id,checkin_date) VALUES('legacy','M1','06/11/2026')");
            }
            old.execSQL("DROP TABLE face_embeddings");
            old.execSQL("DROP TABLE IF EXISTS room_master_table");
            old.setVersion(20);
        }
    }
    @Test public void migration20To21PreservesStudentsEnrollmentsAndHistory() {
        makeVersion20(false);
        repo = FaceRepository.getInstance(context);
        assertEquals("Legacy Name", repo.students().getById("legacy").fullName);
        assertTrue(repo.saveFaceEmbedding("legacy", "students", "Legacy Name", null, vector(0)));
        try (DatabaseHelper helper = new DatabaseHelper(context);
             Cursor c = helper.getReadableDatabase().rawQuery("SELECT (SELECT COUNT(*) FROM enrollments),(SELECT COUNT(*) FROM checkin_history)", null)) {
            assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0)); assertEquals(1, c.getInt(1));
        }
    }
    @Test public void migration21To24KeepsRoomStudentsAndPendingSync() {
        repo.saveStudent(student("legacy", 0), null, false, true);
        FaceDatabase.closeInstance();
        try (SQLiteDatabase old = SQLiteDatabase.openDatabase(
                context.getDatabasePath("attendance.db").getPath(), null, SQLiteDatabase.OPEN_READWRITE)) {
            old.execSQL("DROP TABLE students");
            old.execSQL("CREATE TABLE students(student_id TEXT NOT NULL PRIMARY KEY,full_name TEXT,email TEXT,phone TEXT,photo_path TEXT,checkin_password TEXT,embedding BLOB)");
            old.execSQL("INSERT INTO students(student_id,full_name,email,embedding) VALUES('legacy','Old Name','old@example.test',?)",
                    new Object[]{FaceEmbeddingConverter.fromFloatArray(vector(0))});
            old.execSQL("DELETE FROM sync_outbox");
            old.execSQL("INSERT OR REPLACE INTO room_master_table(id,identity_hash) VALUES(42,'d1d013bf2b71bb3d8ca3f5884b0f63a3')");
            old.setVersion(21);
        }
        repo = FaceRepository.getInstance(context);
        assertEquals("Old Name", repo.students().getById("legacy").fullName);
        assertArrayEquals(vector(0), repo.getEmbedding("legacy", "students"), 0);
        try (DatabaseHelper helper = new DatabaseHelper(context);
             Cursor c = helper.getReadableDatabase().rawQuery("SELECT uuid FROM students WHERE student_id='legacy'", null)) {
            assertTrue(c.moveToFirst()); assertNotNull(c.getString(0));
            helper.enqueueAllForSync();
            try (Cursor queued = helper.getReadableDatabase().rawQuery(
                    "SELECT COUNT(*) FROM sync_outbox WHERE table_name='students'", null)) {
                assertTrue(queued.moveToFirst()); assertEquals(1, queued.getInt(0));
            }
        }
    }
    @Test public void failedMigrationRollsBackAndPreservesOriginalDatabase() {
        makeVersion20(true);
        assertThrows(RuntimeException.class, () -> FaceDatabase.getInstance(context));
        try (SQLiteDatabase old = SQLiteDatabase.openDatabase(context.getDatabasePath("attendance.db").getPath(), null, SQLiteDatabase.OPEN_READONLY);
             Cursor c = old.rawQuery("SELECT COUNT(*) FROM students", null)) {
            assertEquals(20, old.getVersion()); assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0));
        }
    }
    @Test public void importPreviousCv1DatabaseDoesNotNeedJpgAndDoesNotResurrectDeletedOwner() {
        StudentEntity legacyStudent = student("legacy", 0);
        legacyStudent.embedding = null;
        repo.saveStudent(legacyStudent, null, false, false);
        try (SQLiteDatabase old = SQLiteDatabase.openOrCreateDatabase(context.getDatabasePath("face_biometrics.db"), null)) {
            old.execSQL("CREATE TABLE face_embeddings(entity_id TEXT PRIMARY KEY,user_type TEXT,full_name TEXT,photo_path TEXT,embedding_blob BLOB)");
            byte[] bytes = FaceEmbeddingConverter.fromFloatArray(vector(0));
            old.execSQL("INSERT INTO face_embeddings VALUES('legacy','students','Legacy', '/gone.jpg', ?)", new Object[]{bytes});
            old.execSQL("INSERT INTO face_embeddings VALUES('deleted','students','Deleted', '/gone.jpg', ?)", new Object[]{bytes});
        }
        repo.syncLegacyDataIfRequired(context, null);
        assertArrayEquals(vector(0), repo.getEmbedding("legacy", "students"), 0);
        assertNull(repo.getEmbedding("deleted", "students"));
    }
}
