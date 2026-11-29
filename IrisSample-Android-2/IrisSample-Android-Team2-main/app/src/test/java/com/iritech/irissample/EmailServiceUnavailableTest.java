package com.iritech.irissample;

import org.junit.Test;
import java.util.concurrent.atomic.AtomicReference;
import static org.junit.Assert.*;

public class EmailServiceUnavailableTest {
    @Test public void missingSmtpConfigFailsResetAndReportsDelivery() {
        assertTrue(BuildConfig.BREVO_SMTP_KEY.isEmpty());
        assertFalse(EmailService.canSendLocalResetEmail());

        IllegalStateException resetError = assertThrows(IllegalStateException.class,
                () -> EmailService.sendPasswordResetEmail("qa@example.invalid", "test-token"));
        assertTrue(resetError.getMessage().contains("chưa được cấu hình"));

        AtomicReference<String> reportError = new AtomicReference<>();
        EmailService.sendAttendanceReportEmail(new String[]{"qa@example.invalid"}, "Test", "Test", null,
                new EmailService.EmailCallback() {
                    @Override public void onSuccess() { fail("Email cannot succeed without credentials"); }
                    @Override public void onError(String error) { reportError.set(error); }
                });
        assertNotNull(reportError.get());
    }
}
