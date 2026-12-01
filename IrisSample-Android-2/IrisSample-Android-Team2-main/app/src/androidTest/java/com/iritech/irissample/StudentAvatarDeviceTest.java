package com.iritech.irissample;

import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.auth.*;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.*;
import com.iritech.irissample.sync.data.*;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;
import org.junit.*;
import org.junit.runner.RunWith;
import java.io.File;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

/** Opt-in real-server check usable against the installed app without clearing its data. */
@RunWith(AndroidJUnit4.class)
public class StudentAvatarDeviceTest {
    @Test public void avatarIsLocalRenderableAndNoLeaksLauncherExists() throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        Bundle args = InstrumentationRegistry.getArguments();
        Assume.assumeTrue("Pass server_url and student_id", args.containsKey("server_url") && args.containsKey("student_id"));
        AndroidSyncPrefs prefs = new AndroidSyncPrefs(context);
        String url = args.getString("server_url");
        assertTrue("Configure server through the app before running this check",
                prefs.getServerUrl().isEmpty() || prefs.getServerUrl().equals(url));
        prefs.setServerMode(true); prefs.setServerUrl(url);
        AuthRepository auth = new AuthRepository(context);
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<MeResponse.AdminInfo> account = new AtomicReference<>();
        String email = args.getString("email", "admin@hkdn.edu.vn"), password = args.getString("password", "admin123");
        auth.login(email, password, new AuthRepository.LoginCallback() {
            public void onSuccess(LoginResponse ignored) {
                auth.getCurrentUser(new AuthRepository.MeCallback() {
                    public void onSuccess(MeResponse response) { account.set(response.admin); done.countDown(); }
                    public void onError(String ignored) { done.countDown(); }
                });
            }
            public void onError(String ignored) { done.countDown(); }
        });
        assertTrue(done.await(45, TimeUnit.SECONDS)); assertNotNull("Server login failed", account.get());
        ServerSessionCoordinator.login(context, account.get(), password, auth.getAccessToken(), auth.getRefreshToken(), () -> true);
        AccessPolicy.signIn(email); AccessPolicy.saveSession(context); auth.discard();
        com.iritech.irissample.sync.model.SyncResult result = SyncWorkScheduler.syncNow(context);
        assertTrue(result.getMessage(), result.isSuccess());
        StudentEntity student = FaceRepository.getInstance(context).students().getById(args.getString("student_id"));
        assertNotNull(student); assertNotNull(student.photoPath);
        assertTrue(new File(student.photoPath).isFile());
        assertTrue(student.photoPath.contains("synced-student-photos"));
        Bitmap avatar = BitmapFactory.decodeFile(student.photoPath); assertNotNull(avatar);
        assertTrue(avatar.getWidth() > 0 && avatar.getHeight() > 0); avatar.recycle();
        assertTrue(FaceSimilarityCalculator.isValidEmbedding(student.embedding));
        Intent launcher = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(context.getPackageName());
        java.util.List<android.content.pm.ResolveInfo> entries = context.getPackageManager().queryIntentActivities(launcher, 0);
        assertFalse(entries.isEmpty());
        for (android.content.pm.ResolveInfo entry : entries) {
            assertFalse(entry.activityInfo.name.toLowerCase(java.util.Locale.ROOT).contains("leakcanary"));
            assertNotEquals("Leaks", entry.loadLabel(context.getPackageManager()).toString());
        }
        if ("true".equals(args.getString("open_profile"))) {
            Intent profile = new Intent(context, AddStudentActivity.class);
            profile.putExtra("student_id", student.studentId);
            profile.putExtra("USER_EMAIL", email);
            java.util.concurrent.atomic.AtomicBoolean rendered = new java.util.concurrent.atomic.AtomicBoolean();
            try (androidx.test.core.app.ActivityScenario<AddStudentActivity> activity = androidx.test.core.app.ActivityScenario.launch(profile)) {
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
                while (!rendered.get() && System.nanoTime() < deadline) {
                    activity.onActivity(screen -> {
                        android.widget.ImageView view = screen.findViewById(R.id.imgAvatar);
                        android.widget.EditText name = screen.findViewById(R.id.edtStudentName);
                        rendered.set(view.getDrawable() instanceof android.graphics.drawable.BitmapDrawable
                                && student.fullName.equals(name.getText().toString()));
                    });
                    Thread.sleep(100);
                }
                assertTrue("Synced avatar must be visible in the actual student profile", rendered.get());
                Bitmap proof = InstrumentationRegistry.getInstrumentation().getUiAutomation().takeScreenshot();
                if (proof != null) {
                    try (java.io.FileOutputStream out = new java.io.FileOutputStream(new File(context.getFilesDir(), "avatar-profile-proof.png"))) {
                        proof.compress(Bitmap.CompressFormat.PNG, 100, out);
                    } finally { proof.recycle(); }
                }
            }
        }
        android.util.Log.i("AVATAR_QA", "PASS student=" + student.studentId + " local_avatar=true embedding_bytes=768 launchers=" + entries.size());
    }
}
