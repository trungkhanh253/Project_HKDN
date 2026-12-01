package com.iritech.irissample;

import android.app.TimePickerDialog;
import android.database.Cursor;
import android.os.Bundle;
import android.text.TextUtils;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Activity để thêm/sửa môn học
 * - Chế độ ADD: Tạo mới môn học
 * - Chế độ EDIT: Sửa môn học hiện có
 * - Super Admin: có dropdown chọn giảng viên
 * - Admin: tự gán chính mình làm giảng viên
 */
public class AddSubjectActivity extends AppCompatActivity {

    private EditText edtSubjectId, edtSubjectName;
    private Button btnSaveSubject;
    private LinearLayout layoutInstructorSection;
    private Spinner spinnerInstructor;
    private TextView txtInstructorHint;
    private DatabaseHelper dbHelper;
    private String currentUserEmail;
    private String currentAdminId;
    private String currentRole;
    private boolean isSuperAdmin;

    // Time slot picker components
    private final TextView[] chipDays = new TextView[7];
    private final boolean[] selectedDays = new boolean[7];
    private TextView chipStart700, chipStart930, chipStart1300, chipStart1530, chipStartCustom;
    private TextView tvEndTimeDisplay, tvTimeSlotError, tvTimeSlotPreview, btnResetTimeSlot;
    private Button btnChangeEndTime;
    private int startHour = -1, startMinute = -1;
    private int endHour = -1, endMinute = -1;
    private boolean hasTimeSlotError = false;

    // Chế độ: "ADD" hoặc "EDIT"
    private String mode = "ADD";
    private String editSubjectId = null;

    // Danh sách admin cho dropdown
    private List<String> adminIdList = new ArrayList<>();
    private List<String> adminNameList = new ArrayList<>();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_add_subject);

        // Khởi tạo views
        edtSubjectId = findViewById(R.id.edtSubjectId);
        edtSubjectName = findViewById(R.id.edtSubjectName);
        for (android.widget.EditText field : new android.widget.EditText[]{edtSubjectId, edtSubjectName}) {
            field.addTextChangedListener(new android.text.TextWatcher() {
                @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) { }
                @Override public void onTextChanged(CharSequence s, int start, int before, int count) { }
                @Override public void afterTextChanged(android.text.Editable text) {
                    if (field.getError() != null) FormValidator.clear(field);
                }
            });
        }
        btnSaveSubject = findViewById(R.id.btnSaveSubject);
        layoutInstructorSection = findViewById(R.id.layoutInstructorSection);
        spinnerInstructor = findViewById(R.id.spinnerInstructor);
        txtInstructorHint = findViewById(R.id.txtInstructorHint);

        setupTimeSlotPicker();

        dbHelper = DatabaseHelper.getInstance(this);
        currentUserEmail = getIntent().getStringExtra("USER_EMAIL");
        mode = getIntent().getStringExtra("MODE") != null ? getIntent().getStringExtra("MODE") : "ADD";
        editSubjectId = getIntent().getStringExtra("SUBJECT_ID");
        AccessPolicy.Action action = "EDIT".equals(mode)
                ? AccessPolicy.Action.SUBJECT_EDIT : AccessPolicy.Action.SUBJECT_CREATE;
        if (!AccessPolicy.matchesIntentEmail(getIntent())
                || !AccessPolicy.require(this, dbHelper, action, editSubjectId)) {
            finish();
            return;
        }
        currentUserEmail = AccessPolicy.email();

        // Lấy admin_id và role từ email
        currentAdminId = dbHelper.getAdminIdByEmail(currentUserEmail);
        currentRole = dbHelper.getAdminRole(currentUserEmail);
        isSuperAdmin = "SUPER_ADMIN".equals(currentRole);

        setupInstructorDropdown();
        setupEditMode();

        // Listener cho nút lưu
        btnSaveSubject.setOnClickListener(v -> saveSubject());
    }

    /**
     * Setup dropdown chọn giảng viên (chỉ cho Super Admin)
     */
    private void setupInstructorDropdown() {
        if (!isSuperAdmin) {
            layoutInstructorSection.setVisibility(View.GONE);
            return;
        }

        layoutInstructorSection.setVisibility(View.VISIBLE);

        // Lấy danh sách Admin (giảng viên)
        adminIdList.clear();
        adminNameList.clear();

        // Option đầu tiên: "Phân công sau"
        adminIdList.add(null);
        adminNameList.add("— Phân công sau —");

        Cursor cursor = dbHelper.getAllInstructors();
        if (cursor != null && cursor.moveToFirst()) {
            do {
                String id = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ID));
                String name = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_FULL_NAME));
                String code = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_CODE));
                String role = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE));
                adminIdList.add(id);
                StringBuilder label = new StringBuilder(name);
                if (code != null && !code.isEmpty()) {
                    label.append(" (").append(code).append(")");
                }
                if ("SUPER_ADMIN".equals(role)) {
                    label.append(" (Super Admin)");
                }
                adminNameList.add(label.toString());
            } while (cursor.moveToNext());
            cursor.close();
        } else if (cursor != null) {
            cursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }

        if (adminIdList.size() <= 1) {
            // Không có tài khoản nào
            txtInstructorHint.setText("Chưa có giảng viên nào trong hệ thống. Môn sẽ được lưu ở trạng thái Chưa phân công.");
            txtInstructorHint.setVisibility(View.VISIBLE);
            spinnerInstructor.setEnabled(false);
        } else {
            txtInstructorHint.setText("Bạn có thể chọn giảng viên phụ trách hoặc để Chưa phân công.");
            txtInstructorHint.setVisibility(View.VISIBLE);
            spinnerInstructor.setEnabled(true);
        }

        ArrayAdapter<String> adapter = new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_item, adminNameList);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinnerInstructor.setAdapter(adapter);
    }

    /**
     * Setup các view chọn khung giờ học (Thứ, giờ bắt đầu, giờ kết thúc)
     */
    private void setupTimeSlotPicker() {
        chipDays[0] = findViewById(R.id.chipDayT2);
        chipDays[1] = findViewById(R.id.chipDayT3);
        chipDays[2] = findViewById(R.id.chipDayT4);
        chipDays[3] = findViewById(R.id.chipDayT5);
        chipDays[4] = findViewById(R.id.chipDayT6);
        chipDays[5] = findViewById(R.id.chipDayT7);
        chipDays[6] = findViewById(R.id.chipDayCN);

        for (int i = 0; i < 7; i++) {
            final int dayIndex = i;
            chipDays[i].setOnClickListener(v -> {
                selectedDays[dayIndex] = !selectedDays[dayIndex];
                updateAllTimeSlotViews();
            });
        }

        chipStart700 = findViewById(R.id.chipStart700);
        chipStart930 = findViewById(R.id.chipStart930);
        chipStart1300 = findViewById(R.id.chipStart1300);
        chipStart1530 = findViewById(R.id.chipStart1530);
        chipStartCustom = findViewById(R.id.chipStartCustom);

        chipStart700.setOnClickListener(v -> selectStartTime(7, 0));
        chipStart930.setOnClickListener(v -> selectStartTime(9, 30));
        chipStart1300.setOnClickListener(v -> selectStartTime(13, 0));
        chipStart1530.setOnClickListener(v -> selectStartTime(15, 30));
        chipStartCustom.setOnClickListener(v -> openCustomStartTimePicker());

        tvEndTimeDisplay = findViewById(R.id.tvEndTimeDisplay);
        btnChangeEndTime = findViewById(R.id.btnChangeEndTime);
        tvEndTimeDisplay.setOnClickListener(v -> openEndTimePicker());
        btnChangeEndTime.setOnClickListener(v -> openEndTimePicker());

        tvTimeSlotError = findViewById(R.id.tvTimeSlotError);
        tvTimeSlotPreview = findViewById(R.id.tvTimeSlotPreview);
        btnResetTimeSlot = findViewById(R.id.btnResetTimeSlot);

        btnResetTimeSlot.setOnClickListener(v -> resetTimeSlotPicker());
        updateAllTimeSlotViews();
    }

    private void selectStartTime(int hour, int minute) {
        startHour = hour;
        startMinute = minute;
        // Tự động gợi ý giờ kết thúc = giờ bắt đầu + 2 giờ 15 phút (3 tiết = 135 phút)
        int totalMinutes = startHour * 60 + startMinute + 135;
        endHour = (totalMinutes / 60) % 24;
        endMinute = totalMinutes % 60;
        updateAllTimeSlotViews();
    }

    private void openCustomStartTimePicker() {
        int initHour = startHour >= 0 ? startHour : 7;
        int initMinute = startMinute >= 0 ? startMinute : 0;
        TimePickerDialog dialog = new TimePickerDialog(this, (view, hourOfDay, minute) -> {
            selectStartTime(hourOfDay, minute);
        }, initHour, initMinute, true);
        dialog.setTitle("Chọn giờ bắt đầu");
        dialog.show();
    }

    private void openEndTimePicker() {
        int initHour = endHour >= 0 ? endHour : (startHour >= 0 ? (startHour + 2) % 24 : 9);
        int initMinute = endMinute >= 0 ? endMinute : (startMinute >= 0 ? (startMinute + 15) % 60 : 15);
        TimePickerDialog dialog = new TimePickerDialog(this, (view, hourOfDay, minute) -> {
            endHour = hourOfDay;
            endMinute = minute;
            updateAllTimeSlotViews();
        }, initHour, initMinute, true);
        dialog.setTitle("Chọn giờ kết thúc");
        dialog.show();
    }

    private void resetTimeSlotPicker() {
        for (int i = 0; i < 7; i++) selectedDays[i] = false;
        startHour = -1;
        startMinute = -1;
        endHour = -1;
        endMinute = -1;
        hasTimeSlotError = false;
        updateAllTimeSlotViews();
    }

    private void updateAllTimeSlotViews() {
        int colorSelected = ContextCompat.getColor(this, android.R.color.white);
        int colorUnselected = ContextCompat.getColor(this, R.color.colorTextSecondary);

        // 1. Cập nhật các chip thứ
        for (int i = 0; i < 7; i++) {
            if (selectedDays[i]) {
                chipDays[i].setBackgroundResource(R.drawable.bg_timeslot_chip_selected);
                chipDays[i].setTextColor(colorSelected);
            } else {
                chipDays[i].setBackgroundResource(R.drawable.bg_timeslot_chip_unselected);
                chipDays[i].setTextColor(colorUnselected);
            }
        }

        // 2. Cập nhật các chip giờ bắt đầu
        boolean is700 = startHour == 7 && startMinute == 0;
        boolean is930 = startHour == 9 && startMinute == 30;
        boolean is1300 = startHour == 13 && startMinute == 0;
        boolean is1530 = startHour == 15 && startMinute == 30;
        boolean isCustom = startHour >= 0 && !is700 && !is930 && !is1300 && !is1530;

        setChipState(chipStart700, is700, "7:00", colorSelected, colorUnselected);
        setChipState(chipStart930, is930, "9:30", colorSelected, colorUnselected);
        setChipState(chipStart1300, is1300, "13:00", colorSelected, colorUnselected);
        setChipState(chipStart1530, is1530, "15:30", colorSelected, colorUnselected);

        if (isCustom) {
            chipStartCustom.setText(String.format(Locale.ROOT, "%d:%02d", startHour, startMinute));
            chipStartCustom.setBackgroundResource(R.drawable.bg_timeslot_chip_selected);
            chipStartCustom.setTextColor(colorSelected);
        } else {
            chipStartCustom.setText("Giờ khác");
            chipStartCustom.setBackgroundResource(R.drawable.bg_timeslot_chip_unselected);
            chipStartCustom.setTextColor(colorUnselected);
        }

        // 3. Cập nhật ô hiển thị giờ kết thúc
        if (endHour >= 0 && endMinute >= 0) {
            tvEndTimeDisplay.setText(String.format(Locale.ROOT, "%d:%02d", endHour, endMinute));
            tvEndTimeDisplay.setTextColor(ContextCompat.getColor(this, R.color.colorTextPrimary));
        } else {
            tvEndTimeDisplay.setText("--:--");
            tvEndTimeDisplay.setTextColor(ContextCompat.getColor(this, R.color.colorTextHint));
        }

        // 4. Validate và cập nhật preview
        validateAndUpdatePreview();
    }

    private void setChipState(TextView chip, boolean selected, String text, int selectedColor, int unselectedColor) {
        chip.setText(text);
        if (selected) {
            chip.setBackgroundResource(R.drawable.bg_timeslot_chip_selected);
            chip.setTextColor(selectedColor);
        } else {
            chip.setBackgroundResource(R.drawable.bg_timeslot_chip_unselected);
            chip.setTextColor(unselectedColor);
        }
    }

    private void validateAndUpdatePreview() {
        hasTimeSlotError = false;
        tvTimeSlotError.setVisibility(View.GONE);

        boolean hasAnyDay = false;
        for (boolean d : selectedDays) {
            if (d) { hasAnyDay = true; break; }
        }
        boolean hasStart = startHour >= 0 && startMinute >= 0;
        boolean hasEnd = endHour >= 0 && endMinute >= 0;

        if (hasStart && hasEnd) {
            int startMin = startHour * 60 + startMinute;
            int endMin = endHour * 60 + endMinute;
            boolean validOrder = (endMin > startMin) || (startMin >= 18 * 60 && endMin <= 6 * 60);
            if (!validOrder) {
                hasTimeSlotError = true;
                tvTimeSlotError.setText("Giờ kết thúc phải sau giờ bắt đầu");
                tvTimeSlotError.setVisibility(View.VISIBLE);
            }
        }

        boolean hasAnySelection = hasAnyDay || hasStart || hasEnd;
        btnResetTimeSlot.setVisibility(hasAnySelection ? View.VISIBLE : View.GONE);

        if (hasAnyDay && hasStart && hasEnd && !hasTimeSlotError) {
            String formatted = buildTimeSlotString();
            tvTimeSlotPreview.setText(formatted);
            tvTimeSlotPreview.setTextColor(ContextCompat.getColor(this, R.color.colorPrimaryDark));
        } else if (hasAnySelection) {
            if (hasTimeSlotError) {
                tvTimeSlotPreview.setText("Khung giờ không hợp lệ");
                tvTimeSlotPreview.setTextColor(ContextCompat.getColor(this, R.color.colorError));
            } else {
                tvTimeSlotPreview.setText("Đang chọn... (Vui lòng chọn đủ thứ và giờ)");
                tvTimeSlotPreview.setTextColor(ContextCompat.getColor(this, R.color.colorTextSecondary));
            }
        } else {
            tvTimeSlotPreview.setText("Chưa chọn khung giờ (Tùy chọn)");
            tvTimeSlotPreview.setTextColor(ContextCompat.getColor(this, R.color.colorTextHint));
        }
    }

    private String buildTimeSlotString() {
        List<String> days = new ArrayList<>();
        String[] dayNames = {"Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"};
        for (int i = 0; i < 7; i++) {
            if (selectedDays[i]) {
                days.add(dayNames[i]);
            }
        }
        if (days.isEmpty() || startHour < 0 || endHour < 0) return "";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < days.size(); i++) {
            if (i > 0) sb.append(", ");
            sb.append(days.get(i));
        }
        sb.append(" - ");
        sb.append(String.format(Locale.ROOT, "%d:%02d", startHour, startMinute));
        sb.append(" đến ");
        sb.append(String.format(Locale.ROOT, "%d:%02d", endHour, endMinute));
        return sb.toString();
    }

    private void parseAndApplyTimeSlot(String slot) {
        resetTimeSlotPicker();
        if (slot == null || slot.trim().isEmpty()) return;
        try {
            String trimmed = slot.trim();
            int dashIndex = trimmed.indexOf('-');
            if (dashIndex == -1) return;
            String daysPart = trimmed.substring(0, dashIndex).trim().toLowerCase(Locale.ROOT);
            String timePart = trimmed.substring(dashIndex + 1).trim();

            if (daysPart.contains("thứ 2") || daysPart.contains("thu 2") || daysPart.contains("t2")) selectedDays[0] = true;
            if (daysPart.contains("thứ 3") || daysPart.contains("thu 3") || daysPart.contains("t3")) selectedDays[1] = true;
            if (daysPart.contains("thứ 4") || daysPart.contains("thu 4") || daysPart.contains("t4")) selectedDays[2] = true;
            if (daysPart.contains("thứ 5") || daysPart.contains("thu 5") || daysPart.contains("t5")) selectedDays[3] = true;
            if (daysPart.contains("thứ 6") || daysPart.contains("thu 6") || daysPart.contains("t6")) selectedDays[4] = true;
            if (daysPart.contains("thứ 7") || daysPart.contains("thu 7") || daysPart.contains("t7")) selectedDays[5] = true;
            if (daysPart.contains("chủ nhật") || daysPart.contains("chu nhat") || daysPart.contains("cn")) selectedDays[6] = true;

            String[] times = timePart.split("(?i)\\s+đến\\s+");
            if (times.length == 2) {
                String[] startParts = times[0].trim().split(":");
                String[] endParts = times[1].trim().split(":");
                if (startParts.length == 2 && endParts.length == 2) {
                    int sh = Integer.parseInt(startParts[0].trim());
                    int sm = Integer.parseInt(startParts[1].trim());
                    int eh = Integer.parseInt(endParts[0].trim());
                    int em = Integer.parseInt(endParts[1].trim());
                    if (sh >= 0 && sh < 24 && sm >= 0 && sm < 60 && eh >= 0 && eh < 24 && em >= 0 && em < 60) {
                        startHour = sh;
                        startMinute = sm;
                        endHour = eh;
                        endMinute = em;
                    }
                }
            }
            updateAllTimeSlotViews();
        } catch (Exception e) {
            // Không crash nếu dữ liệu cũ sai format
            resetTimeSlotPicker();
        }
    }

    /**
     * Setup chế độ sửa (pre-fill dữ liệu)
     */
    private void setupEditMode() {
        if (!"EDIT".equals(mode) || editSubjectId == null) return;

        edtSubjectId.setText(editSubjectId);
        edtSubjectId.setEnabled(false); // Không cho sửa mã môn
        btnSaveSubject.setText("Cập nhật môn học");

        Cursor cursor = dbHelper.getSubjectById(editSubjectId);
        if (cursor != null && cursor.moveToFirst()) {
            String name = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_NAME));
            String timeSlot = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_TIME_SLOT));
            String instructorId = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID));

            edtSubjectName.setText(name);
            parseAndApplyTimeSlot(timeSlot);

            // Chọn đúng giảng viên trong spinner (cho Super Admin)
            if (isSuperAdmin && instructorId != null) {
                for (int i = 0; i < adminIdList.size(); i++) {
                    if (instructorId.equals(adminIdList.get(i))) {
                        spinnerInstructor.setSelection(i);
                        break;
                    }
                }
            }
            cursor.close();
        } else if (cursor != null) {
            cursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }
    }

    /**
     * Lưu hoặc cập nhật môn học vào database
     */
    private void saveSubject() {
        isSuperAdmin = AccessPolicy.can(dbHelper, AccessPolicy.Action.ADMIN_MANAGE, null);
        currentAdminId = dbHelper.getAdminIdByEmail(AccessPolicy.email());
        if (!AccessPolicy.can(dbHelper, "EDIT".equals(mode)
                ? AccessPolicy.Action.SUBJECT_EDIT : AccessPolicy.Action.SUBJECT_CREATE, editSubjectId)) return;
        String id = edtSubjectId.getText().toString().trim();
        String name = edtSubjectName.getText().toString().trim();

        // 1 & 2. Validation mã môn học và tên môn học (kiểm tra tất cả ô cùng lúc)
        boolean validId = FormValidator.required(edtSubjectId, "Vui lòng nhập mã môn học");
        boolean validName = FormValidator.required(edtSubjectName, "Vui lòng nhập tên môn học");
        if (!validId || !validName) {
            if (!validId) {
                edtSubjectId.requestFocus();
            } else {
                edtSubjectName.requestFocus();
            }
            return;
        }

        if (!SubjectValidator.isValidSubjectId(id)) {
            edtSubjectId.setBackgroundResource(R.drawable.edit_text_error);
            edtSubjectId.setError("Mã môn học không hợp lệ (chỉ gồm 2-20 ký tự chữ cái không dấu, chữ số, '-' hoặc '_')");
            edtSubjectId.requestFocus();
            return;
        }

        if (!SubjectValidator.isValidSubjectName(name)) {
            edtSubjectName.setBackgroundResource(R.drawable.edit_text_error);
            edtSubjectName.setError("Tên môn học phải chứa ít nhất một ký tự chữ cái hoặc chữ số hợp lệ");
            edtSubjectName.requestFocus();
            return;
        }

        // 3. Validation khung giờ học (time_slot)
        if (hasTimeSlotError) {
            Toast.makeText(this, "Giờ kết thúc phải sau giờ bắt đầu. Vui lòng kiểm tra lại!", Toast.LENGTH_LONG).show();
            return;
        }

        boolean hasAnyDay = false;
        for (boolean d : selectedDays) {
            if (d) { hasAnyDay = true; break; }
        }
        boolean hasStart = startHour >= 0 && startMinute >= 0;
        boolean hasEnd = endHour >= 0 && endMinute >= 0;

        if ((hasAnyDay && (!hasStart || !hasEnd)) || (!hasAnyDay && (hasStart || hasEnd))) {
            Toast.makeText(this, "Vui lòng chọn đầy đủ cả thứ và giờ học, hoặc bấm 'Bỏ chọn' để trống", Toast.LENGTH_LONG).show();
            return;
        }

        String timeSlot = buildTimeSlotString();
        if (!timeSlot.isEmpty() && !SubjectValidator.isValidTimeSlot(timeSlot)) {
            Toast.makeText(this, "Khung giờ học không hợp lệ", Toast.LENGTH_LONG).show();
            return;
        }

        // Xác định instructor_id
        String instructorId;
        if (isSuperAdmin) {
            int selectedPos = spinnerInstructor.getSelectedItemPosition();
            instructorId = (selectedPos > 0) ? adminIdList.get(selectedPos) : null;
        } else {
            // Admin tự gán chính mình
            instructorId = currentAdminId;
        }

        if ("EDIT".equals(mode)) {
            // Chế độ sửa
            boolean success;
            if (isSuperAdmin) {
                success = dbHelper.updateSubjectBySuperAdmin(id, name, timeSlot.isEmpty() ? null : timeSlot, instructorId);
            } else {
                success = dbHelper.updateSubjectByAdmin(id, currentAdminId, name, timeSlot.isEmpty() ? null : timeSlot);
            }
            if (success) {
                com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                Toast.makeText(this, "Cập nhật môn học thành công!", Toast.LENGTH_SHORT).show();
                finish();
            } else {
                Toast.makeText(this, "Lỗi khi cập nhật môn học", Toast.LENGTH_SHORT).show();
            }
        } else {
            // Chế độ thêm mới
            long result = dbHelper.createSubject(id, name, timeSlot.isEmpty() ? null : timeSlot, currentAdminId, instructorId);
            if (result != -1) {
                com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                Toast.makeText(this, "Thêm môn học thành công!", Toast.LENGTH_SHORT).show();
                finish();
            } else {
                Toast.makeText(this, "Lỗi: Mã môn học đã tồn tại", Toast.LENGTH_SHORT).show();
            }
        }
    }
}
