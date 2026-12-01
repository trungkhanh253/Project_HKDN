package com.iritech.irissample;

import android.content.ContentValues;
import android.content.Context;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.StudentRepository;
import com.iritech.irissample.database.face.FaceDatabase;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.util.concurrent.*;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class CheckinPersistenceRobolectricTest {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private Context context;
    @Before public void setup() {
        context = RuntimeEnvironment.getApplication();
        FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    @After public void cleanup() {
        worker.shutdownNow(); FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    private void background(Runnable action) throws Exception { worker.submit(action).get(60, TimeUnit.SECONDS); }
    private StudentEntity input(String password) { return new StudentEntity("S1", "Student", "a@example.com", "0912345678", null, password, null); }
    @Test public void repeatedSaveAndEnrollmentDoNotMultiplyStudentRows() throws Exception {
        background(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            db.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('QA','QA')");
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            repo.saveWithPassword(input("123456"), "QA", false, false);
            String originalUuid = repo.getById("S1").uuid;
            repo.saveWithPassword(input("123456"), "QA", false, false);
            repo.enrollExisting("S1", "QA");
            repo.enrollExisting("S1", "QA");
            assertNotNull(repo.getById("S1"));
            assertEquals(originalUuid, repo.getById("S1").uuid);
            try (android.database.Cursor c = db.getReadableDatabase().rawQuery(
                    "SELECT (SELECT COUNT(*) FROM students),(SELECT COUNT(*) FROM enrollments)", null)) {
                assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0)); assertEquals(1, c.getInt(1));
            }
        });
    }

    @Test public void createBlankEditChangeResaveAndHashShapedPassword() throws Exception {
        background(() -> {
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            repo.saveWithPassword(input("123456"), null, false, false);
            StudentEntity old = repo.getById("S1"); String hash = old.checkinPassword;
            assertNotEquals("123456", hash); assertTrue(CheckinCredential.verify("123456", hash));
            repo.save(old, null, true, false); assertEquals(hash, repo.getById("S1").checkinPassword);
            repo.saveWithPassword(input(""), null, true, false); assertEquals(hash, repo.getById("S1").checkinPassword);
            repo.saveWithPassword(input("654321"), null, true, false);
            assertFalse(CheckinCredential.verify("123456", repo.getById("S1").checkinPassword));
            assertTrue(CheckinCredential.verify("654321", repo.getById("S1").checkinPassword));
            repo.saveWithPassword(input(hash), null, true, false);
            assertNotEquals(hash, repo.getById("S1").checkinPassword);
            assertTrue(CheckinCredential.verify(hash, repo.getById("S1").checkinPassword));
        });
    }
    @Test public void legacyWrongDoesNotWriteCorrectUpgradesAndMalformedFailsClosed() throws Exception {
        background(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            ContentValues row = new ContentValues(); row.put("student_id", "S1"); row.put("full_name", "Student"); row.put("checkin_password", "123456");
            db.getWritableDatabase().insertOrThrow("students", null, row);
            assertNull(db.verifyCheckinPassword("S1", "wrong"));
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            assertEquals("123456", repo.getById("S1").checkinPassword);
            assertEquals("Student", db.verifyCheckinPassword("S1", "123456"));
            String hash = repo.getById("S1").checkinPassword;
            assertTrue(CheckinCredential.encoded(hash));
            assertEquals("Student", db.verifyCheckinPassword("S1", "123456"));
            assertEquals(hash, repo.getById("S1").checkinPassword);
            row.clear(); row.put("checkin_password", "$checkin$broken");
            db.getWritableDatabase().update("students", row, "student_id=?", new String[]{"S1"});
            assertNull(db.verifyCheckinPassword("S1", "$checkin$broken"));
        });
    }
    @Test public void validationRejectsBeforeInsertAndKeepsExistingBiometrics() throws Exception {
        background(() -> {
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            StudentEntity invalid = input("123456"); invalid.email = "test@";
            assertThrows(IllegalArgumentException.class, () -> repo.saveWithPassword(invalid, null, false, false));
            assertNull(repo.getById("S1")); invalid.email = "a@example.com"; invalid.phone = "123";
            assertThrows(IllegalArgumentException.class, () -> repo.saveWithPassword(invalid, null, false, false));
            StudentEntity first = input("123456"); first.photoPath = "original.jpg"; first.embedding = new float[]{1, 2, 3};
            repo.saveWithPassword(first, null, false, true);
            StudentEntity before = repo.getById("S1");
            repo.saveWithPassword(input(""), null, true, false);
            StudentEntity after = repo.getById("S1");
            assertEquals(before.uuid, after.uuid); assertEquals(before.photoPath, after.photoPath);
            assertArrayEquals(before.embedding, after.embedding, 0); assertEquals(before.checkinPassword, after.checkinPassword);
        });
    }
    @Test public void mainThreadCannotRunKdfVerification() {
        assertThrows(IllegalStateException.class, () -> DatabaseHelper.getInstance(context).verifyCheckinPassword("S1", "123456"));
    }
    @Test public void concurrentResetWinsOverLegacyUpgrade() throws Exception {
        background(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            ContentValues row = new ContentValues(); row.put("student_id", "S1"); row.put("full_name", "Student"); row.put("checkin_password", "123456");
            db.getWritableDatabase().insertOrThrow("students", null, row);
            String reset = CheckinCredential.hash("654321");
            // Deterministically interleave a reset just before the legacy compare-and-set commits.
            db.getWritableDatabase().execSQL("CREATE TRIGGER qa_concurrent_reset BEFORE UPDATE OF checkin_password ON students "
                    + "WHEN OLD.checkin_password='123456' BEGIN UPDATE students SET checkin_password='" + reset + "' WHERE student_id=OLD.student_id; SELECT RAISE(IGNORE); END");
            assertNull(db.verifyCheckinPassword("S1", "123456"));
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            assertEquals(reset, repo.getById("S1").checkinPassword);
            assertEquals("Student", db.verifyCheckinPassword("S1", "654321"));
        });
    }
    @Test public void staleEncodedEntityCannotBeDoubleHashedAfterPasswordReset() throws Exception {
        background(() -> {
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            repo.saveWithPassword(input("123456"), null, false, false);
            StudentEntity stale = repo.getById("S1");
            repo.saveWithPassword(input("654321"), null, true, false);
            assertThrows(IllegalStateException.class, () -> repo.save(stale, null, true, false));
            assertTrue(CheckinCredential.verify("654321", repo.getById("S1").checkinPassword));
        });
    }
}
