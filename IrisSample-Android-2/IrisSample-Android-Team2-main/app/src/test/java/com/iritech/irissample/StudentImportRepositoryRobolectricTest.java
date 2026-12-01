package com.iritech.irissample;

import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceRepository;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StudentImportRepositoryRobolectricTest {
    @Before public void setUp() {
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @After public void tearDown() {
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void duplicateImportKeepsOriginalStudentAndPersistsValidRecord() throws Exception {
        ExecutorService worker = Executors.newSingleThreadExecutor();
        try {
            worker.submit(() -> {
                FaceRepository repo = FaceRepository.getInstance(RuntimeEnvironment.getApplication());
                StudentEntity first = new StudentEntity("QA_S1", "Tên ban đầu", "a@example.invalid", "0912345678", null, "", null);
                StudentEntity duplicate = new StudentEntity("QA_S1", "Tên mới", "b@example.invalid", "0912345679", null, "", null);
                assertTrue(repo.insertStudentWithoutFace(first));
                assertFalse(repo.insertStudentWithoutFace(duplicate));
                repo.saveStudent(duplicate, null, false, false);
                StudentEntity stored = repo.students().getById("QA_S1");
                assertEquals("Tên ban đầu", stored.fullName);
                assertEquals("a@example.invalid", stored.email);
                return null;
            }).get();
        } finally { worker.shutdown(); }
    }
}
