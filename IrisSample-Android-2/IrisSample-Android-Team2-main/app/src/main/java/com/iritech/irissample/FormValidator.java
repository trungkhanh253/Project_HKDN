package com.iritech.irissample;

import android.text.Editable;
import android.text.TextUtils;
import android.text.TextWatcher;
import android.widget.EditText;

import com.google.android.material.textfield.TextInputLayout;

/**
 * Utility class to validate EditText and TextInputLayout fields and show red error borders/messages.
 */
public class FormValidator {

    public static boolean required(final EditText edt, String message) {
        if (edt == null) {
            return false;
        }
        String text = edt.getText() != null ? edt.getText().toString().trim() : "";
        if (TextUtils.isEmpty(text)) {
            edt.setBackgroundResource(R.drawable.edit_text_error);
            edt.setError(message);
            edt.addTextChangedListener(new TextWatcher() {
                @Override
                public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

                @Override
                public void onTextChanged(CharSequence s, int start, int count, int after) {}

                @Override
                public void afterTextChanged(Editable s) {
                    edt.setBackgroundResource(R.drawable.edit_text_background);
                    edt.setError(null);
                    edt.removeTextChangedListener(this);
                }
            });
            return false;
        }
        return true;
    }

    public static void setupTil(final TextInputLayout til, final EditText edt) {
        if (til == null || edt == null) return;
        edt.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence s, int start, int count, int after) {
                if (til.getError() != null) {
                    til.setError(null);
                }
            }

            @Override
            public void afterTextChanged(Editable s) {}
        });
    }

    public static boolean required(final TextInputLayout til, final EditText edt, String message) {
        if (edt == null) return false;
        setupTil(til, edt);
        String text = edt.getText() != null ? edt.getText().toString().trim() : "";
        if (TextUtils.isEmpty(text)) {
            if (til != null) {
                til.setError(message);
            } else {
                edt.setError(message);
            }
            return false;
        }
        if (til != null) {
            til.setError(null);
        }
        return true;
    }

    public static void clear(EditText edt) {
        if (edt != null) {
            edt.setBackgroundResource(R.drawable.edit_text_background);
            edt.setError(null);
        }
    }
}
