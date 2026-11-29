package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.StudentRepository;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceRepository;
import java.io.BufferedReader;
import java.io.StringReader;
import org.junit.*;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

/** Uses only Cv1TestContext's private QA database, never the app's attendance.db. */
@RunWith(AndroidJUnit4.class)
public class StudentNameNormalizationDeviceTest {
    private Context context;
    @Before public void setup() {
        context = new Cv1TestContext(InstrumentationRegistry.getInstrumentation().getTargetContext());
        assertTrue(context.getDatabasePath("attendance.db").getPath().contains("cv1-instrumentation"));
        FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    @After public void cleanup() {
        FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
    }
    @Test public void parsedColumnsPersistWithNormalizedNamesAndSeparateIds() throws Exception {
        StudentCsvParser.Result parsed = StudentCsvParser.parse(new BufferedReader(new StringReader(
                "student_id,full_name,phone,email\n"
                + "SV300,\"Nguyễn, Văn An\",0912345678,an@gmail.com\n"
                + "BAD,Nguyễn, Văn An,0912345678,an@gmail.com\n"
                + "SV301,\"Trần; Thị Bình\",0912345679,binh@gmail.com\n"
                + "SV302,Nguyễn; Văn An,0912345680,other@gmail.com\n")));
        FaceRepository repo = FaceRepository.getInstance(context);
        StudentImport.Result result = StudentImport.save(parsed, repo, null, () -> true);
        assertEquals(3, result.added); assertEquals(1, result.failed);
        assertTrue(result.errors.get(0).startsWith("Dòng 3:"));
        StudentEntity first = repo.students().getById("SV300");
        assertEquals("Nguyễn Văn An", first.fullName); assertEquals("0912345678", first.phone);
        assertEquals("an@gmail.com", first.email);
        assertEquals("Trần Thị Bình", repo.students().getById("SV301").fullName);
        assertEquals(first.fullName, repo.students().getById("SV302").fullName);
        assertNotEquals(first.uuid, repo.students().getById("SV302").uuid);
        assertNull(repo.students().getById("BAD"));
    }
    @Test public void metadataEditPreservesHashVectorAndEnrollmentAndRejectsEmptyName() {
        DatabaseHelper db = DatabaseHelper.getInstance(context);
        db.getWritableDatabase().execSQL("INSERT INTO subjects(subject_id,subject_name) VALUES('M1','Math')");
        StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
        StudentEntity input = new StudentEntity("S1", "Nguyễn, Văn An", "an@gmail.com", "0912345678", "avatar.jpg", "123456", new float[]{1, 2, 3});
        repo.saveWithPassword(input, "M1", false, true);
        StudentEntity before = repo.getById("S1");
        StudentEntity edit = new StudentEntity("S1", "Phạm, Văn; Nam", before.email, before.phone, null, "", null);
        repo.saveWithPassword(edit, null, true, false);
        StudentEntity after = repo.getById("S1");
        assertEquals("Phạm Văn Nam", after.fullName); assertEquals(before.checkinPassword, after.checkinPassword);
        assertEquals("Phạm Văn Nam", db.verifyCheckinPassword("S1", "123456"));
        assertEquals(before.uuid, after.uuid); assertEquals(before.photoPath, after.photoPath);
        assertArrayEquals(before.embedding, after.embedding, 0);
        try (Cursor enrollment = db.getReadableDatabase().rawQuery("SELECT COUNT(*) FROM enrollments WHERE student_id='S1' AND subject_id='M1'", null)) {
            assertTrue(enrollment.moveToFirst()); assertEquals(1, enrollment.getInt(0));
        }
        edit.fullName = ",; \u00a0";
        assertThrows(IllegalArgumentException.class, () -> repo.saveWithPassword(edit, null, true, false));
        assertEquals("Phạm Văn Nam", repo.getById("S1").fullName);
    }
}
