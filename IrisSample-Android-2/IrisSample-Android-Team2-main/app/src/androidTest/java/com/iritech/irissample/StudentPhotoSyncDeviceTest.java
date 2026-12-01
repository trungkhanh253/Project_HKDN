package com.iritech.irissample;

import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.auth.AuthRepository;
import com.iritech.irissample.auth.LoginResponse;
import com.iritech.irissample.auth.MeResponse;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.data.StudentPhotoCodec;
import com.iritech.irissample.sync.model.SyncResult;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;
import java.io.File;
import java.io.FileOutputStream;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Assume;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

/** Real HTTP + device SQLite acceptance. Colored avatars test transport, not face recognition. */
@RunWith(AndroidJUnit4.class)
public class StudentPhotoSyncDeviceTest {
    private Context context;
    private DatabaseHelper helper;
    private String studentId;

    private void login(Bundle args) throws Exception {
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        prefs.setServerMode(true);
        prefs.setServerUrl(args.getString("server_url"));
        String email = args.getString("email", "admin@hkdn.edu.vn");
        String password = args.getString("password", "admin123");
        AuthRepository auth = new AuthRepository(context);
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<MeResponse.AdminInfo> identity = new AtomicReference<>();
        AtomicReference<String> error = new AtomicReference<>();
        auth.login(email, password, new AuthRepository.LoginCallback() {
            public void onSuccess(LoginResponse response) {
                auth.getCurrentUser(new AuthRepository.MeCallback() {
                    public void onSuccess(MeResponse response) { identity.set(response.admin); done.countDown(); }
                    public void onError(String message) { error.set(message); done.countDown(); }
                });
            }
            public void onError(String message) { error.set(message); done.countDown(); }
        });
        assertTrue("Login timed out", done.await(45, TimeUnit.SECONDS));
        assertNotNull("Login failed: " + error.get(), identity.get());
        ServerSessionCoordinator.login(context, identity.get(), password,
                auth.getAccessToken(), auth.getRefreshToken(), () -> true);
        AccessPolicy.signIn(email);
        AccessPolicy.saveSession(context);
        auth.discard();
    }

    private void sync() {
        SyncResult result = SyncWorkScheduler.syncNow(context);
        assertTrue(result.getMessage(), result.isSuccess());
        SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
        assertEquals("Pending upload", 0, repo.getPendingCount());
        assertEquals("Failed upload", 0, repo.getFailedCount());
    }

    private byte[] vector() {
        float[] vector = new float[192];
        vector[0] = 1f;
        return FaceEmbeddingConverter.fromFloatArray(vector);
    }

    private String avatar(boolean blue) throws Exception {
        File file = new File(context.getFilesDir(), blue ? "photo-source-blue.jpg" : "photo-source-red.jpg");
        Bitmap bitmap = Bitmap.createBitmap(32, 32, Bitmap.Config.ARGB_8888);
        bitmap.eraseColor(blue ? 0xff0000ff : 0xffff0000);
        try (FileOutputStream out = new FileOutputStream(file)) {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.JPEG, 90, out));
        } finally { bitmap.recycle(); }
        return file.getAbsolutePath();
    }

    private void assertReceived(String scenario, Bundle args) throws Exception {
        try (Cursor c = helper.getReadableDatabase().rawQuery(
                "SELECT photo_path,embedding,full_name FROM students WHERE student_id=?", new String[]{studentId})) {
            assertTrue("Student was not pulled", c.moveToFirst());
            assertArrayEquals("Avatar changes must preserve the vector", vector(), c.getBlob(1));
            assertEquals(args.getString("expected_name", "Photo Sync QA"), c.getString(2));
            if ("receive_removed".equals(scenario) || "recover_removed".equals(scenario)) {
                assertTrue("Removed avatar still has a local path", c.isNull(0));
                return;
            }
            String path = c.getString(0);
            assertNotNull("Avatar missing", path);
            assertTrue("Foreign source path was used", path.contains("synced-student-photos"));
            assertTrue(new File(path).isFile());
            assertNotNull("Thumbnail cannot render", ImageCache.loadThumbnail(path, 4));
            Bitmap decoded = BitmapFactory.decodeFile(path);
            assertNotNull(decoded);
            int pixel;
            try { pixel = decoded.getPixel(16, 16); } finally { decoded.recycle(); }
            boolean blue = "receive_blue".equals(scenario);
            assertTrue("Expected avatar color was not received", blue
                    ? android.graphics.Color.blue(pixel) > 240 && android.graphics.Color.red(pixel) < 15
                    : android.graphics.Color.red(pixel) > 240 && android.graphics.Color.blue(pixel) < 15);
            com.google.gson.JsonObject photo = new com.google.gson.JsonObject();
            StudentPhotoCodec.addLocalPhoto(context, path, photo);
            String hash = photo.get("photo_sha256").getAsString();
            SharedPreferences evidence = context.getSharedPreferences("photo_sync_device_evidence", Context.MODE_PRIVATE);
            if (blue) {
                assertNotEquals("New avatar reused the previous bytes", evidence.getString("red_hash", null), hash);
                assertNotEquals("New avatar reused the old thumbnail path", evidence.getString("red_path", null), path);
            } else {
                String original = evidence.getString("red_hash", null);
                if (original != null) assertEquals("Metadata edit changed avatar bytes", original, hash);
                assertTrue(evidence.edit().putString("red_hash", hash).putString("red_path", path).commit());
            }
        }
    }

    @Test public void runScenario() throws Exception {
        Bundle args = InstrumentationRegistry.getArguments();
        Assume.assumeTrue("Pass server_url, scenario and student_id", args.containsKey("server_url")
                && args.containsKey("scenario") && args.containsKey("student_id"));
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        assertTrue("Use the isolated QA application", context.getPackageName().endsWith(".qa"));
        studentId = args.getString("student_id");
        login(args);
        helper = DatabaseHelper.getInstance(context);
        String scenario = args.getString("scenario");
        if ("recover_removed".equals(scenario)) {
            try (Cursor c = helper.getReadableDatabase().rawQuery(
                    "SELECT photo_path FROM students WHERE student_id=?", new String[]{studentId})) {
                assertTrue("Restore the receiver snapshot with its old avatar first", c.moveToFirst());
                assertNotNull("The legacy receiver must still have an old avatar", c.getString(0));
            }
            AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
            assertTrue(context.getSharedPreferences("attendance_sync_preferences", Context.MODE_PRIVATE).edit()
                    .remove("photo_sync_v1:" + prefs.getServerUrl() + ":" + prefs.getServerAccountId()).commit());
        }
        sync();
        if ("create".equals(scenario)) {
            helper.getWritableDatabase().execSQL(
                    "INSERT INTO students(student_id,full_name,embedding,photo_path) VALUES(?,?,?,?)",
                    new Object[]{studentId, "Photo Sync QA", vector(), avatar(false)});
            sync();
        } else if ("replace".equals(scenario) || "remove".equals(scenario)) {
            try (Cursor c = helper.getReadableDatabase().rawQuery(
                    "SELECT 1 FROM students WHERE student_id=?", new String[]{studentId})) {
                assertTrue("Create the source student first", c.moveToFirst());
            }
            helper.getWritableDatabase().execSQL("UPDATE students SET photo_path=? WHERE student_id=?",
                    new Object[]{"remove".equals(scenario) ? null : avatar(true), studentId});
            sync();
        } else if ("metadata".equals(scenario)) {
            helper.getWritableDatabase().execSQL("UPDATE students SET full_name='Photo Sync Renamed' WHERE student_id=?",
                    new Object[]{studentId});
            sync();
        } else if (scenario.startsWith("receive_") || "recover_removed".equals(scenario)) {
            assertReceived(scenario, args);
        } else fail("Unknown photo scenario: " + scenario);
        android.util.Log.i("PHOTO_SYNC_QA", "PASS scenario=" + scenario + " student=" + studentId
                + " device=" + new AndroidSyncPrefs(context).getDeviceId());
    }
}
