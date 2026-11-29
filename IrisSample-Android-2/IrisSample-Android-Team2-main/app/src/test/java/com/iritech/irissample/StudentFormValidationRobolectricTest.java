package com.iritech.irissample;

import android.widget.EditText;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
public class StudentFormValidationRobolectricTest {
    private EditText field(String text) { EditText field = new EditText(RuntimeEnvironment.getApplication()); field.setText(text); return field; }
    @Test public void invalidContactsSetErrorAndEditPasswordIsOptional() {
        EditText id = field("S1"), name = field("Student"), email = field("test@"), phone = field("0912345678"), password = field("");
        assertFalse(StudentFormValidation.check(id, name, email, phone, password, true)); assertNotNull(email.getError());
        email.setText(""); phone.setText("abc123xyz");
        assertFalse(StudentFormValidation.check(id, name, email, phone, password, true)); assertNotNull(phone.getError());
        phone.setText(""); assertTrue(StudentFormValidation.check(id, name, email, phone, password, true));
        assertFalse(StudentFormValidation.check(id, name, email, phone, password, false)); assertNotNull(password.getError());
    }
    @Test public void requiredLabelHasColoredStarOnlyWhenRequired() {
        android.content.Context context = RuntimeEnvironment.getApplication();
        CharSequence required = StudentFormValidation.label(context, R.string.student_password_label, true);
        assertTrue(required.toString().endsWith(" *"));
        assertEquals(1, ((android.text.Spanned) required).getSpans(0, required.length(), android.text.style.ForegroundColorSpan.class).length);
        assertFalse(StudentFormValidation.label(context, R.string.student_password_label, false).toString().contains("*"));
    }
    @Test public void normalizesVisibleNameOnlyOnValidSubmissionAndRejectsEmptyResult() {
        EditText id = field("S1"), name = field("Nguyễn,;  Văn An"), email = field("a@example.com"), phone = field("0912345678"), password = field("123456");
        assertTrue(StudentFormValidation.check(id, name, email, phone, password, false));
        assertEquals("Nguyễn Văn An", name.getText().toString());
        assertEquals("S1", id.getText().toString()); assertEquals("a@example.com", email.getText().toString());
        assertEquals("0912345678", phone.getText().toString()); assertEquals("123456", password.getText().toString());
        name.setText(" ,; \u00a0;");
        assertFalse(StudentFormValidation.check(id, name, email, phone, password, false));
        assertNotNull(name.getError()); assertTrue(name.hasFocus());
        name.setText("Phạm, Văn; Nam"); password.setText("");
        assertTrue(StudentFormValidation.check(id, name, email, phone, password, true));
        assertEquals("Phạm Văn Nam", name.getText().toString());
    }
}
