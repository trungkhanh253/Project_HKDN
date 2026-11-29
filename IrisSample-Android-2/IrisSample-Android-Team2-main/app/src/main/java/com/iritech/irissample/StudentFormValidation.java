package com.iritech.irissample;

import android.widget.EditText;

final class StudentFormValidation {
    static boolean check(EditText id, EditText name, EditText email, EditText phone, EditText password, boolean edit) {
        id.setError(null); name.setError(null); email.setError(null); phone.setError(null); password.setError(null);
        EditText invalid = null;
        int message = R.string.student_required_error;
        if (StudentValidation.trim(id.getText().toString()).isEmpty()) invalid = id;
        else if (StudentNameNormalizer.normalize(name.getText().toString()).isEmpty()) invalid = name;
        else if (!StudentValidation.validEmail(email.getText().toString())) { invalid = email; message = R.string.student_email_error; }
        else if (!StudentValidation.validPhone(phone.getText().toString())) { invalid = phone; message = R.string.student_phone_error; }
        else if (!edit && StudentValidation.trim(password.getText().toString()).isEmpty()) invalid = password;
        if (invalid == null) {
            String normalized = StudentNameNormalizer.normalize(name.getText().toString());
            if (!normalized.contentEquals(name.getText())) name.setText(normalized);
            return true;
        }
        invalid.setError(invalid.getContext().getString(message));
        invalid.requestFocus();
        return false;
    }
    static CharSequence label(android.content.Context context, int resource, boolean required) {
        String text = context.getString(resource);
        if (!required) return text;
        android.text.SpannableString marked = new android.text.SpannableString(text + " *");
        marked.setSpan(new android.text.style.ForegroundColorSpan(
                androidx.core.content.ContextCompat.getColor(context, R.color.student_required)),
                text.length() + 1, marked.length(), android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return marked;
    }
}
