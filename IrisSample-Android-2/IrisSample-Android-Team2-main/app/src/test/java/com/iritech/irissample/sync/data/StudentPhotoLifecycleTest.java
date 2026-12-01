package com.iritech.irissample.sync.data;

import android.content.Context;
import android.database.Cursor;
import android.graphics.Bitmap;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.sync.api.SyncApiFactory;
import com.iritech.irissample.sync.model.SyncChange;
import com.iritech.irissample.sync.model.SyncPushRequest;
import java.io.File;
import java.io.FileOutputStream;
import java.util.Collections;
import java.util.List;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class StudentPhotoLifecycleTest {
    private Context context;
    private DatabaseHelper helper;
    private SQLiteSyncRepository repo;

    @Before public void setup() {
        context = RuntimeEnvironment.getApplication();
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
        helper = DatabaseHelper.getInstance(context);
        repo = new SQLiteSyncRepository(context);
    }

    @After public void cleanup() {
        DatabaseHelper.resetInstance();
        context.deleteDatabase("attendance.db");
    }

    private JsonObject avatar() throws Exception {
        File file = File.createTempFile("avatar-", ".jpg", context.getFilesDir());
        Bitmap bitmap = Bitmap.createBitmap(8, 8, Bitmap.Config.ARGB_8888);
        bitmap.eraseColor(0xff00ff00);
        try (FileOutputStream out = new FileOutputStream(file)) {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.JPEG, 90, out));
        } finally { bitmap.recycle(); }
        JsonObject payload = new JsonObject();
        StudentPhotoCodec.addLocalPhoto(context, file.getAbsolutePath(), payload);
        return payload;
    }

    private void pull(JsonObject payload, long seq) {
        payload.addProperty("student_id", "PHOTO");
        SyncChange change = new SyncChange("photo", "photo", "students", "UPDATE", payload, seq * 1000);
        change.setSeq(seq);
        repo.applyPulledChanges(Collections.singletonList(change), seq);
    }

    private String photoPath() {
        try (Cursor c = helper.getReadableDatabase().rawQuery(
                "SELECT photo_path FROM students WHERE student_id='PHOTO'", null)) {
            assertTrue(c.moveToFirst());
            return c.getString(0);
        }
    }

    @Test public void explicitRemovalClearsAvatarButOmittedFieldsPreserveIt() throws Exception {
        pull(avatar(), 1);
        String path = photoPath();
        assertTrue(new File(path).isFile());
        JsonObject metadata = new JsonObject();
        metadata.addProperty("full_name", "Updated Name");
        pull(metadata, 2);
        assertEquals(path, photoPath());
        JsonObject removal = new JsonObject();
        removal.add("photo_base64", JsonNull.INSTANCE);
        removal.add("photo_sha256", JsonNull.INSTANCE);
        pull(removal, 3);
        assertNull(photoPath());
        assertEquals(0, repo.getPendingCount());
    }

    @Test public void malformedRemovalRollsBackThePullCursorAndKeepsAvatar() throws Exception {
        pull(avatar(), 1);
        String path = photoPath();
        JsonObject removal = new JsonObject();
        removal.add("photo_base64", JsonNull.INSTANCE);
        removal.addProperty("photo_sha256", "non-null-digest");
        assertThrows(IllegalArgumentException.class, () -> pull(removal, 2));
        assertEquals(path, photoPath());
        assertEquals(1, repo.getLastSeq());
    }

    @Test public void clearingLocalPathProducesAnExplicitRemovalWithoutDevicePath() {
        helper.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name,uuid,photo_path) "
                + "VALUES('PHOTO','Local Student','photo',NULL)");
        JsonObject payload = repo.getPendingChanges(10).get(0).getPayload();
        assertTrue(payload.has("photo_base64"));
        assertTrue(payload.get("photo_base64").isJsonNull());
        assertTrue(payload.get("photo_sha256").isJsonNull());
        assertFalse(payload.has("photo_path"));
    }

    @Test public void explicitPhotoRemovalSurvivesTheActualHttpRequestConverter() throws Exception {
        JsonObject removal = new JsonObject();
        removal.addProperty("student_id", "PHOTO");
        removal.add("photo_base64", JsonNull.INSTANCE);
        removal.add("photo_sha256", JsonNull.INSTANCE);
        SyncChange change = new SyncChange("photo", "photo", "students", "UPDATE", removal, 1000);
        SyncPushRequest request = new SyncPushRequest("photo-device", Collections.singletonList(change));
        SyncApiFactory.clearCache();
        try {
            okio.Buffer buffer = new okio.Buffer();
            SyncApiFactory.createService(new AndroidSyncPrefs(context)).pushChanges(request)
                    .request().body().writeTo(buffer);
            JsonObject wirePayload = new JsonParser().parse(buffer.readUtf8()).getAsJsonObject()
                    .getAsJsonArray("changes").get(0).getAsJsonObject().getAsJsonObject("payload");
            assertTrue(wirePayload.has("photo_base64"));
            assertTrue(wirePayload.get("photo_base64").isJsonNull());
            assertTrue(wirePayload.has("photo_sha256"));
            assertTrue(wirePayload.get("photo_sha256").isJsonNull());
            assertFalse(wirePayload.has("full_name"));
        } finally { SyncApiFactory.clearCache(); }
    }

    @Test public void deferredPhotoRemovalSurvivesPersistenceAndReplay() throws Exception {
        pull(avatar(), 1);
        String path = photoPath();
        helper.getWritableDatabase().execSQL("UPDATE students SET full_name='Local Edit' WHERE uuid='photo'");
        JsonObject removal = new JsonObject();
        removal.add("photo_base64", JsonNull.INSTANCE);
        removal.add("photo_sha256", JsonNull.INSTANCE);
        pull(removal, 2);
        assertEquals(path, photoPath());
        for (SyncChange pending : repo.getPendingChanges(10)) {
            repo.markSynced(Collections.singletonList(pending.getChangeId()));
        }
        repo.applyPulledChanges(Collections.emptyList(), 2);
        assertNull(photoPath());
        assertEquals(0, repo.getPendingCount());
        assertEquals(2, repo.getLastSeq());
    }

    @Test public void corruptLocalAvatarDoesNotBlockOtherStudentsAndCanBeRetried() throws Exception {
        File corrupt = File.createTempFile("broken-avatar-", ".jpg", context.getFilesDir());
        try (FileOutputStream out = new FileOutputStream(corrupt)) { out.write(new byte[]{1, 2, 3}); }
        helper.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name,uuid,photo_path) VALUES(?,?,?,?)",
                new Object[]{"BROKEN", "Broken Avatar", "broken", corrupt.getAbsolutePath()});
        helper.getWritableDatabase().execSQL("INSERT INTO students(student_id,full_name,uuid) VALUES('OK','Valid Student','valid')");
        List<SyncChange> pending = repo.getPendingChanges(10);
        assertEquals(1, pending.size());
        assertEquals("valid", pending.get(0).getUuid());
        assertEquals(1, repo.getFailedCount());
        JsonObject repaired = avatar();
        String path = StudentPhotoCodec.cacheRemotePhoto(context, "repaired", repaired);
        helper.applyRemote(() -> helper.getWritableDatabase().execSQL(
                "UPDATE students SET photo_path=? WHERE uuid='broken'", new Object[]{path}));
        repo.markSynced(Collections.singletonList(pending.get(0).getChangeId()));
        repo.retryFailedChanges();
        pending = repo.getPendingChanges(10);
        assertEquals(1, pending.size());
        assertEquals(repaired.get("photo_sha256"), pending.get(0).getPayload().get("photo_sha256"));
    }

    @Test public void faceOnlyRecoveryDoesNotOverwriteAnExistingServerAvatar() throws Exception {
        String path = StudentPhotoCodec.cacheRemotePhoto(context, "source", avatar());
        byte[] vector = new byte[768];
        vector[3] = 0x3f;
        helper.applyRemote(() -> helper.getWritableDatabase().execSQL(
                "INSERT INTO students(student_id,full_name,uuid,embedding,photo_path) VALUES(?,?,?,?,?)",
                new Object[]{"PHOTO", "Local Name", "photo", vector, path}));
        SyncChange remote = new SyncChange("photo", "photo", "students", "UPDATE", avatar(), 1000);
        repo.prepareMediaRecovery(Collections.singletonMap("photo", remote), true, false);
        JsonObject patch = repo.getPendingChanges(10).get(0).getPayload();
        assertTrue(patch.get("media_backfill").getAsBoolean());
        assertTrue(patch.has("face_embedding"));
        assertFalse(patch.has("photo_base64"));
    }

    @Test public void legacyRecoveryDoesNotResurrectAnAvatarExplicitlyDeletedOnTheServer() throws Exception {
        String path = StudentPhotoCodec.cacheRemotePhoto(context, "source", avatar());
        helper.applyRemote(() -> helper.getWritableDatabase().execSQL(
                "INSERT INTO students(student_id,full_name,uuid,photo_path) VALUES(?,?,?,?)",
                new Object[]{"PHOTO", "Local Name", "photo", path}));
        JsonObject removed = new JsonObject();
        removed.addProperty("student_id", "PHOTO");
        removed.add("photo_base64", JsonNull.INSTANCE);
        removed.add("photo_sha256", JsonNull.INSTANCE);
        removed.addProperty("photo_deleted", true);
        SyncChange remote = new SyncChange("photo", "photo", "students", "UPDATE", removed, 2000);
        remote.setSeq(1L);
        repo.prepareMediaRecovery(Collections.singletonMap("photo", remote), false, true);
        assertEquals("Legacy backfill resurrected a removed server avatar", 0, repo.getPendingCount());
        repo.applyPulledChanges(Collections.singletonList(remote), 1);
        assertNull(photoPath());
    }
}
