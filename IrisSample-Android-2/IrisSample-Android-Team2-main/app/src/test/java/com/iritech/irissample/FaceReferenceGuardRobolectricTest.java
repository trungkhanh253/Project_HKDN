package com.iritech.irissample;

import android.content.ContentValues;
import android.content.Context;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import java.io.File;
import java.io.FileOutputStream;
import java.util.Arrays;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class FaceReferenceGuardRobolectricTest {
    private Context context;
    private DatabaseHelper db;

    @Before public void setUp() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        db = DatabaseHelper.getInstance(context);
    }

    @After public void tearDown() {
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
    }

    @Test public void studentWithoutPhotoOrEmbeddingHasNoReferenceFace() {
        insertStudent("QA_NO_FACE", null);

        assertFalse(FaceReferenceGuard.hasReferenceFace(context, db, "QA_NO_FACE"));
    }

    @Test public void validEmbeddingIsAcceptedAsReferenceFace() {
        insertStudent("QA_EMBEDDED", vector());

        assertTrue(FaceReferenceGuard.hasReferenceFace(context, db, "QA_EMBEDDED"));
    }

    @Test public void corruptEmbeddingWithoutPhotoIsRejected() {
        ContentValues values = new ContentValues();
        values.put(DatabaseHelper.COL_STUDENT_ID, "QA_CORRUPT");
        values.put(DatabaseHelper.COL_FULL_NAME, "QA Corrupt");
        values.put(DatabaseHelper.COL_FACE_EMBEDDING, new byte[]{1, 2, 3});
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, values);

        assertFalse(FaceReferenceGuard.hasReferenceFace(context, db, "QA_CORRUPT"));
    }

    @Test public void legacyAvatarFileIsAcceptedAsReferenceFace() throws Exception {
        insertStudent("QA_LEGACY", null);
        File dir = new File(context.getExternalFilesDir(null), FaceCaptureActivity.FOLDER_STUDENTS);
        assertTrue(dir.exists() || dir.mkdirs());
        try (FileOutputStream out = new FileOutputStream(new File(dir, "avatar_QA_LEGACY.jpg"))) {
            out.write(new byte[]{1, 2, 3});
        }

        assertTrue(FaceReferenceGuard.hasReferenceFace(context, db, "QA_LEGACY"));
    }

    private void insertStudent(String studentId, float[] embedding) {
        ContentValues values = new ContentValues();
        values.put(DatabaseHelper.COL_STUDENT_ID, studentId);
        values.put(DatabaseHelper.COL_FULL_NAME, "QA " + studentId);
        values.put(DatabaseHelper.COL_CHECKIN_PASSWORD, "1234");
        if (embedding != null) {
            values.put(DatabaseHelper.COL_FACE_EMBEDDING,
                    FaceEmbeddingConverter.fromFloatArray(embedding));
        }
        db.getWritableDatabase().insertOrThrow(DatabaseHelper.TABLE_STUDENTS, null, values);
    }

    private static float[] vector() {
        float[] values = new float[FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE];
        Arrays.fill(values, 0.1f);
        values[0] = 0.5f;
        return values;
    }
}
