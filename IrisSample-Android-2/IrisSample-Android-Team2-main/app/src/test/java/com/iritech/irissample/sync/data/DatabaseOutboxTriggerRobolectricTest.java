package com.iritech.irissample.sync.data;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteConstraintException;
import android.database.sqlite.SQLiteDatabase;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.FaceReferenceGuard;
import com.iritech.irissample.database.face.FaceDatabase;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import com.iritech.irissample.database.face.FaceRepository;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;
import com.iritech.irissample.sync.api.SyncApiService;
import com.iritech.irissample.sync.model.SyncChange;
import com.iritech.irissample.sync.model.SyncPullResponse;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.ResponseBody;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import static org.junit.Assert.*;

/**
 * Unit test chạy trên Robolectric kiểm thử Outbox, Trigger, và cờ chặn (Trigger Suppression).
 * Đáp ứng Task 9 và Task 11 trong Kế hoạch tích hợp.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class DatabaseOutboxTriggerRobolectricTest {

    private Context context;
    private DatabaseHelper dbHelper;
    private SQLiteDatabase db;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        dbHelper = DatabaseHelper.getInstance(context);
        db = dbHelper.getWritableDatabase();
    }

    @After
    public void tearDown() {
        FaceDatabase.closeInstance();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
    }

    @Test public void subjectPullHandlesInstructorNotPresentInLocalPage() {
        JsonObject subject = new JsonObject();
        subject.addProperty("subject_id", "MISSING_INSTRUCTOR");
        subject.addProperty("subject_name", "Missing instructor");
        subject.addProperty("instructor_id", "NOT_LOCAL");
        SyncChange change = new SyncChange("subject-page", "subject-page", "subjects", "INSERT", subject, 1000L);
        change.setSeq(1L);
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(Collections.singletonList(change), 1L);
            assertEquals(1L, repo.getLastSeq());
            assertEquals(0, count("SELECT COUNT(*) FROM subjects WHERE subject_id='MISSING_INSTRUCTOR'"));
            assertEquals(1, count("SELECT COUNT(*) FROM sync_deferred"));
            repo.applyPulledChanges(Collections.emptyList(), 1L);
            assertEquals(1, count("SELECT COUNT(*) FROM sync_deferred"));
            JsonObject admin = new JsonObject();
            admin.addProperty("admin_id", "NOT_LOCAL");
            admin.addProperty("email", "instructor@example.invalid");
            admin.addProperty("full_name", "Instructor");
            admin.addProperty("role", "ADMIN");
            SyncChange parent = new SyncChange("instructor-page", "instructor-page", "admin", "INSERT", admin, 1000L);
            parent.setSeq(2L);
            repo.applyPulledChanges(Collections.singletonList(parent), 2L);
            repo.applyPulledChanges(Collections.emptyList(), 2L);
        }
        assertEquals(1, count("SELECT COUNT(*) FROM subjects WHERE subject_id='MISSING_INSTRUCTOR' AND instructor_id='NOT_LOCAL'"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_deferred"));
    }

    private long count(String sql) {
        try (Cursor c = db.rawQuery(sql, null)) {
            assertTrue(c.moveToFirst());
            return c.getLong(0);
        }
    }

    @Test
    public void adminPasswordIsSentOnlyWhenCreatedOrChanged() {
        db.execSQL("INSERT INTO admin(admin_id,email,password,full_name,role,uuid) "
                + "VALUES('ADM_TEST','admin@example.com','initial-secret','Admin','ADMIN','admin-uuid')");
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            SyncChange created = repo.getPendingChanges(10).get(0);
            assertTrue(created.getPayload().get("password").getAsString().startsWith("pbkdf2_sha256$"));
            repo.markSynced(Collections.singletonList(created.getChangeId()));
            db.execSQL("UPDATE admin SET full_name='New name' WHERE admin_id='ADM_TEST'");
            SyncChange profile = repo.getPendingChanges(10).get(0);
            assertFalse(profile.getPayload().has("password"));
            repo.markSynced(Collections.singletonList(profile.getChangeId()));
            db.execSQL("UPDATE admin SET password='new-secret' WHERE admin_id='ADM_TEST'");
            SyncChange changed = repo.getPendingChanges(10).get(0);
            assertTrue(changed.getPayload().get("password").getAsString().startsWith("pbkdf2_sha256$"));
        }
    }

    @Test
    public void legacySha256AdminHashIsNotHashedAgainDuringSync() {
        String legacy = "a".repeat(64);
        db.execSQL("INSERT INTO admin(admin_id,email,password,full_name,role,uuid) "
                + "VALUES('ADM_LEGACY','legacy@example.com',?,'Legacy','ADMIN','legacy-uuid')",
                new Object[]{legacy});
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            assertEquals(legacy, repo.getPendingChanges(10).get(0).getPayload()
                    .get("password").getAsString());
        }
    }

    @Test
    public void checkinPasswordSyncTransfersOnlyHashAndCanVerifyOnAnotherDevice() throws Exception {
        db.execSQL("INSERT INTO students(student_id, full_name, checkin_password, uuid) "
                + "VALUES('SYNC_STUDENT', 'Student', 'secret123', 'sync-student-uuid')");
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            SyncChange outgoing = repo.getPendingChanges(10).get(0);
            String hash = outgoing.getPayload().get("checkin_password").getAsString();
            assertTrue(hash.startsWith("pbkdf2_sha256$"));
            assertNotEquals("secret123", hash);

            db.execSQL("DELETE FROM students WHERE student_id='SYNC_STUDENT'");
            db.execSQL("DELETE FROM sync_outbox");
            SyncChange incoming = new SyncChange(
                    "server-change", "sync-student-uuid", "students", "INSERT",
                    outgoing.getPayload(), 1L);
            incoming.setSeq(1L);
            repo.applyPulledChanges(Collections.singletonList(incoming), 1L);
            java.util.concurrent.ExecutorService worker = java.util.concurrent.Executors.newSingleThreadExecutor();
            try {
                assertEquals("Student", worker.submit(() ->
                        dbHelper.verifyCheckinPassword("SYNC_STUDENT", "secret123"))
                        .get(60, java.util.concurrent.TimeUnit.SECONDS));
            } finally {
                worker.shutdownNow();
            }
        }
    }

    @Test
    public void checkinCredentialHashSurvivesSyncWithoutBeingHashedAgain() throws Exception {
        String hash = com.iritech.irissample.CheckinCredential.hash("secret123");
        db.execSQL("INSERT INTO students(student_id, full_name, checkin_password, uuid) "
                + "VALUES('SYNC_STUDENT', 'Student', ?, 'sync-student-uuid')", new Object[]{hash});
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            SyncChange outgoing = repo.getPendingChanges(10).get(0);
            assertEquals(hash, outgoing.getPayload().get("checkin_password").getAsString());
            db.execSQL("DELETE FROM students WHERE student_id='SYNC_STUDENT'");
            db.execSQL("DELETE FROM sync_outbox");
            SyncChange incoming = new SyncChange("server-change", "sync-student-uuid", "students",
                    "INSERT", outgoing.getPayload(), 1L);
            incoming.setSeq(1L);
            repo.applyPulledChanges(Collections.singletonList(incoming), 1L);
            java.util.concurrent.ExecutorService worker = java.util.concurrent.Executors.newSingleThreadExecutor();
            try {
                assertEquals("Student", worker.submit(() ->
                        dbHelper.verifyCheckinPassword("SYNC_STUDENT", "secret123"))
                        .get(60, java.util.concurrent.TimeUnit.SECONDS));
            } finally {
                worker.shutdownNow();
            }
        }
    }

    @Test
    public void malformedCheckinHashIsOmittedFromPushAndIgnoredOnPull() {
        db.execSQL("INSERT INTO students(student_id, full_name, checkin_password, uuid) "
                + "VALUES('SYNC_STUDENT', 'Student', '$checkin$broken', 'sync-student-uuid')");
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            JsonObject payload = repo.getPendingChanges(10).get(0).getPayload();
            assertFalse(payload.has("checkin_password"));

            db.execSQL("DELETE FROM students WHERE student_id='SYNC_STUDENT'");
            db.execSQL("DELETE FROM sync_outbox");
            payload.addProperty("checkin_password", "pbkdf2_sha256$broken");
            SyncChange incoming = new SyncChange("server-change", "sync-student-uuid", "students",
                    "INSERT", payload, 1L);
            incoming.setSeq(1L);
            repo.applyPulledChanges(Collections.singletonList(incoming), 1L);
            try (Cursor row = db.rawQuery(
                    "SELECT checkin_password FROM students WHERE student_id='SYNC_STUDENT'", null)) {
                assertTrue(row.moveToFirst());
                assertNull(row.getString(0));
            }
        }
    }

    @Test
    public void failedOutboxRowRetriesAfterBackoffAndPullSkipsOnlyConflictingRow() {
        db.execSQL("INSERT INTO students(student_id, full_name, uuid) VALUES('LOCAL', 'Local', 'local-uuid')");
        String changeId;
        try (Cursor c = db.rawQuery("SELECT change_id FROM sync_outbox WHERE uuid='local-uuid' LIMIT 1", null)) {
            assertTrue(c.moveToFirst());
            changeId = c.getString(0);
        }
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.markFailed(Collections.singletonList(changeId), "Server rejected");
            assertEquals(1, repo.getFailedCount());
            assertEquals(0, repo.getPendingChanges(10).size());
            db.execSQL("UPDATE sync_outbox SET next_retry_at=0 WHERE change_id=?", new Object[]{changeId});
            assertEquals(1, repo.getPendingChanges(10).size());
            repo.markFailed(Collections.singletonList(changeId), "Server rejected again");

            JsonObject conflict = new JsonObject();
            conflict.addProperty("student_id", "LOCAL");
            conflict.addProperty("full_name", "Server value");
            SyncChange first = new SyncChange("remote-1", "local-uuid", "students", "UPDATE", conflict, 1L);
            first.setSeq(1L);
            JsonObject safe = new JsonObject();
            safe.addProperty("student_id", "OTHER");
            safe.addProperty("full_name", "Other student");
            SyncChange second = new SyncChange("remote-2", "other-uuid", "students", "INSERT", safe, 2L);
            second.setSeq(2L);
            repo.applyPulledChanges(Arrays.asList(first, second), 2L);
            assertEquals(2L, repo.getLastSeq());
            assertEquals(1, count("SELECT COUNT(*) FROM sync_deferred WHERE seq=1"));
            repo.retryFailedChanges();
            repo.markSynced(Collections.singletonList(changeId));
            repo.applyPulledChanges(Collections.emptyList(), 2L);
            assertEquals(0, count("SELECT COUNT(*) FROM sync_deferred"));
        }
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='LOCAL' AND full_name='Server value'"));
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='OTHER'"));
    }

    @Test
    public void dateKeysSortAcrossMonthBoundary() {
        assertTrue(DatabaseHelper.dateKey("15/01/2026").compareTo(DatabaseHelper.dateKey("01/02/2026")) < 0);
        try (Cursor c = db.rawQuery("SELECT " + DatabaseHelper.sqlDateKey("d")
                + " FROM (SELECT '15/01/2026' d UNION ALL SELECT '01/02/2026') ORDER BY 1", null)) {
            assertTrue(c.moveToFirst());
            assertEquals("20260115", c.getString(0));
            assertTrue(c.moveToNext());
            assertEquals("20260201", c.getString(0));
        }
    }

    @Test
    public void enrollmentPullCreatesMissingStudentBeforeEnrollment() {
        db.execSQL("INSERT INTO subjects(subject_id, subject_name) VALUES('LATE', 'Late course')");
        db.execSQL("DELETE FROM sync_outbox");

        JsonObject student = new JsonObject();
        student.addProperty("student_id", "OLD_STUDENT");
        student.addProperty("full_name", "Existing on server");
        student.addProperty("uuid", "student-uuid");
        student.add("face_embedding", jsonVector(vector(0.25f)));
        JsonObject enrollment = new JsonObject();
        enrollment.addProperty("student_id", "OLD_STUDENT");
        enrollment.addProperty("subject_id", "LATE");
        enrollment.add("student", student);
        SyncChange change = new SyncChange("enrollment-uuid", "enrollment-uuid",
                "enrollments", "INSERT", enrollment, 1000L);
        change.setSeq(10L);

        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(Collections.singletonList(change), 10L);
            assertEquals(10L, repo.getLastSeq());
        }
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='OLD_STUDENT'"));
        assertArrayEquals(littleEndianBytes(vector(0.25f)), studentEmbedding("OLD_STUDENT"));
        assertEquals(1, count("SELECT COUNT(*) FROM enrollments WHERE student_id='OLD_STUDENT' AND subject_id='LATE'"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
    }

    @Test
    public void facePullInsertsAndUpdatesFloat32BlobForOfflineMatching() throws Exception {
        float[] initial = vector(0.25f);
        float[] replacement = vector(0.75f);
        float[] legacy = vector(-0.5f);
        byte[] legacyBlob = littleEndianBytes(legacy);
        dbHelper.applyRemote(() -> db.execSQL(
                "INSERT INTO students(student_id, uuid, embedding) VALUES(?, ?, ?)",
                new Object[]{"OTHER", "other-uuid", legacyBlob}));
        List<List<String>> schema = schemaDefinition();
        int version = db.getVersion();

        SyncPullResponse response = readFacePullFixture(initial);
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(response.getChanges(), response.getNewSeq());
            assertArrayEquals(littleEndianBytes(initial), studentEmbedding("FACE"));
            assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='FACE' "
                    + "AND typeof(embedding)='blob' AND length(embedding)=768"));

            repo.applyPulledChanges(Collections.singletonList(
                    studentChange(2, "face-uuid", "FACE", "Updated", jsonVector(replacement))), 2);
            assertArrayEquals(littleEndianBytes(replacement), studentEmbedding("FACE"));
            repo.applyPulledChanges(Collections.singletonList(
                    studentChange(3, "face-uuid", "FACE", "Updated", jsonVector(replacement))), 3);
            assertEquals(3, repo.getLastSeq());
        }
        assertArrayEquals(legacyBlob, studentEmbedding("OTHER"));
        assertArrayEquals(littleEndianBytes(replacement), studentEmbedding("FACE"));
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='FACE' AND full_name='Updated'"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
        assertEquals(0, count("SELECT COUNT(*) FROM face_embeddings"));
        assertEquals(version, db.getVersion());
        assertEquals(schema, schemaDefinition());
        assertTrue(FaceReferenceGuard.hasReferenceFace(context, dbHelper, "FACE"));

        ExecutorService worker = Executors.newSingleThreadExecutor();
        try {
            worker.submit(() -> {
                FaceRepository faces = FaceRepository.getInstance(context);
                float[] stored = faces.getEmbedding("FACE", "students");
                assertArrayEquals(replacement, stored, 0.0f);
                assertArrayEquals(legacy, faces.getEmbedding("OTHER", "students"), 0.0f);
                assertTrue(FaceSimilarityCalculator.isMatch(stored, replacement));
            }).get(30, TimeUnit.SECONDS);
        } finally {
            worker.shutdownNow();
        }
    }

    @Test
    public void facePullPreservesExistingBlobForMissingNullAndInvalidVectors() {
        Map<String, JsonElement> invalid = new LinkedHashMap<>();
        invalid.put("A02 short", jsonVector(new float[191]));
        invalid.put("A03 long", jsonVector(new float[193]));
        invalid.put("A04 empty", new JsonArray());
        invalid.put("A05 missing", null);
        invalid.put("A06 null", JsonNull.INSTANCE);
        invalid.put("A07 null component", vectorWith(JsonNull.INSTANCE));
        invalid.put("A08 numeric string", vectorWith(new JsonPrimitive("0.25")));
        invalid.put("A09 NaN", vectorWith(new JsonPrimitive(Float.NaN)));
        invalid.put("A10 positive infinity", vectorWith(new JsonPrimitive(Float.POSITIVE_INFINITY)));
        invalid.put("A10 negative infinity", vectorWith(new JsonPrimitive(Float.NEGATIVE_INFINITY)));
        invalid.put("A11 nested array", vectorWith(new JsonArray()));
        invalid.put("A11 nested object", vectorWith(new JsonObject()));
        invalid.put("A12 overflow", vectorWith(new JsonPrimitive(3.5e38)));
        invalid.put("A13 boolean", vectorWith(new JsonPrimitive(true)));
        invalid.put("Non-array field", new JsonPrimitive("0.25"));
        invalid.put("All-zero vector", jsonVector(new float[FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE]));

        byte[] oldBlob = littleEndianBytes(vector(0.25f));
        dbHelper.applyRemote(() -> db.execSQL(
                "INSERT INTO students(student_id, uuid, embedding) VALUES(?, ?, ?)",
                new Object[]{"FACE", "face-uuid", oldBlob}));
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            long seq = 0;
            for (Map.Entry<String, JsonElement> test : invalid.entrySet()) {
                seq++;
                SyncChange change = studentChange(seq, "face-uuid", "FACE", test.getKey(), test.getValue());
                change.getPayload().add("embedding", JsonNull.INSTANCE);
                if (test.getValue() == null || test.getValue().isJsonNull()) {
                    repo.applyPulledChanges(Collections.singletonList(change), seq);
                } else {
                    long previousSeq = repo.getLastSeq();
                    final long pageSeq = seq;
                    assertThrows(IllegalArgumentException.class,
                            () -> repo.applyPulledChanges(Collections.singletonList(change), pageSeq));
                    assertEquals(previousSeq, repo.getLastSeq());
                }
                assertArrayEquals(test.getKey(), oldBlob, studentEmbedding("FACE"));
            }
            seq++;
            final long pageSeq = seq;
            assertThrows(IllegalArgumentException.class, () -> repo.applyPulledChanges(Collections.singletonList(
                    studentChange(pageSeq, "new-uuid", "NEW", "New student", new JsonArray())), pageSeq));
        }
        assertEquals(0, count("SELECT COUNT(*) FROM students WHERE student_id='NEW'"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
    }

    @Test
    public void facePullIgnoresVectorFieldsOnNonStudentChanges() {
        JsonObject subject = new JsonObject();
        subject.addProperty("subject_id", "FACE_SUBJECT");
        subject.addProperty("subject_name", "Course");
        subject.add("face_embedding", jsonVector(vector(0.25f)));
        subject.add("embedding", jsonVector(vector(0.25f)));
        SyncChange change = new SyncChange("subject-change", "subject-uuid",
                "subjects", "INSERT", subject, 1000L);
        change.setSeq(1L);

        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(Collections.singletonList(change), 1);
        }
        assertEquals(1, count("SELECT COUNT(*) FROM subjects WHERE subject_id='FACE_SUBJECT'"));
        assertEquals(0, count("SELECT COUNT(*) FROM students WHERE embedding IS NOT NULL"));
        assertEquals(0, count("SELECT COUNT(*) FROM face_embeddings"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
    }

    @Test
    public void facePullDefersWhileLocalStudentIsPendingOrFailed() {
        byte[] localBlob = littleEndianBytes(vector(0.25f));
        float[] remote = vector(0.75f);
        db.execSQL("INSERT INTO students(student_id, full_name, uuid, embedding) VALUES(?, ?, ?, ?)",
                new Object[]{"FACE", "Local", "local-uuid", localBlob});

        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            SyncChange pending = repo.getPendingChanges(10).get(0);
            assertFalse(pending.getPayload().has("embedding"));
            assertTrue(pending.getPayload().has("face_embedding"));
            assertEquals(192, pending.getPayload().getAsJsonArray("face_embedding").size());
            List<String> localIds = Collections.singletonList(pending.getChangeId());
            repo.applyPulledChanges(Collections.singletonList(
                    studentChange(1, "remote-uuid", "FACE", "First remote", jsonVector(vector(0.5f)))), 1);
            assertArrayEquals(localBlob, studentEmbedding("FACE"));
            assertEquals(1, repo.getPendingCount());

            repo.markFailed(localIds, "Rejected for test");
            repo.applyPulledChanges(Collections.singletonList(
                    studentChange(2, "remote-uuid", "FACE", "Second remote", jsonVector(remote))), 2);
            assertArrayEquals(localBlob, studentEmbedding("FACE"));
            assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='FACE' "
                    + "AND uuid='local-uuid' AND full_name='Local'"));
            assertEquals(1, repo.getFailedCount());
            assertEquals(2, count("SELECT COUNT(*) FROM sync_deferred"));
            assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox"));

            repo.retryFailedChanges();
            repo.markSynced(localIds);
            repo.applyPulledChanges(Collections.emptyList(), 2);
            assertEquals(0, count("SELECT COUNT(*) FROM sync_deferred"));
            assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
        }
        assertArrayEquals(littleEndianBytes(remote), studentEmbedding("FACE"));
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='FACE' "
                + "AND uuid='remote-uuid' AND full_name='Second remote'"));
    }

    @Test
    public void facePullRollsBackBlobAndCursorWhenAnotherChangeCannotBeWritten() {
        float[] initial = vector(0.25f);
        float[] replacement = vector(0.75f);
        SyncChange update = studentChange(2, "face-uuid", "FACE", "Updated", jsonVector(replacement));
        SyncChange missingId = studentChange(3, "new-uuid", null, "Missing ID", null);
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(Collections.singletonList(
                    studentChange(1, "face-uuid", "FACE", "Initial", jsonVector(initial))), 1);
            assertThrows(SQLiteConstraintException.class,
                    () -> repo.applyPulledChanges(Arrays.asList(update, missingId), 3));
            assertArrayEquals(littleEndianBytes(initial), studentEmbedding("FACE"));
            assertEquals(1, repo.getLastSeq());
            assertEquals(0, count("SELECT is_suppressed FROM sync_state WHERE id=1"));

            SyncChange corrected = studentChange(3, "new-uuid", "NEW", "New student", null);
            repo.applyPulledChanges(Arrays.asList(update, corrected), 3);
            assertArrayEquals(littleEndianBytes(replacement), studentEmbedding("FACE"));
            assertEquals(3, repo.getLastSeq());
            assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
        }
    }

    @Test public void legacyFaceRepairQueuesOnlyVectorAndResetsCursorWithoutLosingData() {
        dbHelper.applyRemote(() -> db.execSQL(
                "INSERT INTO students(student_id,full_name,uuid,embedding) VALUES(?,?,?,?)",
                new Object[]{"FACE", "Local old name", "face-uuid", littleEndianBytes(vector(0.25f))}));
        dbHelper.setLastSeq(100);
        SyncChange remote = studentChange(10, "face-uuid", "FACE", "New server name", JsonNull.INSTANCE);
        java.util.Map<String, SyncChange> rows = new java.util.HashMap<>();
        rows.put("face-uuid", remote);
        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.prepareFaceRecovery(rows);
            assertEquals(0, repo.getLastSeq());
            assertEquals(1, repo.getPendingCount());
            SyncChange patch = repo.getPendingChanges(10).get(0);
            assertEquals(3, patch.getPayload().entrySet().size());
            assertTrue(patch.getPayload().get("media_backfill").getAsBoolean());
            assertEquals(192, patch.getPayload().getAsJsonArray("face_embedding").size());
            assertFalse(patch.getPayload().has("full_name"));
            repo.prepareFaceRecovery(rows);
            assertEquals(1, repo.getPendingCount());
            assertArrayEquals(littleEndianBytes(vector(0.25f)), studentEmbedding("FACE"));
        }
    }

    private SyncPullResponse readFacePullFixture(float[] vector) throws Exception {
        String body = "{\"new_seq\":1,\"has_more\":false,\"changes\":[{"
                + "\"change_id\":\"face-change\",\"uuid\":\"face-uuid\",\"table_name\":\"students\","
                + "\"operation\":\"INSERT\",\"updated_at\":1000,\"seq\":1,\"payload\":{"
                + "\"student_id\":\"FACE\",\"full_name\":\"Remote student\","
                + "\"face_embedding\":" + jsonVector(vector) + "}}]}";
        OkHttpClient client = new OkHttpClient.Builder().addInterceptor(chain -> new okhttp3.Response.Builder()
                .request(chain.request())
                .protocol(okhttp3.Protocol.HTTP_1_1)
                .code(200)
                .message("OK")
                .body(ResponseBody.create(MediaType.parse("application/json"), body))
                .build()).build();
        SyncApiService service = new Retrofit.Builder()
                .baseUrl("http://localhost:5000/")
                .client(client)
                .addConverterFactory(GsonConverterFactory.create())
                .build().create(SyncApiService.class);
        Response<SyncPullResponse> response = service.pullChanges(0, 100).execute();
        assertTrue(response.isSuccessful());
        SyncPullResponse page = response.body();
        assertNotNull(page);
        return page;
    }

    private static SyncChange studentChange(long seq, String uuid, String studentId, String name,
                                            JsonElement faceEmbedding) {
        JsonObject payload = new JsonObject();
        if (studentId != null) payload.addProperty("student_id", studentId);
        payload.addProperty("full_name", name);
        if (faceEmbedding != null) payload.add("face_embedding", faceEmbedding);
        SyncChange change = new SyncChange("change-" + seq, uuid, "students", "INSERT", payload, seq * 1000);
        change.setSeq(seq);
        return change;
    }

    private static float[] vector(float offset) {
        float[] vector = new float[FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE];
        for (int i = 0; i < vector.length; i++) {
            vector[i] = offset + (i - 32) / 128.0f;
        }
        return vector;
    }

    private static JsonArray jsonVector(float[] vector) {
        JsonArray array = new JsonArray();
        for (float value : vector) array.add(value);
        return array;
    }

    private static JsonArray vectorWith(JsonElement first) {
        JsonArray array = jsonVector(vector(0.25f));
        array.set(0, first);
        return array;
    }

    private static byte[] littleEndianBytes(float[] vector) {
        ByteBuffer buffer = ByteBuffer.allocate(vector.length * Float.BYTES).order(ByteOrder.LITTLE_ENDIAN);
        for (float value : vector) buffer.putFloat(value);
        return buffer.array();
    }

    private byte[] studentEmbedding(String studentId) {
        try (Cursor c = db.rawQuery("SELECT embedding FROM students WHERE student_id=?", new String[]{studentId})) {
            assertTrue(c.moveToFirst());
            return c.isNull(0) ? null : c.getBlob(0);
        }
    }

    private List<List<String>> schemaDefinition() {
        List<List<String>> schema = new ArrayList<>();
        try (Cursor c = db.rawQuery("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name", null)) {
            while (c.moveToNext()) {
                schema.add(Arrays.asList(c.getString(0), c.getString(1), c.getString(2), c.getString(3)));
            }
        }
        return schema;
    }

    @Test
    public void teacherPullAcceptsSubjectCreatedByAdminOutsideServerScope() {
        db.execSQL("INSERT INTO admin(admin_id,email,full_name,role) "
                + "VALUES('ADM_001','teacher@example.invalid','Teacher','ADMIN')");
        db.execSQL("DELETE FROM sync_outbox");

        JsonObject subject = new JsonObject();
        subject.addProperty("subject_id", "SCOPED_SUBJECT");
        subject.addProperty("subject_name", "Scoped subject");
        subject.addProperty("created_by", "SADM_001");
        subject.addProperty("instructor_id", "ADM_001");
        SyncChange change = new SyncChange("subject-uuid", "subject-uuid",
                "subjects", "INSERT", subject, 1000L);
        change.setSeq(1L);

        try (SQLiteSyncRepository repo = new SQLiteSyncRepository(context)) {
            repo.applyPulledChanges(Collections.singletonList(change), 1L);
            assertEquals(1L, repo.getLastSeq());
        }
        assertEquals(1, count("SELECT COUNT(*) FROM subjects WHERE subject_id='SCOPED_SUBJECT' "
                + "AND instructor_id='ADM_001' AND created_by IS NULL"));
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));
    }

    @Test
    public void testStudentInsert_createsOutboxPending() {
        db.execSQL("INSERT INTO students(student_id, full_name, email) VALUES('SV01', 'Nguyen Van A', 'a@test.com')");

        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students' AND operation='INSERT' AND status='PENDING'"));
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='SV01' AND uuid IS NOT NULL"));
    }

    @Test
    public void testStudentUpdate_createsOutboxUpdate() {
        db.execSQL("INSERT INTO students(student_id, full_name, email) VALUES('SV02', 'Nguyen Van B', 'b@test.com')");
        db.execSQL("DELETE FROM sync_outbox"); // Xóa outbox của insert

        db.execSQL("UPDATE students SET full_name='Nguyen Van B Updated' WHERE student_id='SV02'");

        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students' AND operation='UPDATE' AND status='PENDING'"));
    }

    @Test
    public void testStudentDelete_createsOutboxDelete() {
        db.execSQL("INSERT INTO students(student_id, full_name) VALUES('SV03', 'Nguyen Van C')");
        db.execSQL("DELETE FROM sync_outbox");

        db.execSQL("DELETE FROM students WHERE student_id='SV03'");

        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students' AND operation='DELETE' AND status='PENDING'"));
    }

    @Test
    public void testSubjectInsertAndUpdate_createsOutboxEntries() {
        db.execSQL("INSERT INTO subjects(subject_id, subject_name, time_slot) VALUES('SUB01', 'Lap trinh Java', 'Thu 2')");
        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='subjects' AND operation='INSERT'"));

        db.execSQL("UPDATE subjects SET subject_name='Lap trinh Java Nang cao' WHERE subject_id='SUB01'");
        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='subjects' AND operation='UPDATE'"));
    }

    @Test
    public void testApplyRemote_suppressesTriggers_noOutboxGenerated() {
        db.execSQL("DELETE FROM sync_outbox");

        // Mô phỏng quá trình Pull từ server về qua applyRemote
        dbHelper.applyRemote(() -> {
            db.execSQL("INSERT INTO students(student_id, full_name, uuid, updated_at) VALUES('REMOTE01', 'Sinh vien Remote', 'uuid-remote-01', 1000)");
            db.execSQL("UPDATE students SET full_name='Sinh vien Remote Edit' WHERE student_id='REMOTE01'");
        });

        // Xác nhận dữ liệu kéo về không được sinh outbox (ngăn ngừa vòng lặp)
        assertEquals("Không được tạo outbox khi đang applyRemote", 0, count("SELECT COUNT(*) FROM sync_outbox"));
        assertEquals("Cờ chặn phải được trả về 0 sau khi hoàn thành", 0, count("SELECT is_suppressed FROM sync_state WHERE id=1"));
        assertEquals(1, count("SELECT COUNT(*) FROM students WHERE student_id='REMOTE01' AND uuid='uuid-remote-01'"));
    }

    @Test
    public void testApplyRemote_withException_resetsSuppressionFlag() {
        try {
            dbHelper.applyRemote(() -> {
                throw new RuntimeException("Giả lập lỗi trong luồng pull");
            });
            fail("Phải ném ngoại lệ");
        } catch (RuntimeException expected) {
            // Mong đợi ngoại lệ
        }

        assertEquals("Cờ chặn phải luôn được reset về 0 dù có lỗi xảy ra", 0, count("SELECT is_suppressed FROM sync_state WHERE id=1"));

        // Xác nhận sau lỗi, các thao tác cục bộ vẫn ghi outbox bình thường
        db.execSQL("INSERT INTO students(student_id, full_name) VALUES('LOCAL01', 'Sinh vien Local')");
        assertEquals(1, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students'"));
    }

    @Test
    public void testEnqueueAllForSync_isIdempotent() {
        dbHelper.applyRemote(() -> {
            db.execSQL("INSERT INTO students(student_id, full_name, uuid) VALUES('E1', 'A', 'u1')");
            db.execSQL("INSERT INTO students(student_id, full_name, uuid) VALUES('E2', 'B', 'u2')");
        });
        assertEquals(0, count("SELECT COUNT(*) FROM sync_outbox"));

        dbHelper.enqueueAllForSync();
        assertEquals(2, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students' AND status='PENDING'"));

        // Gọi lần 2 không được tạo duplicate outbox
        dbHelper.enqueueAllForSync();
        assertEquals(2, count("SELECT COUNT(*) FROM sync_outbox WHERE table_name='students' AND status='PENDING'"));
    }
}
