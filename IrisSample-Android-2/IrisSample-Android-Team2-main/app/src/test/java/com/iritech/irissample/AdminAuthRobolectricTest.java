package com.iritech.irissample;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.Intent;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class AdminAuthRobolectricTest {
    private static final String EMAIL = "qa_admin@example.invalid";

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        db.markFirstLoginComplete(EMAIL);
        AccessPolicy.signIn(EMAIL);
    }

    @After public void tearDown() {
        AccessPolicy.signOut();
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    private MainActivity launch(String role, String email) {
        Intent intent = new Intent().putExtra("USER_ROLE", role).putExtra("USER_EMAIL", email);
        return Robolectric.buildActivity(MainActivity.class, intent).setup().get();
    }

    private Intent startedAdmin(MainActivity activity) {
        Intent started;
        while ((started = Shadows.shadowOf(activity).getNextStartedActivity()) != null) {
            if (started.getComponent() != null
                    && AdminListActivity.class.getName().equals(started.getComponent().getClassName())) return started;
        }
        return null;
    }

    private void requestDeviceCredential(MainActivity activity) {
        KeyguardManager keyguard = (KeyguardManager) activity.getSystemService(Activity.KEYGUARD_SERVICE);
        Shadows.shadowOf(keyguard).setIsDeviceSecure(true);
        android.hardware.biometrics.BiometricManager biometric =
                activity.getSystemService(android.hardware.biometrics.BiometricManager.class);
        ((org.robolectric.shadows.ShadowBiometricManager) org.robolectric.shadow.api.Shadow.extract(biometric))
                .setCanAuthenticate(false);
        activity.findViewById(R.id.cardQuanLyAdmin).performClick();
        org.robolectric.shadows.ShadowActivity.IntentForResult request =
                Shadows.shadowOf(activity).getNextStartedActivityForResult();
        assertNotNull(request);
        assertEquals(6, request.requestCode);
    }

    @Test public void cancelledDeviceCredentialDoesNotOpenAdmin() {
        MainActivity activity = launch("SUPER_ADMIN", EMAIL);
        requestDeviceCredential(activity);
        activity.onActivityResult(6, Activity.RESULT_CANCELED, null);
        assertNull(startedAdmin(activity));
    }

    @Test public void successfulDeviceCredentialOpensAdminForSuperAdmin() {
        MainActivity activity = launch("SUPER_ADMIN", EMAIL);
        requestDeviceCredential(activity);
        activity.onActivityResult(6, Activity.RESULT_OK, null);
        Intent opened = startedAdmin(activity);
        assertNotNull(opened);
        assertEquals(AdminListActivity.class.getName(), opened.getComponent().getClassName());
        assertEquals(EMAIL, opened.getStringExtra("USER_EMAIL"));
    }

    @Test public void credentialResultWithoutPendingChallengeDoesNotOpenAdmin() {
        MainActivity activity = launch("SUPER_ADMIN", EMAIL);
        activity.onActivityResult(6, Activity.RESULT_OK, null);
        assertNull(startedAdmin(activity));
    }

    @Test public void credentialResultCannotElevateWrongRoleOrUnknownAccount() {
        MainActivity wrongRole = launch("ADMIN", EMAIL);
        wrongRole.onActivityResult(6, Activity.RESULT_OK, null);
        assertNull(startedAdmin(wrongRole));

        MainActivity unknown = launch("SUPER_ADMIN", "unknown@example.invalid");
        unknown.onActivityResult(6, Activity.RESULT_OK, null);
        assertNull(startedAdmin(unknown));
    }
}
