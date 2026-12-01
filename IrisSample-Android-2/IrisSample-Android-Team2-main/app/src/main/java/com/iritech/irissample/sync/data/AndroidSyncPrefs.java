package com.iritech.irissample.sync.data;

import android.content.Context;
import android.content.SharedPreferences;
import android.provider.Settings;

/**
 * Lớp lưu cấu hình thật trên Android sử dụng SharedPreferences
 */
public class AndroidSyncPrefs implements ISyncPrefs {
    private static final String PREF_NAME = "attendance_sync_preferences";
    private static final String KEY_LAST_SEQ = "key_last_seq";
    private static final String KEY_LAST_SYNC_TIME = "key_last_sync_time";
    private static final String KEY_SERVER_URL = "key_server_url";
    private static final String KEY_AUTH_TOKEN = "key_auth_token";
    private static final String KEY_SERVER_MODE = "key_server_mode";
    private static final String KEY_INITIAL_IMPORT_DONE = "key_initial_import_done";
    private static final String KEY_SERVER_ACCOUNT_ID = "key_server_account_id";
    private static final String KEY_SCOPE_SIGNATURE = "key_scope_signature";
    private static final String KEY_SCOPE_INVALID = "key_scope_invalid";

    private static final String KEY_AUTO_SYNC = "key_auto_sync";

    private final SharedPreferences prefs;
    private final String deviceId;

    public AndroidSyncPrefs(Context context) {
        Context appCtx = context.getApplicationContext();
        this.prefs = appCtx.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE);

        String id = null;
        try {
            id = Settings.Secure.getString(appCtx.getContentResolver(), Settings.Secure.ANDROID_ID);
        } catch (Exception ignored) {
        }
        this.deviceId = (id != null && !id.isEmpty()) ? id : "android_unknown_device";
    }

    @Override
    public long getLastSeq() {
        return prefs.getLong(KEY_LAST_SEQ, 0L);
    }

    @Override
    public void setLastSeq(long seq) {
        prefs.edit().putLong(KEY_LAST_SEQ, seq).apply();
    }

    @Override
    public long getLastSyncTime() {
        return prefs.getLong(KEY_LAST_SYNC_TIME, 0L);
    }

    @Override
    public void setLastSyncTime(long timestampMs) {
        prefs.edit().putLong(KEY_LAST_SYNC_TIME, timestampMs).apply();
    }

    @Override
    public String getServerUrl() {
        return prefs.getString(KEY_SERVER_URL, "");
    }

    @Override
    public void setServerUrl(String url) {
        prefs.edit().putString(KEY_SERVER_URL, url).apply();
    }

    @Override
    public String getAuthToken() {
        return prefs.getString(KEY_AUTH_TOKEN, "");
    }

    @Override
    public void setAuthToken(String token) {
        prefs.edit().putString(KEY_AUTH_TOKEN, token).apply();
    }

    @Override
    public boolean isServerMode() {
        return prefs.getBoolean(KEY_SERVER_MODE, false);
    }

    @Override
    public void setServerMode(boolean enabled) {
        prefs.edit().putBoolean(KEY_SERVER_MODE, enabled).apply();
    }

    public boolean isInitialImportDone() {
        // Existing Server Mode installations have already imported their local data.
        return prefs.getBoolean(KEY_INITIAL_IMPORT_DONE, isServerMode());
    }

    public void setInitialImportDone(boolean done) {
        prefs.edit().putBoolean(KEY_INITIAL_IMPORT_DONE, done).apply();
    }

    public String getServerAccountId() {
        return prefs.getString(KEY_SERVER_ACCOUNT_ID, null);
    }

    public void setServerAccountId(String adminId) {
        prefs.edit().putString(KEY_SERVER_ACCOUNT_ID, adminId).apply();
    }

    public String getScopeSignature() {
        return prefs.getString(KEY_SCOPE_SIGNATURE, null);
    }

    public void setScopeSignature(String signature) {
        prefs.edit().putString(KEY_SCOPE_SIGNATURE, signature).apply();
    }

    public boolean isScopeInvalid() {
        return prefs.getBoolean(KEY_SCOPE_INVALID, false);
    }

    public void setScopeInvalid(boolean invalid) {
        prefs.edit().putBoolean(KEY_SCOPE_INVALID, invalid).apply();
    }

    @Override
    public String getDeviceId() {
        return deviceId;
    }


    public boolean isAutoSyncEnabled() {
        return prefs.getBoolean(KEY_AUTO_SYNC, false);
    }

    public void setAutoSyncEnabled(boolean enabled) {
        prefs.edit()
                .putBoolean(KEY_AUTO_SYNC, enabled)
                .apply();
    }


    public String getRefreshToken() {
        return prefs.getString("refresh_token", "");
    }

    public void setRefreshToken(String token) {
        prefs.edit()
                .putString("refresh_token", token)
                .apply();
    }

    /** Publish a fully verified login in a single preferences edit. */
    public boolean saveServerLogin(String access, String refresh, String accountId) {
        synchronized (AndroidSyncPrefs.class) {
        String oldAccess = getAuthToken(), oldRefresh = getRefreshToken(), oldAccount = getServerAccountId();
        long oldGeneration = getSessionGeneration();
        boolean oldAutoSync = isAutoSyncEnabled();
        if (prefs.edit().putString(KEY_AUTH_TOKEN, access).putString("refresh_token", refresh)
                .putString(KEY_SERVER_ACCOUNT_ID, accountId).putBoolean(KEY_AUTO_SYNC, true)
                .putLong("session_generation", getSessionGeneration() + 1).commit()) return true;
        prefs.edit().putString(KEY_AUTH_TOKEN, oldAccess).putString("refresh_token", oldRefresh)
                .putString(KEY_SERVER_ACCOUNT_ID, oldAccount).putBoolean(KEY_AUTO_SYNC, oldAutoSync)
                .putLong("session_generation", oldGeneration).commit();
        return false;
        }
    }

    public long getSessionGeneration() { return prefs.getLong("session_generation", 0); }

    public void restoreServerSession(String access, String refresh, String account, boolean autoSync) {
        synchronized (AndroidSyncPrefs.class) {
            if (!prefs.edit().putString(KEY_AUTH_TOKEN, access).putString("refresh_token", refresh)
                    .putString(KEY_SERVER_ACCOUNT_ID, account).putBoolean(KEY_AUTO_SYNC, autoSync)
                    .putLong("session_generation", getSessionGeneration() + 1).commit())
                throw new IllegalStateException("Cannot restore previous session");
        }
    }

    private String faceRecoveryKey() {
        return "face_sync_v1:" + getServerUrl() + ":" + getServerAccountId();
    }
    public boolean isFaceSyncPrepared() { return prefs.getBoolean(faceRecoveryKey(), false); }
    private String photoRecoveryKey() { return "photo_sync_v1:" + getServerUrl() + ":" + getServerAccountId(); }
    public boolean isPhotoSyncPrepared() { return prefs.getBoolean(photoRecoveryKey(), false); }
    public void markPhotoSyncPrepared() {
        if (!prefs.edit().putBoolean(photoRecoveryKey(), true).putLong(KEY_LAST_SEQ, 0).commit())
            throw new IllegalStateException("Cannot persist avatar recovery state");
    }
    public void markFaceSyncPrepared() {
        if (!prefs.edit().putBoolean(faceRecoveryKey(), true).putLong(KEY_LAST_SEQ, 0).commit())
            throw new IllegalStateException("Cannot persist face recovery state");
    }
    public boolean isAccountTransitionPending() { return prefs.getBoolean("account_transition_pending", false); }
    public void setAccountTransitionPending(boolean value) {
        if (!prefs.edit().putBoolean("account_transition_pending", value).commit())
            throw new IllegalStateException("Cannot persist account transition");
    }

    public void clearAuthSession() {
        synchronized (AndroidSyncPrefs.class) {
        prefs.edit()
                .remove(KEY_AUTH_TOKEN)
                .remove("refresh_token")
                .putLong("session_generation", getSessionGeneration() + 1).commit();
        }
    }


}
