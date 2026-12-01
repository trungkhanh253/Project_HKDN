package com.iritech.irissample;

import android.content.Intent;
import android.net.Uri;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 29)
public class PasswordResetLinkRobolectricTest {
    private static final String EMAIL = "reset_qa@example.invalid";
    private PasswordResetHelper resetHelper;

    @Before public void setUp() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
        DatabaseHelper db = DatabaseHelper.getInstance(RuntimeEnvironment.getApplication());
        assertTrue(db.insertSuperAdmin(EMAIL, "test-only-password", "QA Admin", "", "", "", null, ""));
        resetHelper = new PasswordResetHelper(db);
    }

    @After public void tearDown() {
        DatabaseHelper.resetInstance();
        RuntimeEnvironment.getApplication().deleteDatabase("attendance.db");
    }

    @Test public void invalidLinkDoesNotRevokeValidResetLink() {
        String validToken = resetHelper.createPasswordResetToken(EMAIL);
        assertNotNull(validToken);
        Intent invalidLink = new Intent(Intent.ACTION_VIEW,
                Uri.parse("irissample://reset-password?email=" + EMAIL + "&token=wrong"));

        Robolectric.buildActivity(ResetPasswordActivity.class, invalidLink).setup();

        assertTrue(resetHelper.isResetTokenValid(EMAIL, validToken));
    }
}
