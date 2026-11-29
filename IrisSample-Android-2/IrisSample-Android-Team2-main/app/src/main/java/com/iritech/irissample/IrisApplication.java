package com.iritech.irissample;

import android.app.Activity;
import android.app.Application;
import android.content.pm.ApplicationInfo;
import android.os.Build;
import android.os.StrictMode;
import android.os.Bundle;
import android.view.View;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;

/** Apply system bar/keyboard insets to the existing layouts on edge-to-edge Android. */
public class IrisApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        androidx.appcompat.app.AppCompatDelegate.setCompatVectorFromResourcesEnabled(true);
        AccessPolicy.restoreSession(this);
        if (new com.iritech.irissample.sync.data.AndroidSyncPrefs(this).isAccountTransitionPending()) {
            AccessPolicy.clearSession(this);
        }
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            StrictMode.setVmPolicy(new StrictMode.VmPolicy.Builder()
                    .detectLeakedSqlLiteObjects()
                    .detectLeakedClosableObjects()
                    .penaltyLog()
                    .build());
        }
        registerActivityLifecycleCallbacks(new ActivityLifecycleCallbacks() {
            @Override public void onActivityResumed(Activity activity) {
                if (!(activity instanceof LoginActivity) && !(activity instanceof ServerSettingsActivity)) {
                    SyncWorkScheduler.triggerForegroundSyncIfServerMode(activity);
                }
            }
            @Override public void onActivityCreated(Activity activity, Bundle state) { }
            @Override public void onActivityStarted(Activity activity) { }
            @Override public void onActivityPaused(Activity activity) { }
            @Override public void onActivityStopped(Activity activity) { }
            @Override public void onActivitySaveInstanceState(Activity activity, Bundle state) { }
            @Override public void onActivityDestroyed(Activity activity) { }
        });
        if (Build.VERSION.SDK_INT < 35) return;
        registerActivityLifecycleCallbacks(new ActivityLifecycleCallbacks() {
            @Override public void onActivityCreated(Activity activity, Bundle state) {
                WindowCompat.setDecorFitsSystemWindows(activity.getWindow(), false);
                View content = activity.findViewById(android.R.id.content);
                int left = content.getPaddingLeft(), top = content.getPaddingTop();
                int right = content.getPaddingRight(), bottom = content.getPaddingBottom();
                ViewCompat.setOnApplyWindowInsetsListener(content, (view, windowInsets) -> {
                    Insets insets = windowInsets.getInsets(WindowInsetsCompat.Type.systemBars()
                            | WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime());
                    view.setPadding(left + insets.left, top + insets.top,
                            right + insets.right, bottom + insets.bottom);
                    return WindowInsetsCompat.CONSUMED;
                });
                content.post(() -> ViewCompat.requestApplyInsets(content));
            }
            @Override public void onActivityStarted(Activity a) { }
            @Override public void onActivityResumed(Activity a) { }
            @Override public void onActivityPaused(Activity a) { }
            @Override public void onActivityStopped(Activity a) { }
            @Override public void onActivitySaveInstanceState(Activity a, Bundle b) { }
            @Override public void onActivityDestroyed(Activity a) { }
        });
    }
}
