package com.iritech.irissample;

import android.app.DatePickerDialog;
import android.content.Context;
import android.widget.EditText;
import java.util.Calendar;
import java.util.Locale;

final class ProfileDatePicker {
    static void attach(Context context, EditText field) {
        field.setOnClickListener(view -> {
            if (!field.isEnabled()) return;
            Calendar date = Calendar.getInstance();
            String[] existing = field.getText().toString().split("/");
            if (existing.length == 3) {
                try {
                    date.set(Integer.parseInt(existing[2]), Integer.parseInt(existing[1]) - 1,
                            Integer.parseInt(existing[0]));
                } catch (NumberFormatException ignored) { }
            }
            DatePickerDialog picker = new DatePickerDialog(context, (v, year, month, day) ->
                    field.setText(String.format(Locale.ROOT, "%02d/%02d/%04d", day, month + 1, year)),
                    date.get(Calendar.YEAR), date.get(Calendar.MONTH), date.get(Calendar.DAY_OF_MONTH));
            picker.getDatePicker().setMaxDate(System.currentTimeMillis());
            picker.show();
        });
    }
}
