package com.iritech.irissample;

import android.app.AlertDialog;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.FaceRepository;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import android.content.ContentValues;
import android.content.Intent;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.Uri;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.Nullable;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.floatingactionbutton.FloatingActionButton;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;

public class StudentManagementActivity extends AppCompatActivity {

    private static final int REQUEST_CODE_IMPORT_CSV = 200;
    private static final int REQUEST_FACE_CAPTURE = 300;

    private RecyclerView recyclerStudents;
    private View layoutEmptyState;
    private EditText editSearch;
    private FloatingActionButton btnAdd;
    private Button btnImportCsv;
    private Button btnCheckinByPassword;
    private DatabaseHelper dbHelper;
    private final ExecutorService studentWorker = Executors.newSingleThreadExecutor();
    private String currentUserEmail;
    private String currentUserRole;

    // Lưu thông tin chờ kết quả camera
    private String pendingSubjectId;
    private String pendingSubjectName;
    private String pendingStudentId;
    private String pendingStudentName;

    private List<StudentItem> allStudents = new ArrayList<>();
    private List<StudentItem> filteredStudents = new ArrayList<>();
    private StudentMgmtAdapter adapter;

    static class StudentItem {
        String studentId, fullName, email, phone, photoPath;
        boolean hasPassword;

        StudentItem(String id, String name, String email, String phone, boolean hasPassword, String photoPath) {
            this.studentId = id;
            this.fullName = name;
            this.email = email;
            this.phone = phone;
            this.hasPassword = hasPassword;
            this.photoPath = photoPath;
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_student_management);

        currentUserEmail = getIntent().getStringExtra("USER_EMAIL");
        currentUserRole  = getIntent().getStringExtra("USER_ROLE");
        dbHelper = DatabaseHelper.getInstance(this);
        if (!AccessPolicy.matchesIntentEmail(getIntent())
                || !AccessPolicy.require(this, dbHelper, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null)) {
            finish();
            return;
        }
        currentUserEmail = AccessPolicy.email();
        currentUserRole = dbHelper.getAdminRole(currentUserEmail);

        Toolbar toolbar = findViewById(R.id.toolbar);
        toolbar.setTitle("Quản lý Sinh viên");
        setSupportActionBar(toolbar);
        if (getSupportActionBar() != null) {
            getSupportActionBar().setDisplayHomeAsUpEnabled(true);
        }
        toolbar.setNavigationOnClickListener(v -> finish());

        recyclerStudents     = findViewById(R.id.recyclerStudents);
        layoutEmptyState     = findViewById(R.id.layoutEmptyState);
        editSearch           = findViewById(R.id.editSearchStudent);
        btnAdd               = findViewById(R.id.btnAddStudent);
        btnImportCsv         = findViewById(R.id.btnImportCsv);
        btnCheckinByPassword = findViewById(R.id.btnCheckinByPassword);

        btnImportCsv.setVisibility(ImportPermissions.canImportStudents(dbHelper, currentUserEmail, null)
                ? View.VISIBLE : View.GONE);

        setupRecyclerView();
        setupSearch();

        btnAdd.setOnClickListener(v -> showAddEditDialog(null));
        btnImportCsv.setOnClickListener(v -> openCsvPicker());
        btnCheckinByPassword.setOnClickListener(v -> showCheckinByPasswordDialog());

        loadStudents();
    }

    // ==================== RECYCLER VIEW ====================

    private void setupRecyclerView() {
        adapter = new StudentMgmtAdapter(filteredStudents,
                new StudentMgmtAdapter.OnActionListener() {
                    @Override public void onEdit(StudentItem s)   { showAddEditDialog(s); }
                    @Override public void onDelete(StudentItem s) { confirmDelete(s); }
                });
        recyclerStudents.setLayoutManager(new LinearLayoutManager(this));
        recyclerStudents.setHasFixedSize(true);
        recyclerStudents.setItemViewCacheSize(20);
        recyclerStudents.setAdapter(adapter);
    }

    private void setupSearch() {
        editSearch.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) {}
            @Override public void afterTextChanged(Editable s) {}
            @Override public void onTextChanged(CharSequence s, int a, int b, int c) {
                filterStudents(s.toString());
            }
        });
    }

    // ==================== LOAD DATA ====================

    private void loadStudents() {
        allStudents.clear();
        Cursor cursor = dbHelper.getAllStudents();
        if (cursor != null && cursor.moveToFirst()) {
            do {
                String id    = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_STUDENT_ID));
                String name  = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_FULL_NAME));
                String email = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_EMAIL));
                String phone = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_PHONE));
                boolean hasPassword = false;
                int pwdIdx   = cursor.getColumnIndex(DatabaseHelper.COL_CHECKIN_PASSWORD);
                if (pwdIdx != -1) hasPassword = !cursor.isNull(pwdIdx) && !cursor.getString(pwdIdx).isEmpty();
                int photoIdx = cursor.getColumnIndex(DatabaseHelper.COL_PHOTO_PATH);
                String photoPath = (photoIdx != -1) ? cursor.getString(photoIdx) : null;
                allStudents.add(new StudentItem(id, name, email, phone, hasPassword, photoPath));
            } while (cursor.moveToNext());
        }
        if (cursor != null) cursor.close();
        filterStudents(editSearch.getText().toString());
    }

    private void filterStudents(String query) {
        filteredStudents.clear();
        String q = query.trim();
        for (StudentItem s : allStudents) {
            if (q.isEmpty()
                    || VietnameseStringUtils.containsIgnoreCaseAndAccents(s.studentId, q)
                    || VietnameseStringUtils.containsIgnoreCaseAndAccents(s.fullName, q)
                    || (s.email != null && VietnameseStringUtils.containsIgnoreCaseAndAccents(s.email, q))) {
                filteredStudents.add(s);
            }
        }
        adapter.notifyDataSetChanged();
        updateEmptyState();
    }

    private void updateEmptyState() {
        boolean empty = filteredStudents.isEmpty();
        boolean searching = !editSearch.getText().toString().trim().isEmpty();
        ((TextView) findViewById(R.id.textStudentEmptyTitle)).setText(searching
                ? R.string.student_search_empty : R.string.student_list_empty);
        ((TextView) findViewById(R.id.textStudentEmptyHint)).setText(searching
                ? R.string.student_search_empty_hint : R.string.student_list_empty_hint);
        layoutEmptyState.setVisibility(empty ? View.VISIBLE : View.GONE);
        recyclerStudents.setVisibility(empty ? View.GONE : View.VISIBLE);
    }

    // ==================== THÊM / SỬA SINH VIÊN ====================

    private void showAddEditDialog(@Nullable StudentItem student) {
        boolean isEdit = (student != null);

        View dialogView = getLayoutInflater().inflate(R.layout.dialog_add_edit_student, null);
        EditText edtId = dialogView.findViewById(R.id.dialogEdtStudentId);
        EditText edtName = dialogView.findViewById(R.id.dialogEdtStudentName);
        EditText edtEmail = dialogView.findViewById(R.id.dialogEdtStudentEmail);
        EditText edtPhone = dialogView.findViewById(R.id.dialogEdtStudentPhone);
        EditText edtPwd = dialogView.findViewById(R.id.dialogEdtStudentPassword);
        CheckBox chkShowPwd = dialogView.findViewById(R.id.chkShowStudentPassword);
        TextView tvLabelPassword = dialogView.findViewById(R.id.tvLabelPassword);
        edtPwd.setSaveEnabled(false);
        if (android.os.Build.VERSION.SDK_INT >= 26) edtPwd.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);

        chkShowPwd.setOnCheckedChangeListener((buttonView, isChecked) -> {
            if (isChecked) {
                edtPwd.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD);
            } else {
                edtPwd.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
            }
            if (edtPwd.getText() != null) {
                edtPwd.setSelection(edtPwd.getText().length());
            }
        });

        if (isEdit) {
            edtId.setText(student.studentId);
            edtId.setEnabled(false);
            edtName.setText(student.fullName);
            edtEmail.setText(student.email);
            edtPhone.setText(student.phone);
            tvLabelPassword.setText("Mật khẩu điểm danh (tùy chọn)");
            edtPwd.setHint("Để trống nếu giữ mật khẩu điểm danh cũ");
        }

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(isEdit ? "Sửa thông tin sinh viên" : "Thêm sinh viên mới")
                .setView(dialogView)
                .setPositiveButton(isEdit ? "Cập nhật" : "Thêm", null)
                .setNegativeButton("Hủy", null)
                .create();

        dialog.setOnShowListener(d -> {
            Button btnPositive = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
            btnPositive.setOnClickListener(v -> {
                String id    = edtId.getText().toString().trim();
                String email = edtEmail.getText().toString().trim();
                String phone = edtPhone.getText().toString().trim();
                String pwd   = edtPwd.getText().toString().trim();

                boolean vId = FormValidator.required(edtId, "Vui lòng nhập mã sinh viên");
                boolean vName = FormValidator.required(edtName, "Vui lòng nhập họ và tên");
                boolean vPwd = isEdit || FormValidator.required(edtPwd, "Vui lòng nhập mật khẩu điểm danh");

                if (!vId || !vName || !vPwd) {
                    if (!vId) edtId.requestFocus();
                    else if (!vName) edtName.requestFocus();
                    else edtPwd.requestFocus();
                    return;
                }

                if (!StudentFormValidation.check(edtId, edtName, edtEmail, edtPhone, edtPwd, isEdit)) return;
                String name = edtName.getText().toString();

                if (!email.isEmpty() && !android.util.Patterns.EMAIL_ADDRESS.matcher(email).matches()) {
                    edtEmail.setBackgroundResource(R.drawable.edit_text_error);
                    edtEmail.setError("Email không hợp lệ");
                    edtEmail.requestFocus();
                    return;
                }

                if (!phone.isEmpty() && !phone.matches("^0\\d{9}$")) {
                    edtPhone.setBackgroundResource(R.drawable.edit_text_error);
                    edtPhone.setError("Số điện thoại không hợp lệ (phải gồm 10 chữ số và bắt đầu bằng 0)");
                    edtPhone.requestFocus();
                    return;
                }

                saveStudentMetadata(id, name, email, phone, pwd, isEdit, dialog);
            });
        });

        dialog.show();
    }

    private EditText makeEditText(String hint) {
        EditText edt = new EditText(this);
        edt.setHint(hint);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.bottomMargin = (int)(8 * getResources().getDisplayMetrics().density);
        edt.setLayoutParams(lp);
        return edt;
    }

    private void saveStudentMetadata(String id, String name, String email, String phone, String pwd,
                                     boolean edit, AlertDialog dialog) {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null)) return;
        if (!edit && (pwd == null || pwd.trim().isEmpty())) {
            Toast.makeText(this, "Vui lòng nhập mật khẩu điểm danh", Toast.LENGTH_LONG).show();
            return;
        }
        Button saveButton = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
        saveButton.setEnabled(false);
        dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
        dialog.setCancelable(false);
        studentWorker.execute(() -> {
            try {
                if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.STUDENT_GLOBAL_VIEW, null))
                    throw new SecurityException("Không có quyền lưu sinh viên");
                FaceRepository repo = FaceRepository.getInstance(this);
                StudentEntity input = new StudentEntity(id, name, email, phone, null, pwd, null);
                if (edit) repo.saveStudentWithPassword(input, null, true, false);
                else if (!repo.insertStudentWithoutFace(input)) throw new IllegalArgumentException("Mã sinh viên đã tồn tại");
            } catch (Exception e) {
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    saveButton.setEnabled(true);
                    dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
                    dialog.setCancelable(true);
                    Toast.makeText(this, UserErrorMessages.from(e, "Không thể lưu sinh viên. Vui lòng thử lại."), Toast.LENGTH_LONG).show();
                });
                return;
            }
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing()) return;
                dialog.dismiss();
                Toast.makeText(this, edit ? "Cập nhật thành công" : "Thêm sinh viên thành công", Toast.LENGTH_SHORT).show();
                loadStudents();
            });
            try {
                com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
            } catch (RuntimeException syncError) {
                android.util.Log.e("StudentManagement", "Cannot schedule student sync", syncError);
            }
        });
    }

    private void confirmDelete(StudentItem student) {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.STUDENT_DELETE_GLOBAL, null)) return;
        new AlertDialog.Builder(this)
                .setTitle("Xóa sinh viên")
                .setMessage("Xóa sinh viên \"" + student.fullName + "\"?\n\nTất cả dữ liệu điểm danh sẽ bị xóa!")
                .setPositiveButton("Xóa", (d, w) -> {
                    if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.STUDENT_DELETE_GLOBAL, null)) return;
                    if (dbHelper.deleteStudent(student.studentId)) {
                        com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                        Toast.makeText(this, "Đã xóa sinh viên", Toast.LENGTH_SHORT).show();
                        loadStudents();
                    }
                })
                .setNegativeButton("Hủy", null)
                .show();
    }

    // ==================== ĐIỂM DANH BẰNG MẬT KHẨU + KHUÔN MẶT ====================

    private void showCheckinByPasswordDialog() {
        Cursor subjectCursor = dbHelper.getReadableDatabase().rawQuery(
                "SELECT " + DatabaseHelper.COL_SUBJECT_ID + ", " + DatabaseHelper.COL_SUBJECT_NAME +
                        " FROM " + DatabaseHelper.TABLE_SUBJECTS +
                        " ORDER BY " + DatabaseHelper.COL_SUBJECT_NAME, null);

        List<String> subjectIds   = new ArrayList<>();
        List<String> subjectNames = new ArrayList<>();
        if (subjectCursor != null && subjectCursor.moveToFirst()) {
            do {
                subjectIds.add(subjectCursor.getString(0));
                subjectNames.add(subjectCursor.getString(1));
            } while (subjectCursor.moveToNext());
            subjectCursor.close();
        } else if (subjectCursor != null) {
            subjectCursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }

        if (subjectIds.isEmpty()) {
            Toast.makeText(this, "Chưa có môn học nào!", Toast.LENGTH_SHORT).show();
            return;
        }

        new AlertDialog.Builder(this)
                .setTitle("Chọn môn học để điểm danh")
                .setItems(subjectNames.toArray(new String[0]), (dialog, which) ->
                        showEnterCredentialsDialog(subjectIds.get(which), subjectNames.get(which)))
                .setNegativeButton("Hủy", null)
                .show();
    }

    private void showEnterCredentialsDialog(String subjectId, String subjectName) {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int pad = (int)(16 * getResources().getDisplayMetrics().density);
        layout.setPadding(pad, pad, pad, 0);

        TextView tvInfo = new TextView(this);
        tvInfo.setText("Môn: " + subjectName);
        tvInfo.setPadding(0, 0, 0, pad / 2);

        EditText edtStudentId = makeEditText("Mã sinh viên (VD: SV001)");
        EditText edtPassword  = makeEditText("Mật khẩu điểm danh");
        edtPassword.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        edtPassword.setSaveEnabled(false);
        if (android.os.Build.VERSION.SDK_INT >= 26) edtPassword.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);

        layout.addView(tvInfo);
        layout.addView(edtStudentId);
        layout.addView(PasswordUi.withShowToggle(this, edtPassword));

        new AlertDialog.Builder(this)
                .setTitle("Điểm danh bằng mật khẩu")
                .setView(layout)
                .setPositiveButton("Tiếp theo", (dialog, which) -> {
                    String studentId = edtStudentId.getText().toString().trim();
                    String password  = edtPassword.getText().toString().trim();
                    if (studentId.isEmpty() || password.isEmpty()) {
                        Toast.makeText(this, "Vui lòng nhập đầy đủ", Toast.LENGTH_SHORT).show();
                        return;
                    }
                    performCheckin(subjectId, subjectName, studentId, password);
                })
                .setNegativeButton("Hủy", null)
                .show();
    }

    private void performCheckin(String subjectId, String subjectName,
                                String studentId, String password) {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.ATTENDANCE, subjectId)) return;
        // Bước 1: Xác thực mật khẩu
        if (checkinBusy) return;
        checkinBusy = true;
        CheckinAuthentication.verify(this, dbHelper, studentId, password, studentName -> {
            checkinBusy = false;
            if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.ATTENDANCE, subjectId)) return;
            completePasswordCheckin(subjectId, subjectName, studentId, studentName);
        });
    }

    private boolean checkinBusy;
    private void completePasswordCheckin(String subjectId, String subjectName, String studentId, String studentName) {
        if (studentName == null) {
            new AlertDialog.Builder(this)
                    .setTitle("Sai thông tin")
                    .setMessage("Mã sinh viên hoặc mật khẩu không đúng.\nVui lòng thử lại.")
                    .setPositiveButton("Thử lại", (d, w) ->
                            showEnterCredentialsDialog(subjectId, subjectName))
                    .setNegativeButton("Hủy", null)
                    .show();
            return;
        }

        // Bước 2: Kiểm tra sinh viên có trong môn học không
        SQLiteDatabase db = dbHelper.getReadableDatabase();
        Cursor enrollCursor = db.rawQuery(
                "SELECT COUNT(*) FROM " + DatabaseHelper.TABLE_ENROLLMENTS +
                        " WHERE " + DatabaseHelper.COL_STUDENT_ID + " = ? AND " +
                        DatabaseHelper.COL_SUBJECT_ID + " = ?",
                new String[]{studentId, subjectId});
        boolean enrolled = false;
        if (enrollCursor != null && enrollCursor.moveToFirst()) {
            enrolled = enrollCursor.getInt(0) > 0;
            enrollCursor.close();
        } else if (enrollCursor != null) {
            enrollCursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }
        if (!enrolled) {
            Toast.makeText(this, studentName + " không thuộc môn " + subjectName,
                    Toast.LENGTH_LONG).show();
            return;
        }

        if (!FaceReferenceGuard.hasReferenceFace(this, dbHelper, studentId)) {
            FaceReferenceGuard.showMissingReferenceDialog(this);
            return;
        }

        // Bước 2.5: Kiểm tra khung giờ điểm danh dựa trên ca học của môn
        // (Bắt đầu -> +15p: đúng giờ | +15p -> Kết thúc: chờ cuối buổi |
        //  Kết thúc -> +15p: muộn | ngoài các khung trên: ngoài giờ, tính vắng)
        String timeSlot = null;
        Cursor timeSlotCursor = db.rawQuery(
                "SELECT " + DatabaseHelper.COL_TIME_SLOT +
                        " FROM " + DatabaseHelper.TABLE_SUBJECTS +
                        " WHERE " + DatabaseHelper.COL_SUBJECT_ID + " = ?",
                new String[]{subjectId});
        if (timeSlotCursor != null && timeSlotCursor.moveToFirst()) {
            timeSlot = timeSlotCursor.getString(0);
            timeSlotCursor.close();
        } else if (timeSlotCursor != null) {
            timeSlotCursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }

        if (!AttendanceTimeUtils.isValidTimeSlot(timeSlot)) {
            Toast.makeText(this, "Khung giờ học không hợp lệ; hãy sửa môn học trước khi điểm danh", Toast.LENGTH_LONG).show();
            return;
        }
        AttendanceTimeUtils.TimeWindow window = AttendanceTimeUtils.parseTimeSlot(timeSlot);
        String nowHms = AttendanceTimeUtils.getCurrentTimeHms();
        String windowStatus = AttendanceTimeUtils.evaluateCheckinWindow(nowHms, window);
        boolean isToday = AttendanceTimeUtils.isScheduledToday(timeSlot);
        if (!isToday || AttendanceTimeUtils.STATUS_CLOSED.equals(windowStatus)
                || AttendanceTimeUtils.STATUS_WAIT_END.equals(windowStatus)) {
            Toast.makeText(this, !isToday
                    ? "Cảnh báo: hôm nay không phải ngày học của môn này; vẫn có thể tiếp tục."
                    : "Cảnh báo: hiện ngoài khung giờ điểm danh; vẫn có thể tiếp tục.",
                    Toast.LENGTH_LONG).show();
        }

        /*if (AttendanceTimeUtils.STATUS_WAIT_END.equals(windowStatus)) {
            new AlertDialog.Builder(this)
                    .setTitle("Chưa đến giờ điểm danh")
                    .setMessage("Đã quá 15 phút đầu giờ học.\n" +
                            "Vui lòng chờ đến cuối buổi (sau " + window.endTime.substring(0, 5) +
                            ") để điểm danh muộn.")
                    .setPositiveButton("Đã hiểu", null)
                    .show();
            return;
        }

        if (AttendanceTimeUtils.STATUS_CLOSED.equals(windowStatus)) {
            new AlertDialog.Builder(this)
                    .setTitle("Ngoài thời gian điểm danh")
                    .setMessage("Hiện không trong thời gian cho phép điểm danh của môn " +
                            subjectName + ".\nBuổi học này sẽ được tính là VẮNG MẶT.")
                    .setPositiveButton("Đóng", null)
                    .show();
            return;
        }*/
        // Nếu windowStatus là ON_TIME_WINDOW hoặc LATE_WINDOW -> cho phép mở camera điểm danh

        // Bước 3: Lưu thông tin chờ camera
        pendingSubjectId   = subjectId;
        pendingSubjectName = subjectName;
        pendingStudentId   = studentId;
        pendingStudentName = studentName;

        // Bước 4: Lấy avatar hiện tại
        String existingPhoto = null;
        Cursor studentCursor = db.rawQuery(
                "SELECT " + DatabaseHelper.COL_PHOTO_PATH +
                        " FROM " + DatabaseHelper.TABLE_STUDENTS +
                        " WHERE " + DatabaseHelper.COL_STUDENT_ID + " = ?",
                new String[]{studentId});
        if (studentCursor != null && studentCursor.moveToFirst()) {
            existingPhoto = studentCursor.getString(0);
            if (existingPhoto != null && existingPhoto.isEmpty()) existingPhoto = null;
            studentCursor.close();
        } else if (studentCursor != null) {
            studentCursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }

        // Bước 5: Mở camera
        Intent intent = new Intent(this, FaceCaptureActivity.class);
        intent.putExtra(FaceCaptureActivity.EXTRA_STUDENT_ID, studentId);
        intent.putExtra(FaceCaptureActivity.EXTRA_EXISTING_PHOTO, existingPhoto);
        intent.putExtra(FaceCaptureActivity.EXTRA_MODE, FaceCaptureActivity.MODE_CHECKIN);
        intent.putExtra(FaceCaptureActivity.EXTRA_FOLDER, FaceCaptureActivity.FOLDER_STUDENTS);
        intent.putExtra("subject_id", subjectId);
        startActivityForResult(intent, REQUEST_FACE_CAPTURE);
    }

    // ==================== KẾT QUẢ CAMERA ====================

    @Override
    protected void onActivityResult(int requestCode, int resultCode, @Nullable Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

        // Import CSV
        if (requestCode == REQUEST_CODE_IMPORT_CSV && resultCode == RESULT_OK && data != null) {
            importFromCsv(data.getData());
            return;
        }

        // Kết quả chụp khuôn mặt
        if (requestCode == REQUEST_FACE_CAPTURE) {
            if (resultCode != RESULT_OK || data == null) {
                Toast.makeText(this, "Điểm danh bị hủy", Toast.LENGTH_SHORT).show();
                return;
            }

            String photoPath = data.getStringExtra(FaceCaptureActivity.RESULT_PHOTO_PATH);
            boolean matched  = data.getBooleanExtra(FaceCaptureActivity.RESULT_FACE_MATCHED, false);

            if (!matched || photoPath != null) {
                Toast.makeText(this, "❌ Khuôn mặt không khớp, điểm danh thất bại",
                        Toast.LENGTH_LONG).show();
                return;
            }

            SQLiteDatabase wdb = dbHelper.getWritableDatabase();
            // Ghi điểm danh
            java.util.Calendar cal = java.util.Calendar.getInstance(
                    java.util.TimeZone.getTimeZone("Asia/Ho_Chi_Minh"));
            String date = String.format(java.util.Locale.getDefault(),
                    "%02d/%02d/%04d",
                    cal.get(java.util.Calendar.DAY_OF_MONTH),
                    cal.get(java.util.Calendar.MONTH) + 1,
                    cal.get(java.util.Calendar.YEAR));
            String time = String.format(java.util.Locale.getDefault(),
                    "%02d:%02d:%02d",
                    cal.get(java.util.Calendar.HOUR_OF_DAY),
                    cal.get(java.util.Calendar.MINUTE),
                    cal.get(java.util.Calendar.SECOND));

            ContentValues cvCheckin = new ContentValues();
            cvCheckin.put(DatabaseHelper.COL_STUDENT_ID, pendingStudentId);
            cvCheckin.put(DatabaseHelper.COL_SUBJECT_ID, pendingSubjectId);
            cvCheckin.put(DatabaseHelper.COL_CHECKIN_TIME, time);
            cvCheckin.put(DatabaseHelper.COL_CHECKIN_DATE, date);
            if (wdb.insert(DatabaseHelper.TABLE_CHECKIN_HISTORY, null, cvCheckin) == -1) {
                Toast.makeText(this, "Không thể lưu điểm danh", Toast.LENGTH_LONG).show();
                return;
            }
            com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);

            new AlertDialog.Builder(this)
                    .setTitle("Điểm danh thành công!")
                    .setMessage("Sinh viên: " + pendingStudentName + "\n" +
                            "Môn học: "   + pendingSubjectName  + "\n" +
                            "Thời gian: " + time + "\n" +
                            "Ngày: "      + date)
                    .setPositiveButton("OK", null)
                    .show();
        }
    }

    // ==================== IMPORT CSV ====================

    private void openCsvPicker() {
        Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
        intent.setType("*/*");
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        startActivityForResult(Intent.createChooser(intent, "Chọn file CSV sinh viên"),
                REQUEST_CODE_IMPORT_CSV);
    }

    private void importFromCsv(Uri uri) {
        if (!ImportPermissions.canImportStudents(dbHelper, currentUserEmail, null)) {
            Toast.makeText(this, "Bạn không có quyền import sinh viên toàn hệ thống", Toast.LENGTH_LONG).show();
            return;
        }
        studentWorker.execute(() -> {
        if (!ImportPermissions.canImportStudents(dbHelper, currentUserEmail, null)) return;
        try (InputStream is = getContentResolver().openInputStream(uri)) {
            if (is == null) throw new IllegalArgumentException("Không thể mở file CSV");
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(is, "UTF-8"))) {
                StudentCsvParser.Result parsed = StudentCsvParser.parse(reader);
                StudentImport.Result outcome = StudentImport.save(parsed, FaceRepository.getInstance(this), null,
                        () -> ImportPermissions.canImportStudents(dbHelper, currentUserEmail, null));
                if (outcome.added > 0) com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    new AlertDialog.Builder(this)
                            .setTitle("Kết quả Import CSV")
                            .setMessage(outcome.summary())
                            .setPositiveButton("OK", (d, w) -> loadStudents())
                            .show();
                });
            }

        } catch (Exception e) {
            runOnUiThread(() -> { if (!isDestroyed()) Toast.makeText(this, UserErrorMessages.from(e, "Không thể nhập dữ liệu CSV. Vui lòng kiểm tra file và thử lại."), Toast.LENGTH_LONG).show(); });
        }

        });
}

    @Override
    protected void onResume() {
        super.onResume();
    }
    @Override protected void onDestroy() {
        studentWorker.shutdown();
        super.onDestroy();
    }

}
