package com.iritech.irissample;

import android.content.Context;
import android.text.InputType;
import android.util.TypedValue;
import android.view.ViewGroup;
import android.widget.CheckBox;
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.LinearLayout;

/**
 * Utility to wrap an EditText inside a container with a "Hiển thị mật khẩu" checkbox toggle.
 */
public class PasswordUi {

    public static LinearLayout withShowToggle(Context ctx, final EditText input) {
        LinearLayout layout = new LinearLayout(ctx);
        layout.setOrientation(LinearLayout.VERTICAL);

        int padHorizontal = (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, 20, ctx.getResources().getDisplayMetrics());
        int padTop = (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, 8, ctx.getResources().getDisplayMetrics());
        layout.setPadding(padHorizontal, padTop, padHorizontal, 0);

        if (input.getParent() != null) {
            ((ViewGroup) input.getParent()).removeView(input);
        }
        layout.addView(input, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        CheckBox chk = new CheckBox(ctx);
        chk.setText("Hiển thị mật khẩu");
        chk.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        chk.setTextColor(0xFF757575);

        LinearLayout.LayoutParams chkParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
        chkParams.topMargin = (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, 4, ctx.getResources().getDisplayMetrics());
        chk.setLayoutParams(chkParams);

        chk.setOnCheckedChangeListener(new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(CompoundButton buttonView, boolean isChecked) {
                if (isChecked) {
                    input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
                } else {
                    input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
                }
                if (input.getText() != null) {
                    input.setSelection(input.getText().length());
                }
            }
        });

        layout.addView(chk);
        return layout;
    }
}
