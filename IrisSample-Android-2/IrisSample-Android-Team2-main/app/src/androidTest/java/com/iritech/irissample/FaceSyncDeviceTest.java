package com.iritech.irissample;

import android.content.Context;
import android.content.ContentValues;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.auth.*;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.*;
import com.iritech.irissample.sync.data.*;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;
import com.iritech.irissample.sync.model.SyncResult;
import org.junit.*;
import org.junit.runner.RunWith;
import java.io.File;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

/** Opt-in, actual HTTP and independent device DBs. Must target the isolated .qa application. */
@RunWith(AndroidJUnit4.class)
public class FaceSyncDeviceTest {
    private Context context;
    private Bundle args;
    private static final String STUDENT = "SV_QA_01";
    private static final String PASSWORD = "QaFace123";

    private void login(String email, String password) throws Exception {
        AuthRepository auth = new AuthRepository(context);
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<MeResponse.AdminInfo> identity = new AtomicReference<>();
        AtomicReference<String> failure = new AtomicReference<>();
        auth.login(email, password, new AuthRepository.LoginCallback() {
            public void onSuccess(LoginResponse response) {
                auth.getCurrentUser(new AuthRepository.MeCallback() {
                    public void onSuccess(MeResponse response) { identity.set(response.admin); done.countDown(); }
                    public void onError(String error) { failure.set(error); done.countDown(); }
                });
            }
            public void onError(String error) { failure.set(error); done.countDown(); }
        });
        assertTrue("Login timed out", done.await(45, TimeUnit.SECONDS));
        assertNotNull("Login failed: " + failure.get(), identity.get());
        ServerSessionCoordinator.login(context, identity.get(), password,
                auth.getAccessToken(), auth.getRefreshToken(), () -> true);
        AccessPolicy.signIn(identity.get().email);
        AccessPolicy.saveSession(context);
        auth.discard();
    }

    private void sync() {
        SyncResult result = SyncWorkScheduler.syncNow(context);
        assertTrue(result.getMessage(), result.isSuccess());
        assertEquals(0, new SQLiteSyncRepository(context).getPendingCount());
        assertEquals(0, new SQLiteSyncRepository(context).getFailedCount());
    }

    private Bitmap image() {
        File file = new File(context.getFilesDir(), args.getString("image", "qa_reference.jpg"));
        Bitmap bitmap = BitmapFactory.decodeFile(file.getAbsolutePath());
        assertNotNull("Missing QA cropped face image", bitmap);
        return bitmap;
    }

    private void course(String id) {
        DatabaseHelper helper = DatabaseHelper.getInstance(context);
        try (Cursor existing = helper.getReadableDatabase().rawQuery("SELECT 1 FROM subjects WHERE subject_id=?", new String[]{id})) {
            if (existing.moveToFirst()) return;
        }
        ContentValues row = new ContentValues();
        row.put("subject_id", id); row.put("subject_name", "QA Face Sync " + id);
        row.put("time_slot", "Thứ 2, Thứ 3, Thứ 4, Thứ 5, Thứ 6, Thứ 7, Chủ nhật - 00:00 đến 23:59");
        row.put("instructor_id", "ADM_001"); row.put("subject_status", "ASSIGNED");
        helper.getWritableDatabase().insertOrThrow("subjects", null, row);
    }

    @Test public void runScenario() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        args = InstrumentationRegistry.getArguments();
        Assume.assumeTrue("Pass scenario and server_url", args.containsKey("scenario") && args.containsKey("server_url"));
        assertTrue("Never run destructive QA scenarios against the real app", context.getPackageName().endsWith(".qa"));
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        prefs.setServerMode(true); prefs.setServerUrl(args.getString("server_url"));
        login(args.getString("email", "admin@hkdn.edu.vn"), args.getString("password", "admin123"));
        String scenario = args.getString("scenario");
        if ("accounts".equals(scenario)) {
            sync();
            for (int i = 1; i <= 5; i++) {
                ServerSessionCoordinator.logout(context);
                login(String.format(java.util.Locale.ROOT, "gv%03d@university.edu.vn", i), "Admin@123");
                sync();
                assertFalse(AccessPolicy.can(DatabaseHelper.getInstance(context), AccessPolicy.Action.ADMIN_MANAGE, null));
                assertFalse(prefs.isAccountTransitionPending());
            }
            ServerSessionCoordinator.logout(context);
            login("admin@hkdn.edu.vn", "admin123"); sync();
            assertTrue(AccessPolicy.can(DatabaseHelper.getInstance(context), AccessPolicy.Action.ADMIN_MANAGE, null));
            return;
        }
        sync();
        String course = args.getString("course", "QA_FROM_PHONE");
        FaceRepository faces = FaceRepository.getInstance(context);
        if ("create".equals(scenario) || "update".equals(scenario)) {
            course(course);
            Bitmap bitmap = image();
            float[] vector;
            try { vector = FaceMatchHelper.getInstance(context).getFaceEmbedding(bitmap); }
            finally { bitmap.recycle(); }
            assertTrue(FaceSimilarityCalculator.isValidEmbedding(vector));
            StudentEntity old = faces.students().getById(STUDENT);
            String path = new File(context.getFilesDir(), args.getString("image", "qa_reference.jpg")).getAbsolutePath();
            StudentEntity student = new StudentEntity(STUDENT, "Face Sync QA", "qa-face@example.invalid", "0912345678", path, PASSWORD, vector);
            DuplicateCheckResult duplicate = faces.saveStudentWithPassword(student, course, old != null, true);
            assertFalse(duplicate.isDuplicate());
            faces.students().enrollExisting(STUDENT, course);
            sync();
            assertEquals(768, FaceEmbeddingConverter.fromFloatArray(faces.getEmbedding(STUDENT, "students")).length);
        } else if ("receive".equals(scenario)) {
            StudentEntity student = faces.students().getById(STUDENT);
            assertNotNull(student);
            assertTrue(FaceSimilarityCalculator.isValidEmbedding(student.embedding));
            assertTrue(FaceReferenceGuard.hasReferenceFace(context, DatabaseHelper.getInstance(context), STUDENT));
            assertNotNull("Avatar must be downloaded from server", student.photoPath);
            assertTrue("Avatar must use a local synchronized cache", student.photoPath.contains("synced-student-photos"));
            assertTrue(new File(student.photoPath).isFile());
            assertNotNull("Avatar must render in the student profile/list", ImageCache.loadThumbnail(student.photoPath, 4));
            Bitmap bitmap = image();
            try {
                assertFalse(FaceAttendance.verifyAndRecord(context, STUDENT, course, "wrong", bitmap));
                if (!"true".equals(args.getString("camera_only"))) {
                    assertTrue("Pulled face must match without re-enrollment", FaceAttendance.verifyAndRecord(context, STUDENT, course, PASSWORD, bitmap));
                    assertFalse("Repeated check-in must be idempotent", FaceAttendance.verifyAndRecord(context, STUDENT, course, PASSWORD, bitmap));
                    sync();
                }
            } finally { bitmap.recycle(); }
        } else if ("live_camera".equals(scenario)) {
            DatabaseHelper helper = DatabaseHelper.getInstance(context);
            assertEquals("Live test must start without a check-in", 0, historyCount(helper, course));
            String email = args.getString("email", "admin@hkdn.edu.vn");
            InstrumentationRegistry.getInstrumentation().runOnMainSync(() -> {
                android.content.Intent intent = new android.content.Intent(context, StudentListActivity.class);
                intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
                intent.putExtra("subject_id", course); intent.putExtra("USER_EMAIL", email);
                context.startActivity(intent);
            });
            long deadline = System.nanoTime() + TimeUnit.MINUTES.toNanos(5);
            while (historyCount(helper, course) == 0 && System.nanoTime() < deadline) Thread.sleep(500);
            assertEquals("Waiting for real user camera attendance; no synthetic result is accepted", 1, historyCount(helper, course));
            sync();
        } else if ("history".equals(scenario)) {
            try (Cursor c = DatabaseHelper.getInstance(context).getReadableDatabase().rawQuery(
                    "SELECT COUNT(*) FROM checkin_history WHERE student_id=? AND subject_id=?", new String[]{STUDENT, course})) {
                assertTrue(c.moveToFirst()); assertEquals(1, c.getInt(0));
            }
        } else fail("Unknown scenario: " + scenario);
    }

    private int historyCount(DatabaseHelper helper, String course) {
        try (Cursor c = helper.getReadableDatabase().rawQuery(
                "SELECT COUNT(*) FROM checkin_history WHERE student_id=? AND subject_id=?", new String[]{STUDENT, course})) {
            assertTrue(c.moveToFirst()); return c.getInt(0);
        }
    }
}
