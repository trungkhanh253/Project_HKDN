package com.iritech.irissample.auth;

import android.content.Context;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;

/** Token destination: persisted sessions or an uncommitted login attempt. */
public interface AuthTokenStore {
    String getAuthToken();
    String getRefreshToken();
    void setAuthToken(String token);
    void setRefreshToken(String token);
    void clearAuthSession();

    static AuthTokenStore persisted(Context context) {
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        long generation = prefs.getSessionGeneration();
        String server = prefs.getServerUrl();
        return new AuthTokenStore() {
            private boolean current() { return generation == prefs.getSessionGeneration() && server.equals(prefs.getServerUrl()); }
            public String getAuthToken() { return current() ? prefs.getAuthToken() : ""; }
            public String getRefreshToken() { return current() ? prefs.getRefreshToken() : ""; }
            public void setAuthToken(String token) { synchronized (AndroidSyncPrefs.class) { if (current()) prefs.setAuthToken(token); } }
            public void setRefreshToken(String token) { synchronized (AndroidSyncPrefs.class) { if (current()) prefs.setRefreshToken(token); } }
            public void clearAuthSession() { synchronized (AndroidSyncPrefs.class) { if (current()) prefs.clearAuthSession(); } }
        };
    }

    final class Memory implements AuthTokenStore {
        private volatile String access, refresh;
        public String getAuthToken() { return access; }
        public String getRefreshToken() { return refresh; }
        public void setAuthToken(String token) { access = token; }
        public void setRefreshToken(String token) { refresh = token; }
        public void clearAuthSession() { access = null; refresh = null; }
    }
}
