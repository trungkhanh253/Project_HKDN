package com.iritech.irissample;

import android.content.ContentValues;
import android.content.Context;
import com.iritech.irissample.database.StudentRepository;
import com.iritech.irissample.database.face.FaceDatabase;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import java.io.*;
import java.nio.file.Files;
import java.util.concurrent.*;
import java.util.zip.*;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class CheckinBackupRestoreRobolectricTest {
    private Context context;
    @Before public void setup() { context = RuntimeEnvironment.getApplication(); FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db"); }
    @After public void cleanup() { FaceDatabase.closeInstance(); DatabaseHelper.resetInstance(); context.deleteDatabase("attendance.db"); }
    private void roundTrip(boolean zip) throws Exception {
        String stored = zip ? CheckinCredential.hash("123456") : "123456";
        DatabaseHelper helper = DatabaseHelper.getInstance(context);
        ContentValues row = new ContentValues(); row.put("student_id", "S1"); row.put("full_name", "Student"); row.put("checkin_password", stored);
        helper.getWritableDatabase().insertOrThrow("students", null, row);
        DatabaseHelper.resetInstance();
        File source = context.getDatabasePath("attendance.db");
        File payload = new File(context.getCacheDir(), "qa-backup-payload");
        File encrypted = new File(context.getCacheDir(), "qa-backup.enc");
        try {
            if (zip) {
                try (ZipOutputStream out = new ZipOutputStream(new FileOutputStream(payload))) {
                    out.putNextEntry(new ZipEntry("attendance.db")); Files.copy(source.toPath(), out); out.closeEntry();
                }
            } else Files.copy(source.toPath(), payload.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            assertTrue(EncryptionHelper.encryptFile(payload, encrypted, "backup-password"));
            BackupRestoreHelper backup = new BackupRestoreHelper(context);
            ExecutorService worker = Executors.newSingleThreadExecutor();
            try {
                assertTrue(worker.submit(() -> backup.restoreDatabase(encrypted, "backup-password")).get(60, TimeUnit.SECONDS));
                worker.submit(() -> {
                    StudentRepository repo = new StudentRepository(FaceDatabase.getInstance(context));
                    assertEquals(stored, repo.getById("S1").checkinPassword);
                    assertEquals("Student", DatabaseHelper.getInstance(context).verifyCheckinPassword("S1", "123456"));
                    assertTrue(CheckinCredential.encoded(repo.getById("S1").checkinPassword));
                }).get(60, TimeUnit.SECONDS);
                FaceDatabase.closeInstance();
                assertFalse(worker.submit(() -> backup.restoreDatabase(encrypted, "wrong-password")).get(60, TimeUnit.SECONDS));
                assertFalse(new File(context.getCacheDir(), "temp_restore.dat").exists());
                assertFalse(new File(context.getCacheDir(), "restore_attendance.db").exists());
            } finally { worker.shutdownNow(); }
        } finally { payload.delete(); encrypted.delete(); }
    }
    @Test public void oldEncryptedRawDatabasePreservesLegacyAndUpgradesOnLogin() throws Exception { roundTrip(false); }
    @Test public void encryptedZipPreservesHashWithoutRehashing() throws Exception { roundTrip(true); }
}
