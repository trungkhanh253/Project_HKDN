package com.iritech.irissample;

import android.content.Context;
import android.database.Cursor;
import com.iritech.irissample.auth.MeResponse;
import com.iritech.irissample.sync.api.SyncApiFactory;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;

/** Serializes session publication with every server sync. No old outbox crosses identities. */
final class ServerSessionCoordinator {
    interface CurrentAttempt { boolean isCurrent(); }
    private ServerSessionCoordinator() { }

    private static boolean needsUpload(Context context, AndroidSyncPrefs prefs) {
        SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
        if (repo.getPendingCount() > 0 || repo.getFailedCount() > 0) return true;
        if (!prefs.isFaceSyncPrepared() || !prefs.isPhotoSyncPrepared()) {
            try (Cursor c = DatabaseHelper.getInstance(context).getReadableDatabase().rawQuery(
                    "SELECT 1 FROM students WHERE embedding IS NOT NULL OR photo_path IS NOT NULL LIMIT 1", null)) {
                return c.moveToFirst();
            }
        }
        return false;
    }

    private static void drain(Context context, AndroidSyncPrefs prefs, String failureMessage) {
        if (!needsUpload(context, prefs)) return;
        if (prefs.getAuthToken().isEmpty()) throw new IllegalStateException(failureMessage);
        SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
        repo.retryFailedChanges();
        if (!SyncWorkScheduler.syncNow(context).isSuccess()
                || needsUpload(context, prefs)) {
            throw new IllegalStateException(failureMessage);
        }
    }

    static void login(Context context, MeResponse.AdminInfo admin, String password,
                      String access, String refresh, CurrentAttempt current) {
        synchronized (SyncWorkScheduler.class) {
            AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
            DatabaseHelper helper = DatabaseHelper.getInstance(context);
            String previous = prefs.getServerAccountId();
            boolean reset = previous != null && !previous.equals(admin.adminId)
                    || prefs.isScopeInvalid() || prefs.isAccountTransitionPending();
            if (reset && !prefs.isAccountTransitionPending()) {
                drain(context, prefs, "Hãy đăng nhập tài khoản cũ và đồng bộ hết dữ liệu trước khi đổi tài khoản.");
            }
            if (!current.isCurrent()) return;
            String oldScope = prefs.getScopeSignature();
            boolean oldInvalid = prefs.isScopeInvalid();
            String oldAccess = prefs.getAuthToken(), oldRefresh = prefs.getRefreshToken();
            boolean oldAuto = prefs.isAutoSyncEnabled();
            if (reset) prefs.setAccountTransitionPending(true);
            try {
                helper.applyRemote(() -> {
                    if (reset) {
                        SQLiteSyncRepository repo = new SQLiteSyncRepository(context);
                        if (repo.getPendingCount() != 0 || repo.getFailedCount() != 0)
                            throw new IllegalStateException("Còn dữ liệu chưa đồng bộ.");
                        helper.clearServerCache();
                        prefs.setServerAccountId(null);
                        prefs.setScopeInvalid(false);
                    }
                    ServerLoginCache.save(helper, prefs, admin, password);
                    if (!prefs.saveServerLogin(access, refresh, admin.adminId))
                        throw new IllegalStateException("Không thể lưu phiên đăng nhập. Vui lòng thử lại.");
                    android.content.ContentValues identity = new android.content.ContentValues();
                    identity.put("meta_key", "server_account_id");
                    identity.put("meta_value", admin.adminId);
                    helper.getWritableDatabase().insertWithOnConflict("sync_meta", null, identity,
                            android.database.sqlite.SQLiteDatabase.CONFLICT_REPLACE);
                });
                SyncApiFactory.clearCache();
                if (reset) {
                    prefs.setScopeSignature(null);
                    prefs.setLastSeq(0);
                    prefs.setLastSyncTime(0);
                    AccessPolicy.clearSession(context);
                    SyncApiFactory.clearCache();
                    prefs.setAccountTransitionPending(false);
                }
            } catch (RuntimeException failure) {
                prefs.restoreServerSession(oldAccess, oldRefresh, previous, oldAuto);
                SyncApiFactory.clearCache();
                if (reset) {
                    prefs.setServerAccountId(previous);
                    prefs.setScopeSignature(oldScope);
                    prefs.setScopeInvalid(oldInvalid);
                    prefs.setAccountTransitionPending(false);
                }
                throw failure;
            }
        }
    }

    static void logout(Context context) {
        synchronized (SyncWorkScheduler.class) {
            AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
            if (prefs.isServerMode()) {
                drain(context, prefs,
                        "Đồng bộ chưa hoàn tất; dữ liệu được giữ nguyên và bạn vẫn đang đăng nhập. Hãy thử lại sau.");
                prefs.setAutoSyncEnabled(false);
                prefs.clearAuthSession();
                SyncApiFactory.clearCache();
                SyncWorkScheduler.cancelAllSync(context);
            }
            AccessPolicy.clearSession(context);
        }
    }
}
