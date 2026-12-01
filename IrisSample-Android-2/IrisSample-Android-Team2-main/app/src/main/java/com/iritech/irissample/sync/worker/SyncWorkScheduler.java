package com.iritech.irissample.sync.worker;

import android.app.Activity;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import androidx.work.BackoffPolicy;
import androidx.work.Constraints;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.ExistingWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.OneTimeWorkRequest;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;
import com.google.gson.JsonObject;
import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.sync.api.RetrofitSyncApi;
import com.iritech.irissample.sync.api.SyncApi;
import com.iritech.irissample.sync.api.SyncApiFactory;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.ISyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.data.SyncRepository;
import com.iritech.irissample.sync.manager.SyncManager;
import com.iritech.irissample.sync.model.SyncResult;
import com.iritech.irissample.sync.util.AndroidLogger;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import retrofit2.Response;

/**
 * Tiện ích điều phối lịch trình WorkManager cho ứng dụng
 * Đảm bảo:
 * 1. Định kỳ 15 phút, constraint có mạng (NetworkType.CONNECTED), KEEP tránh trùng lịch.
 * 2. Backoff Exponential 30s khi lỗi có thể thử lại (Network, Server).
 * 3. Sync tay dùng OneTimeWorkRequest với APPEND_OR_REPLACE, KHÔNG BAO GIỜ gọi sync() trên Main Thread.
 * 4. cancelAllSync() an toàn, không ném exception nếu SyncManager/WorkManager chưa khởi tạo.
 */
public class SyncWorkScheduler {

    private static final String TAG = "SyncWorkScheduler";
    public static final String PERIODIC_WORK_NAME = "AttendancePeriodicSyncWork";
    public static final String ONE_TIME_WORK_NAME = "AttendanceImmediateSyncWork";

    private static SyncRepository sCustomRepository = null;

    static synchronized Long checkServerScope(Context context) {
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        if (!prefs.isServerMode() || prefs.getAuthToken() == null
                || prefs.getAuthToken().trim().isEmpty()) return null;
        try {
            SyncApiFactory.initialize(context);
            Response<JsonObject> response = SyncApiFactory.createService(prefs).getSyncStatus().execute();
            if (response.code() == 404) return null;
            if (!response.isSuccessful() || response.body() == null) {
                throw new IllegalStateException("Server /sync/status returned HTTP " + response.code());
            }
            JsonObject status = response.body();
            if (status.has("student_face_sync_version") && status.get("student_face_sync_version").getAsInt() >= 1) {
                FaceSyncRecovery.prepare(prefs, new SQLiteSyncRepository(context),
                        status.has("student_photo_sync_version") && status.get("student_photo_sync_version").getAsInt() >= 1);
            }
            if (status.has("scope_signature") && !status.get("scope_signature").isJsonNull()) {
                applyScopeSignature(context, prefs, new SQLiteSyncRepository(context),
                        status.get("scope_signature").getAsString());
            }
            return status.has("latest_seq") && !status.get("latest_seq").isJsonNull()
                    ? status.get("latest_seq").getAsLong() : null;
        } catch (Exception e) {
            Log.w(TAG, "Cannot check /sync/status: " + e.getMessage());
            throw new IllegalStateException("Cannot reconcile server scope", e);
        }
    }

    static void applyScopeSignature(Context context, AndroidSyncPrefs prefs,
                                    SQLiteSyncRepository repo, String scope) {
        String previous = prefs.getScopeSignature();
        if (previous == null) {
            prefs.setScopeSignature(scope);
            return;
        }
        if (previous.equals(scope)) {
            if (prefs.isScopeInvalid()) prefs.setScopeInvalid(false);
            return;
        }
        SyncManager active = SyncManager.getInstanceOrNull();
        if (repo.getPendingCount() > 0 || repo.getFailedCount() > 0
                || active != null && active.isSyncingNow()) {
            prefs.setScopeInvalid(true);
            return;
        }
        // clearServerCache also deletes the outbox, so only call it after every change was sent.
        DatabaseHelper.getInstance(context).clearServerCache();
        prefs.setLastSeq(0);
        prefs.setLastSyncTime(0);
        prefs.setScopeSignature(scope);
        prefs.setScopeInvalid(false);
    }

    static synchronized SyncResult syncWithScope(Context context, SyncManager manager) {
        try {
        if (new AndroidSyncPrefs(context).isAccountTransitionPending())
            return SyncResult.error(SyncResult.ErrorType.AUTH_ERROR, "Vui lòng hoàn tất đăng nhập lại.");
        checkServerScope(context);
        SyncResult result = manager.sync();
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        if (prefs.isScopeInvalid()) {
            checkServerScope(context);
            if (!prefs.isScopeInvalid()) result = manager.sync();
        }
        return result;
        } catch (RuntimeException failure) {
            return SyncResult.error(SyncResult.ErrorType.NETWORK_ERROR, "Không thể kiểm tra và khôi phục dữ liệu đồng bộ. Vui lòng thử lại.");
        }
    }

    public static synchronized SyncResult syncNow(Context context) {
        return syncWithScope(context, initDefaultSyncManager(context));
    }

    /**
     * Cho phép cấu hình SyncRepository (Chỉ dùng cho Unit Test hoặc Mocking).
     * Khi Android 1 hoàn tất SqliteSyncRepository, repo thật sẽ được gắn vào initDefaultSyncManager.
     */
    @androidx.annotation.VisibleForTesting
    public static synchronized void setCustomRepository(SyncRepository repository) {
        sCustomRepository = repository;
    }

    /**
     * Khởi tạo SyncManager mặc định (Fallback an toàn khi WorkManager chạy sau khi hệ thống boot)
     * Đồng bộ hóa (synchronized) để chống race condition giữa PeriodicWorker và OneTimeWorker.
     */
    public static synchronized SyncManager initDefaultSyncManager(Context context) {
        try {
            return SyncManager.getInstance();

        } catch (IllegalStateException ignored) {

            Context appCtx = context.getApplicationContext();
            SyncApiFactory.initialize(appCtx);

            // 1. Đọc cấu hình Server Mode, URL và JWT
            ISyncPrefs prefs = new AndroidSyncPrefs(appCtx);

            // 2. Khởi tạo API Flask
            SyncApi api = new RetrofitSyncApi(prefs);

            // 3. Sử dụng SQLiteSyncRepository thật
            SyncRepository repo = sCustomRepository;

            if (repo == null) {
                repo = new SQLiteSyncRepository(appCtx);
            }

            // 4. Khởi tạo SyncManager
            SyncManager manager = new SyncManager(
                    api,
                    repo,
                    prefs,
                    new AndroidLogger()
            );

            // 5. Lưu instance dùng chung
            SyncManager.initialize(manager);

            Log.d(TAG, "Đã khởi tạo SyncManager với SQLiteSyncRepository thành công.");

            return manager;
        }
    }

    /**
     * BẬT LỊCH ĐỒNG BỘ ĐỊNH KỲ (15 phút/lần, ràng buộc CÓ MẠNG)
     * Sử dụng ExistingPeriodicWorkPolicy.KEEP để nếu đã có lịch thì giữ nguyên, không tạo trùng.
     * Backoff Exponential 30s cho các lần retry.
     */
    public static void schedulePeriodicSync(Context context) {
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();

        PeriodicWorkRequest periodicRequest = new PeriodicWorkRequest.Builder(
                SyncWorker.class, 15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build();

        WorkManager.getInstance(context.getApplicationContext()).enqueueUniquePeriodicWork(
                PERIODIC_WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                periodicRequest
        );

        Log.d(TAG, "Đã lên lịch đồng bộ định kỳ 15 phút/lần (Chỉ chạy khi có mạng, Backoff 30s).");
    }

    /**
     * KÍCH HOẠT ĐỒNG BỘ TAY (SYNC NGAY)
     * Chạy trên luồng nền của WorkManager bằng OneTimeWorkRequest, TUYỆT ĐỐI không block Main Thread.
     * Sử dụng ExistingWorkPolicy.APPEND_OR_REPLACE để không làm gián đoạn lượt sync đang diễn ra.
     */
    public static java.util.UUID triggerImmediateSync(Context context) {
        Constraints constraints = new Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build();

        OneTimeWorkRequest oneTimeRequest = new OneTimeWorkRequest.Builder(SyncWorker.class)
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build();

        WorkManager.getInstance(context.getApplicationContext()).enqueueUniqueWork(
                ONE_TIME_WORK_NAME,
                ExistingWorkPolicy.APPEND_OR_REPLACE,
                oneTimeRequest
        );

        return oneTimeRequest.getId();
    }

    /**
     * HỦY TOÀN BỘ TIẾN TRÌNH ĐỒNG BỘ VÀ ABORT TIẾN TRÌNH HIỆN TẠI
     * Gọi khi người dùng chuyển sang Standalone Mode hoặc đăng xuất.
     * An toàn tuyệt đối không gây crash nếu SyncManager chưa được khởi tạo.
     */
    public static void cancelAllSync(Context context) {
        if (context != null) {
            try {
                WorkManager wm = WorkManager.getInstance(context.getApplicationContext());
                wm.cancelUniqueWork(PERIODIC_WORK_NAME);
                wm.cancelUniqueWork(ONE_TIME_WORK_NAME);
            } catch (Exception e) {
                Log.w(TAG, "WorkManager chưa sẵn sàng hoặc không thể hủy: " + e.getMessage());
            }
        }

        SyncManager m = SyncManager.getInstanceOrNull();
        if (m != null && m.isSyncingNow()) {
            m.abortCurrentSync();
        }

    }

    private static final long FOREGROUND_POLL_INTERVAL_MS = 30_000L;
    private static Handler sMainHandler;
    private static final ExecutorService sPollExecutor = Executors.newSingleThreadExecutor();
    private static volatile Runnable sCurrentPollTask = null;

    /**
     * Kích hoạt đồng bộ ngay nếu đang ở Server Mode và đã có JWT Token.
     */
    public static synchronized void triggerSyncIfServerMode(Context context) {
        if (context == null) return;
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context.getApplicationContext());
        String token = prefs.getAuthToken();
        if (prefs.isServerMode() && token != null && !token.trim().isEmpty()) {
            sLastForegroundSyncMs = SystemClock.elapsedRealtime();
            triggerImmediateSync(context.getApplicationContext());
        }
    }

    private static long sLastForegroundSyncMs;

    public static synchronized void triggerForegroundSyncIfServerMode(Context context) {
        long now = SystemClock.elapsedRealtime();
        if (sLastForegroundSyncMs != 0 && now - sLastForegroundSyncMs < 10_000L) {
            return;
        }
        if (context == null) return;
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context.getApplicationContext());
        String token = prefs.getAuthToken();
        if (prefs.isServerMode() && token != null && !token.trim().isEmpty()) {
            sLastForegroundSyncMs = now;
            triggerImmediateSync(context.getApplicationContext());
        }
    }

    /**
     * Bắt đầu chu trình đồng bộ tự động khi màn hình đang mở (Task 21):
     * - Chạy ngay khi mở màn hình (hoặc quay lại sau khi Thêm/Sửa/Xóa).
     * - Tự động kiểm tra /api/v1/sync/status mỗi 30 giây khi màn hình đang mở.
     * - Nếu có thay đổi cục bộ (pending > 0) hoặc server có dữ liệu mới (latest_seq > last_seq),
     *   thực thi sync() và gọi onUiRefresh trên Main Thread để cập nhật danh sách SQLite lên UI.
     */
    public static void startForegroundAutoSync(final Activity activity, final Runnable onUiRefresh) {
        stopForegroundAutoSync();
        if (activity == null) return;
        final java.lang.ref.WeakReference<Activity> activityRef = new java.lang.ref.WeakReference<>(activity);
        final java.lang.ref.WeakReference<Runnable> refreshRef = onUiRefresh != null ? new java.lang.ref.WeakReference<>(onUiRefresh) : null;
        sMainHandler = new Handler(Looper.getMainLooper());
        final Context appCtx = activity.getApplicationContext();
        final long[] lastDisplayedSeq = {new SQLiteSyncRepository(appCtx).getLastSeq()};

        sCurrentPollTask = new Runnable() {
            @Override
            public void run() {
                Activity act = activityRef.get();
                if (sCurrentPollTask != this || act == null || act.isFinishing() || act.isDestroyed()) {
                    return;
                }
                final Runnable pollTask = this;
                sPollExecutor.execute(new Runnable() {
                    @Override
                    public void run() {
                        try {
                            if (sCurrentPollTask != pollTask) return;
                            AndroidSyncPrefs prefs = new AndroidSyncPrefs(appCtx);
                            String token = prefs.getAuthToken();
                            if (!prefs.isServerMode() || token == null || token.trim().isEmpty()) {
                                return;
                            }
                            SyncApiFactory.initialize(appCtx);
                            SQLiteSyncRepository repo = new SQLiteSyncRepository(appCtx);
                            boolean shouldSync = repo.getPendingCount() > 0
                                    || repo.hasDueFailedChanges() || repo.getLastSeq() == 0;

                            String previousScope = prefs.getScopeSignature();
                            Long latestSeq = checkServerScope(appCtx);
                            if (!java.util.Objects.equals(previousScope, prefs.getScopeSignature())) {
                                lastDisplayedSeq[0] = -1;
                            }
                            if (latestSeq != null && latestSeq > repo.getLastSeq()) shouldSync = true;
                            if (repo.getLastSeq() == 0) shouldSync = true;
                            if (prefs.isScopeInvalid()) lastDisplayedSeq[0] = -1;
                            if (shouldSync) {
                                SyncManager manager = initDefaultSyncManager(appCtx);
                                SyncResult result = syncWithScope(appCtx, manager);
                                if (result != null && result.getPushedCount() > 0) {
                                    // Local writes can change visible rows without advancing the pull cursor.
                                    lastDisplayedSeq[0] = -1;
                                }
                            }
                            if (prefs.isScopeInvalid()) {
                                Activity curAct = activityRef.get();
                                if (curAct != null && !curAct.isFinishing() && !curAct.isDestroyed()) {
                                    curAct.runOnUiThread(() -> {
                                        if (sCurrentPollTask == pollTask && !curAct.isFinishing()
                                                && !curAct.isDestroyed()) curAct.finish();
                                    });
                                }
                                return;
                            }
                            long currentSeq = repo.getLastSeq();
                            if (currentSeq != lastDisplayedSeq[0] && sCurrentPollTask == pollTask) {
                                lastDisplayedSeq[0] = currentSeq;
                                if (onUiRefresh != null) {
                                    Activity curAct = activityRef.get();
                                    if (curAct != null && !curAct.isFinishing() && !curAct.isDestroyed()) {
                                        curAct.runOnUiThread(() -> {
                                            if (sCurrentPollTask == pollTask && !curAct.isFinishing()
                                                    && !curAct.isDestroyed()) onUiRefresh.run();
                                        });
                                    }
                                }
                            }
                        } catch (Exception e) {
                            Log.w(TAG, "Lỗi trong chu trình auto-sync nền: " + e.getMessage());
                        }
                    }
                });
                sMainHandler.postDelayed(this, FOREGROUND_POLL_INTERVAL_MS);
            }
        };
        sMainHandler.post(sCurrentPollTask);
    }

    /**
     * Dừng chu trình tự động kéo 30s khi rời màn hình (onPause).
     */
    public static void stopForegroundAutoSync() {
        if (sCurrentPollTask != null) {
            if (sMainHandler != null) sMainHandler.removeCallbacks(sCurrentPollTask);
            sCurrentPollTask = null;
        }
    }
}
