package com.iritech.irissample;

import android.app.Activity;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Application-scoped worker; callbacks must recheck permissions and current selection. */
final class CheckinAuthentication {
    private static final ExecutorService WORKER = Executors.newSingleThreadExecutor();
    interface Result { void complete(String name); }
    static void verify(Activity activity, DatabaseHelper db, String id, String password, Result result) {
        WORKER.execute(() -> {
            String name;
            try { name = db.verifyCheckinPassword(id, password); }
            catch (RuntimeException unavailable) { name = null; }
            final String verified = name;
            activity.runOnUiThread(() -> {
                if (!activity.isDestroyed() && !activity.isFinishing()) result.complete(verified);
            });
        });
    }
}
