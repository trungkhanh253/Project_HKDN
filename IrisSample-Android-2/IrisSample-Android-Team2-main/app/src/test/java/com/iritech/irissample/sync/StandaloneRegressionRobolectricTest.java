package com.iritech.irissample.sync;

import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;

import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.sync.api.MockSyncApi;
import com.iritech.irissample.sync.data.FakeSyncRepository;
import com.iritech.irissample.sync.data.InMemorySyncPrefs;
import com.iritech.irissample.sync.manager.SyncManager;
import com.iritech.irissample.sync.model.SyncResult;
import com.iritech.irissample.sync.util.SyncLogger;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import static org.junit.Assert.*;

/**
 * Unit test kiểm thử hồi quy chế độ Standalone (Nghiệm thu Standalone - Task 12).
 * Đảm bảo khi ở chế độ Standalone, ứng dụng:
 * 1. Hoàn toàn KHÔNG gọi API server.
 * 2. Tất cả thao tác dữ liệu offline (login, sinh viên, môn học, điểm danh) giữ nguyên vẹn.
 */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StandaloneRegressionRobolectricTest {

    private Context context;
    private DatabaseHelper dbHelper;
    private InMemorySyncPrefs inMemoryPrefs;
    private MockSyncApi mockApi;
    private FakeSyncRepository fakeRepo;
    private SyncManager syncManager;

    @Before
    public void setUp() {
        context = RuntimeEnvironment.getApplication();
        context.deleteDatabase("attendance.db");
        dbHelper = new DatabaseHelper(context);

        mockApi = new MockSyncApi();
        fakeRepo = new FakeSyncRepository();
        inMemoryPrefs = new InMemorySyncPrefs();

        // Chế độ Standalone
        inMemoryPrefs.setServerMode(false);
        inMemoryPrefs.setServerUrl(null);
        inMemoryPrefs.setAuthToken(null);

        syncManager = new SyncManager(mockApi, fakeRepo, inMemoryPrefs, new SyncLogger.ConsoleLogger());
    }

    @After
    public void tearDown() {
        if (dbHelper != null) dbHelper.close();
        context.deleteDatabase("attendance.db");
    }

    @Test
    public void testSyncManager_inStandaloneMode_returnsSkippedWithoutCallingApi() {
        SyncResult result = syncManager.sync();

        assertNotNull(result);
        assertTrue(result.isSkipped());
        assertEquals(SyncResult.ErrorType.SKIPPED_STANDALONE, result.getErrorType());
        assertEquals(0, mockApi.getPushCallCount());
        assertEquals(0, mockApi.getPullCallCount());
    }

    @Test
    public void testStandaloneOfflineOperations_workCorrectly() {
        SQLiteDatabase db = dbHelper.getWritableDatabase();

        // 1. Tạo tài khoản Super Admin local
        boolean inserted = dbHelper.insertSuperAdmin("admin@local.com", "admin123", "Quan tri vien", "01/01/1990", "0123456789", "Nam", null, "Desc");
        assertTrue(inserted);

        Cursor cursor = dbHelper.authenticateUser("admin@local.com", "admin123");
        assertNotNull(cursor);
        assertTrue(cursor.moveToFirst());
        String adminId = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ID));
        assertEquals("SUPER_ADMIN", cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE)));
        cursor.close();

        // 2. Thêm môn học offline
        long subResult = dbHelper.createSubject("MH01", "Co so du lieu", "Thu 3 - 7:00 den 9:00", adminId, adminId);
        assertNotEquals(-1, subResult);

        // 3. Thêm sinh viên offline
        db.execSQL("INSERT INTO students(student_id, full_name, email) VALUES('SV100', 'Tran Van B', 'b@sv.com')");

        // 4. Ghi nhận điểm danh offline
        db.execSQL("INSERT INTO checkin_history(student_id, subject_id, checkin_time, checkin_date) " +
                "VALUES('SV100', 'MH01', '07:15', '2026-11-14')");

        try (Cursor c = db.rawQuery("SELECT COUNT(*) FROM checkin_history WHERE student_id='SV100'", null)) {
            assertTrue(c.moveToFirst());
            assertEquals(1, c.getLong(0));
        }
    }
}
