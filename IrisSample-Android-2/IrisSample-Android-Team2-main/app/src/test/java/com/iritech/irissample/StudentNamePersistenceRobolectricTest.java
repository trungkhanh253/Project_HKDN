package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.StudentRepository;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceRepository;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.io.BufferedReader;
import java.io.StringReader;
import java.util.concurrent.*;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StudentNamePersistenceRobolectricTest {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private Context context;
    @Before public void setup() {
        context = RuntimeEnvironment.getApplication();
        FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    @After public void cleanup() {
        worker.shutdownNow(); FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    private StudentEntity student(String id, String name, String password) {
        return new StudentEntity(id, name, "an@gmail.com", "0912345678", null, password, null);
    }
    @Test public void tc01And08ManualCreateAndEditPreserveCredentialBiometricsAndEnrollment() throws Exception {
        worker.submit(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            db.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('M1','Math')");
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            StudentEntity original = student("S1", "Nguyễn, Văn An", "123456");
            original.photoPath = "original.jpg"; original.embedding = new float[]{1, 2, 3};
            repo.saveWithPassword(original, "M1", false, true);
            StudentEntity before = repo.getById("S1");
            assertEquals("Nguyễn Văn An", before.fullName);
            db.getWritableDatabase().execSQL("UPDATE enrollments SET enrollment_status='Enrolled' WHERE student_id='S1' AND subject_id='M1'");
            repo.saveWithPassword(student("S1", "Phạm, Văn; Nam", ""), "M1", true, false);
            StudentEntity after = repo.getById("S1");
            assertEquals("Phạm Văn Nam", after.fullName);
            assertEquals(before.studentId, after.studentId); assertEquals(before.email, after.email);
            assertEquals(before.phone, after.phone); assertEquals(before.checkinPassword, after.checkinPassword);
            assertTrue(CheckinCredential.verify("123456", after.checkinPassword));
            assertEquals(before.uuid, after.uuid); assertEquals(before.photoPath, after.photoPath);
            assertArrayEquals(before.embedding, after.embedding, 0);
            try (Cursor enrollment = db.getReadableDatabase().rawQuery("SELECT student_id,subject_id,enrollment_status FROM enrollments", null)) {
                assertEquals(1, enrollment.getCount()); assertTrue(enrollment.moveToFirst());
                assertEquals("S1", enrollment.getString(0)); assertEquals("M1", enrollment.getString(1));
                assertEquals("Enrolled", enrollment.getString(2));
            }
            // Resaving a Room entity is still idempotent and never rehashes its credential.
            repo.save(after, null, true, false);
            assertEquals(after.checkinPassword, repo.getById("S1").checkinPassword);
            return null;
        }).get(60, TimeUnit.SECONDS);
    }
    @Test public void emptyNormalizedNameRejectsInsertAndEditWithoutChangingRows() throws Exception {
        worker.submit(() -> {
            StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
            assertThrows(IllegalArgumentException.class, () -> repo.saveWithPassword(student("S1", ",; \u00a0", "123456"), null, false, false));
            assertNull(repo.getById("S1"));
            repo.saveWithPassword(student("S1", "Valid", ""), null, false, false);
            assertThrows(IllegalArgumentException.class, () -> repo.saveWithPassword(student("S1", ";,,", ""), null, true, false));
            assertEquals("Valid", repo.getById("S1").fullName);
            return null;
        }).get(30, TimeUnit.SECONDS);
    }
    @Test public void tc10SameNormalizedNameKeepsSeparateIdsAndDuplicateIdNeverOverwrites() throws Exception {
        worker.submit(() -> {
            try {
                FaceRepository repo = FaceRepository.getInstance(context);
                StudentCsvParser.Result parsed = StudentCsvParser.parse(new BufferedReader(new StringReader(
                        "student_id,full_name,phone,email\n"
                        + "S1,\"Nguyễn, Văn An\",0912345678,an@gmail.com\n"
                        + "S2,Nguyễn; Văn An,0912345679,other@gmail.com\n")));
                StudentImport.Result imported = StudentImport.save(parsed, repo, null, () -> true);
                assertEquals(2, imported.added); assertEquals(0, imported.failed);
                assertEquals("Nguyễn Văn An", repo.students().getById("S1").fullName);
                assertEquals("Nguyễn Văn An", repo.students().getById("S2").fullName);
                assertNotEquals(repo.students().getById("S1").uuid, repo.students().getById("S2").uuid);
                assertFalse(repo.insertStudentWithoutFace(student("S1", "Changed; Name", "")));
                assertEquals("Nguyễn Văn An", repo.students().getById("S1").fullName);
                return null;
            } catch (java.io.IOException impossible) { throw new AssertionError(impossible); }
        }).get(30, TimeUnit.SECONDS);
    }
    @Test public void readingOrImportingAnExistingIdDoesNotNormalizeLegacyRows() throws Exception {
        worker.submit(() -> {
            DatabaseHelper db = DatabaseHelper.getInstance(context);
            db.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name) VALUES('OLD','Nguyễn,  Văn; An')");
            FaceRepository repo = FaceRepository.getInstance(context);
            assertEquals("Nguyễn,  Văn; An", repo.students().getById("OLD").fullName);
            assertFalse(repo.insertStudentWithoutFace(student("OLD", "Different", "")));
            repo.insertStudentWithoutFace(student("NEW", "Trần; Thị Bình", ""));
            assertEquals("Nguyễn,  Văn; An", repo.students().getById("OLD").fullName);
            assertEquals("Trần Thị Bình", repo.students().getById("NEW").fullName);
            return null;
        }).get(30, TimeUnit.SECONDS);
    }
}
