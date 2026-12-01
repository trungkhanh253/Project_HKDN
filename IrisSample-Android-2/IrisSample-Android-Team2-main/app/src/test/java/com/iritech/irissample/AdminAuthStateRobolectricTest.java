package com.iritech.irissample;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import androidx.appcompat.app.AlertDialog;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.shadows.ShadowActivity;
import org.robolectric.shadows.ShadowDialog;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class AdminAuthStateRobolectricTest {
    private static final String EMAIL = "qa_state@example.invalid";

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        assertTrue(db.markFirstLoginComplete(EMAIL));
        AccessPolicy.signIn(EMAIL);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private ActivityController<MainActivity> launchController() {
        Intent intent = new Intent().putExtra("USER_ROLE", "SUPER_ADMIN").putExtra("USER_EMAIL", EMAIL);
        ActivityController<MainActivity> controller = Robolectric.buildActivity(MainActivity.class, intent).setup();
        MainActivity activity = controller.get();
        KeyguardManager keyguard = (KeyguardManager) activity.getSystemService(Activity.KEYGUARD_SERVICE);
        Shadows.shadowOf(keyguard).setIsDeviceSecure(true);
        android.hardware.biometrics.BiometricManager biometric =
                activity.getSystemService(android.hardware.biometrics.BiometricManager.class);
        ((org.robolectric.shadows.ShadowBiometricManager) org.robolectric.shadow.api.Shadow.extract(biometric))
                .setCanAuthenticate(false);
        return controller;
    }

    private MainActivity launch() {
        return launchController().get();
    }

    private ShadowActivity.IntentForResult nextCredentialRequest(MainActivity activity) {
        ShadowActivity.IntentForResult next;
        while ((next = Shadows.shadowOf(activity).getNextStartedActivityForResult()) != null) {
            if (next.requestCode == 6) return next;
        }
        return null;
    }

    @Test public void secureDeviceRequestsPinAndCancellationAllowsFreshAttempt() {
        MainActivity activity = launch();
        assertTrue(activity.findViewById(R.id.cardQuanLyAdmin).performClick());
        assertNotNull(nextCredentialRequest(activity));
        activity.onActivityResult(6, Activity.RESULT_CANCELED, null);
        assertTrue(activity.findViewById(R.id.cardQuanLyAdmin).performClick());
        assertNotNull(nextCredentialRequest(activity));
    }

    @Test public void unrelatedActivityResultNeverOpensAdmin() {
        MainActivity activity = launch();
        activity.onActivityResult(1234, Activity.RESULT_OK, null);
        Intent next;
        while ((next = Shadows.shadowOf(activity).getNextStartedActivity()) != null) {
            assertTrue(next.getComponent() == null
                    || !AdminListActivity.class.getName().equals(next.getComponent().getClassName()));
        }
    }

    @Test public void repeatedAdminClicksRequestOnlyOneDeviceCredential() {
        MainActivity activity = launch();
        for (int i = 0; i < 20; i++) {
            activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        }
        assertNotNull(nextCredentialRequest(activity));
        assertNull(nextCredentialRequest(activity));
    }

    @Test public void successfulCredentialResultIsConsumedOnlyOnce() {
        MainActivity activity = launch();
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertNotNull(nextCredentialRequest(activity));
        // The credential launch is also visible in the plain started-activity queue.
        while (Shadows.shadowOf(activity).getNextStartedActivity() != null) { }
        activity.onActivityResult(6, Activity.RESULT_OK, null);
        activity.onActivityResult(6, Activity.RESULT_OK, null);
        Intent opened = Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(opened);
        assertEquals(AdminListActivity.class.getName(), opened.getComponent().getClassName());
        assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
    }

    @Test public void otherMenuActionsAreBlockedUntilCredentialIsCancelled() {
        MainActivity activity = launch();
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertNotNull(nextCredentialRequest(activity));
        while (Shadows.shadowOf(activity).getNextStartedActivity() != null) { }
        activity.findViewById(R.id.cardSinhVien).performClick();
        activity.findViewById(R.id.cardMonHoc).performClick();
        assertNull(Shadows.shadowOf(activity).getNextStartedActivity());

        activity.onActivityResult(6, Activity.RESULT_CANCELED, null);
        activity.findViewById(R.id.cardSinhVien).performClick();
        Intent opened = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(StudentListActivity.class.getName(), opened.getComponent().getClassName());
    }

    @Test public void pinResultBeforeResumeDoesNotUnlockNavigationToAdmin() {
        try (ActivityController<MainActivity> controller = launchController()) {
            MainActivity activity = controller.get();
            activity.findViewById(R.id.cardQuanLyAdmin).performClick();
            assertNotNull(nextCredentialRequest(activity));
            while (Shadows.shadowOf(activity).getNextStartedActivity() != null) { }
            controller.pause().stop().restart().start();
            activity.onActivityResult(6, Activity.RESULT_OK, null);
            controller.resume();

            Intent admin = Shadows.shadowOf(activity).getNextStartedActivity();
            assertEquals(AdminListActivity.class.getName(), admin.getComponent().getClassName());
            activity.findViewById(R.id.cardSinhVien).performClick();
            activity.findViewById(R.id.cardQuanLyAdmin).performClick();
            assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
            assertNull(nextCredentialRequest(activity));

            controller.pause().stop().restart().start().resume();
            activity.findViewById(R.id.cardQuanLyAdmin).performClick();
            assertNotNull(nextCredentialRequest(activity));
        }
    }

    @Test public void pendingPinResultSurvivesActivityRecreation() {
        Intent intent = new Intent().putExtra("USER_ROLE", "SUPER_ADMIN").putExtra("USER_EMAIL", EMAIL);
        Bundle saved = new Bundle();
        ActivityController<MainActivity> original = launchController();
        MainActivity activity = original.get();
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertNotNull(nextCredentialRequest(activity));
        original.pause().saveInstanceState(saved).stop().destroy();

        try (ActivityController<MainActivity> restored =
                     Robolectric.buildActivity(MainActivity.class, intent).create(saved).start()) {
            restored.get().onActivityResult(6, Activity.RESULT_OK, null);
            Intent admin = Shadows.shadowOf(restored.get()).getNextStartedActivity();
            assertNotNull(admin);
            assertEquals(AdminListActivity.class.getName(), admin.getComponent().getClassName());
        }
    }

    @Test public void roleIsCheckedAgainAfterSuccessfulPin() {
        MainActivity activity = launch();
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertNotNull(nextCredentialRequest(activity));
        while (Shadows.shadowOf(activity).getNextStartedActivity() != null) { }
        android.content.ContentValues values = new android.content.ContentValues();
        values.put(DatabaseHelper.COL_ADMIN_ROLE, "ADMIN");
        DatabaseHelper.getInstance(activity).getWritableDatabase().update(DatabaseHelper.TABLE_ADMIN,
                values, DatabaseHelper.COL_ADMIN_EMAIL + " = ?", new String[]{EMAIL});
        activity.onActivityResult(6, Activity.RESULT_OK, null);
        assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
        activity.findViewById(R.id.cardSinhVien).performClick();
        assertEquals(StudentListActivity.class.getName(),
                Shadows.shadowOf(activity).getNextStartedActivity().getComponent().getClassName());
    }

    private AlertDialog passwordPrompt(MainActivity activity) {
        KeyguardManager keyguard = (KeyguardManager) activity.getSystemService(Activity.KEYGUARD_SERVICE);
        Shadows.shadowOf(keyguard).setIsDeviceSecure(false);
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        return (AlertDialog) ShadowDialog.getLatestDialog();
    }

    private EditText findPasswordInput(View view) {
        if (view instanceof EditText) return (EditText) view;
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int i = 0; i < group.getChildCount(); i++) {
                EditText input = findPasswordInput(group.getChildAt(i));
                if (input != null) return input;
            }
        }
        return null;
    }

    @Test public void incorrectAppPasswordAllowsRetryAndCancellation() {
        MainActivity activity = launch();
        AlertDialog first = passwordPrompt(activity);
        assertNotNull(first);
        findPasswordInput(first.getWindow().getDecorView()).setText("incorrect-password");
        first.getButton(android.content.DialogInterface.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();

        AlertDialog retry = passwordPrompt(activity);
        assertNotSame(first, retry);
        retry.getButton(android.content.DialogInterface.BUTTON_NEGATIVE).performClick();
        Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
        activity.findViewById(R.id.cardSinhVien).performClick();
        Intent opened = Shadows.shadowOf(activity).getNextStartedActivity();
        assertEquals(StudentListActivity.class.getName(), opened.getComponent().getClassName());
    }

    @Test public void correctAppPasswordOpensAdminOnlyOnce() {
        MainActivity activity = launch();
        AlertDialog dialog = passwordPrompt(activity);
        assertNotNull(dialog);
        while (Shadows.shadowOf(activity).getNextStartedActivity() != null) { }
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertSame(dialog, ShadowDialog.getLatestDialog());
        findPasswordInput(dialog.getWindow().getDecorView()).setText("test-only-password");
        dialog.getButton(android.content.DialogInterface.BUTTON_POSITIVE).performClick();
        Shadows.shadowOf(android.os.Looper.getMainLooper()).idle();
        Intent opened = Shadows.shadowOf(activity).getNextStartedActivity();
        assertNotNull(opened);
        assertEquals(AdminListActivity.class.getName(), opened.getComponent().getClassName());
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        assertNull(Shadows.shadowOf(activity).getNextStartedActivity());
    }
}
