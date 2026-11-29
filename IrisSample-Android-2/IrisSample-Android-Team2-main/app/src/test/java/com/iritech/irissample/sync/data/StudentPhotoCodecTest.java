package com.iritech.irissample.sync.data;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import com.google.gson.JsonObject;
import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.sync.model.SyncChange;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import java.io.*;
import java.util.Collections;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=29)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class StudentPhotoCodecTest {
    Context context;
    @Before public void setup() { context = RuntimeEnvironment.getApplication(); }
    private JsonObject photo(int color) throws Exception {
        Bitmap bitmap = Bitmap.createBitmap(8, 8, Bitmap.Config.ARGB_8888);
        bitmap.eraseColor(color);
        File file = File.createTempFile("avatar-", ".jpg", context.getFilesDir());
        try (FileOutputStream out = new FileOutputStream(file)) { bitmap.compress(Bitmap.CompressFormat.JPEG, 90, out); }
        bitmap.recycle();
        JsonObject payload = new JsonObject();
        StudentPhotoCodec.addLocalPhoto(context, file.getAbsolutePath(), payload);
        return payload;
    }
    @Test public void receiverCachesImageWithStableBytesAndVersionedPath() throws Exception {
        JsonObject red = photo(0xffff0000);
        String cached = StudentPhotoCodec.cacheRemotePhoto(context, "../untrusted-uuid", red);
        assertTrue(new File(cached).getCanonicalPath().startsWith(context.getFilesDir().getCanonicalPath() + File.separator));
        Bitmap decoded = BitmapFactory.decodeFile(cached); assertNotNull(decoded); decoded.recycle();
        JsonObject nextPush = new JsonObject(); StudentPhotoCodec.addLocalPhoto(context, cached, nextPush);
        assertEquals(red.get("photo_base64"), nextPush.get("photo_base64"));
        assertEquals(red.get("photo_sha256"), nextPush.get("photo_sha256"));
        assertEquals(cached, StudentPhotoCodec.cacheRemotePhoto(context, "../untrusted-uuid", red));
        assertNotEquals(cached, StudentPhotoCodec.cacheRemotePhoto(context, "../untrusted-uuid", photo(0xff0000ff)));
    }
    @Test public void corruptOrOversizedImageCannotBecomeAnAvatar() throws Exception {
        JsonObject payload = photo(0xffff0000); payload.addProperty("photo_sha256", "wrong");
        assertThrows(IllegalArgumentException.class, () -> StudentPhotoCodec.cacheRemotePhoto(context, "student", payload));
        payload.addProperty("photo_base64", new String(new char[400000]).replace('\0', 'A'));
        assertThrows(IllegalArgumentException.class, () -> StudentPhotoCodec.cacheRemotePhoto(context, "student", payload));
        assertNull(StudentPhotoCodec.cacheRemotePhoto(context, "student", new JsonObject()));
    }
    @Test public void pullReplacesForeignPathAndDoesNotEnqueueAnotherUpload() throws Exception {
        DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
        try {
            JsonObject payload = photo(0xff00ff00);
            payload.addProperty("student_id", "PHOTO"); payload.addProperty("full_name", "Photo Test");
            payload.addProperty("photo_path", "/a-different-phone/avatar.jpg");
            SyncChange row = new SyncChange("photo", "photo", "students", "INSERT", payload, 1000); row.setSeq(1L);
            SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
            repo.applyPulledChanges(Collections.singletonList(row), 1);
            try (android.database.Cursor c = DatabaseHelper.getInstance(context).getReadableDatabase().rawQuery(
                    "SELECT photo_path FROM students WHERE student_id='PHOTO'", null)) {
                assertTrue(c.moveToFirst()); assertTrue(new File(c.getString(0)).isFile());
                assertNotEquals("/a-different-phone/avatar.jpg", c.getString(0));
            }
            assertEquals(0, repo.getPendingCount());
        } finally { DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db"); }
    }
    @Test public void legacyAvatarRepairDoesNotTouchTheFaceVectorOrProfileFields() throws Exception {
        DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db");
        try {
            DatabaseHelper helper = DatabaseHelper.getInstance(context);
            String path = StudentPhotoCodec.cacheRemotePhoto(context, "source", photo(0xffff0000));
            byte[] vector = new byte[768]; vector[3] = 0x3f;
            helper.applyRemote(() -> helper.getWritableDatabase().execSQL(
                    "INSERT INTO students(student_id,full_name,uuid,embedding,photo_path) VALUES(?,?,?,?,?)",
                    new Object[]{"PHOTO", "Local Name", "photo", vector, path}));
            JsonObject remote = new JsonObject(); remote.addProperty("student_id", "PHOTO");
            SyncChange row = new SyncChange("photo", "photo", "students", "UPDATE", remote, 1000);
            SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
            repo.prepareMediaRecovery(Collections.singletonMap("photo", row), false, true);
            assertEquals(1, repo.getPendingCount());
            JsonObject patch = repo.getPendingChanges(10).get(0).getPayload();
            assertTrue(patch.has("photo_base64")); assertFalse(patch.has("face_embedding"));
            assertFalse(patch.has("full_name"));
            try (android.database.Cursor c = helper.getReadableDatabase().rawQuery("SELECT embedding FROM students WHERE student_id='PHOTO'", null)) {
                assertTrue(c.moveToFirst()); assertArrayEquals(vector, c.getBlob(0));
            }
        } finally { DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db"); }
    }
}
