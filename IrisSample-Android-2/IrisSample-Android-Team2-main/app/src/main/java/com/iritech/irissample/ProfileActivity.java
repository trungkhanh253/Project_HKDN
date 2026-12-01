package com.iritech.irissample;

import android.Manifest;
import com.google.android.gms.tasks.Tasks;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.List;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.text.InputType;
import android.text.TextUtils;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.CompoundButton;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.face.Face;
import com.google.mlkit.vision.face.FaceDetection;
import com.google.mlkit.vision.face.FaceDetector;
import com.google.mlkit.vision.face.FaceDetectorOptions;
//import com.iritech.iris.CaptureActivity;
//import com.iritech.iris.Constants;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import com.iritech.irissample.database.face.DuplicateCheckResult;
import com.iritech.irissample.database.face.FaceRepository;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;

public class ProfileActivity extends AppCompatActivity {
    private final ExecutorService faceWorker = Executors.newSingleThreadExecutor();
    private volatile boolean faceDestroyed;
    private float[] pendingFaceEmbedding;
    private boolean faceBusy;


    private DatabaseHelper          dbHelper;
    private PasswordValidationHelper validationHelper;
    private FaceDetector            faceDetector;
    private FaceMatchHelper         faceMatchHelper;

    private String  currentUserEmail;
    private String  currentUserRole;
    private boolean isEditMode   = false;
    private boolean isFirstLogin = false;

    // ── Views ────────────────────────────────────────────────────────────────
    private ImageView    imageViewAvatar;
    private EditText     editTextEmail, editTextPassword, editTextConfirmPassword;
    private EditText     editTextFullName, editTextDob, editTextPhone, editTextDescription;
    private CheckBox     checkBoxShowPassword;
    private Spinner      spinnerGender;
    private TextView     textViewRole, textViewEmployeeCode, textViewError, textViewIrisStatus;
    private Button       buttonSave, buttonCancel, buttonEdit;
    private Button       buttonCamera, buttonGallery, buttonEnrollIris;
    private LinearLayout layoutPasswordSection, layoutActionButtons, layoutAvatarButtons;

    private String photoPath; // đường dẫn ảnh đang lưu trong DB / vừa chọn

    // ── Request codes ────────────────────────────────────────────────────────
    private static final int REQUEST_STORAGE_PERMISSION  = 101;
    private static final int REQUEST_GALLERY_PICK        = 103;
    private static final int REQUEST_CODE_ENROLL_IRIS    = 2002;
    private static final int REQUEST_IRIS_PERMISSIONS    = 104;
    private static final int REQUEST_IRIS_SDK_PERMISSION = 105;
    private static final int REQUEST_CODE_FACE_CAPTURE   = 200; // ★ camera qua FaceCaptureActivity

    private static final String IRIS_SDK_PERMISSION = "com.id2mp.permissions.IRIS";
    private Intent pendingIrisIntent;

    // ==================== LIFECYCLE ====================

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_profile);

        dbHelper         = DatabaseHelper.getInstance(this);
        validationHelper = new PasswordValidationHelper(dbHelper);
        //CaptureActivity.setUSBActivity(this);

        currentUserEmail = getIntent().getStringExtra("USER_EMAIL");
        if (!AccessPolicy.matchesIntentEmail(getIntent())
                || !AccessPolicy.require(this, dbHelper, AccessPolicy.Action.PROFILE, null)) {
            finish();
            return;
        }
        currentUserEmail = AccessPolicy.email();
        isFirstLogin     = getIntent().getBooleanExtra("IS_FIRST_LOGIN", false);

        if (TextUtils.isEmpty(currentUserEmail)) {
            Toast.makeText(this, "Không tìm thấy thông tin người dùng", Toast.LENGTH_SHORT).show();
            finish();
            return;
        }

        // MLKit face detector — chỉ dùng cho flow thư viện ảnh
        FaceDetectorOptions opts = new FaceDetectorOptions.Builder()
                .setPerformanceMode(FaceDetectorOptions.PERFORMANCE_MODE_ACCURATE)
                .setMinFaceSize(0.15f)
                .build();
        faceDetector    = FaceDetection.getClient(opts);
        faceWorker.execute(() -> faceMatchHelper = FaceMatchHelper.getInstance(getApplicationContext()));

        if (isFirstLogin) isEditMode = true;

        initializeViews();
        setupGenderSpinner();
        loadUserData();
        setViewMode();
        setupListeners();
        if (isFirstLogin) setEditMode();
        if (savedInstanceState != null && savedInstanceState.getFloatArray("pending_face") != null) {
            photoPath = savedInstanceState.getString("pending_photo");
            pendingFaceEmbedding = savedInstanceState.getFloatArray("pending_face");
            if (photoPath != null) imageViewAvatar.setImageURI(Uri.fromFile(new File(photoPath)));
        }
    }

    @Override
    protected void onDestroy() {
        faceDestroyed = true;
        boolean changing = isChangingConfigurations();
        faceWorker.execute(() -> {
            if (faceDetector != null) faceDetector.close();
            if (faceMatchHelper != null) faceMatchHelper.close();
            if (!changing) FacePhotoFiles.deleteTemp(photoPath);
        });
        faceWorker.shutdown();
        super.onDestroy();
    }

    // ==================== INIT ====================

    private void initializeViews() {
        imageViewAvatar         = findViewById(R.id.imageViewAvatar);
        editTextEmail           = findViewById(R.id.editTextEmail);
        editTextPassword        = findViewById(R.id.editTextPassword);
        editTextConfirmPassword = findViewById(R.id.editTextConfirmPassword);
        checkBoxShowPassword    = findViewById(R.id.checkBoxShowPassword);
        editTextFullName        = findViewById(R.id.editTextFullName);
        editTextDob             = findViewById(R.id.editTextDob);
        ProfileDatePicker.attach(this, editTextDob);
        editTextPhone           = findViewById(R.id.editTextPhone);
        spinnerGender           = findViewById(R.id.spinnerGender);
        editTextDescription     = findViewById(R.id.editTextDescription);
        textViewRole            = findViewById(R.id.textViewRole);
        textViewEmployeeCode    = findViewById(R.id.textViewEmployeeCode);
        textViewError           = findViewById(R.id.textViewError);
        textViewIrisStatus      = findViewById(R.id.textViewIrisStatus);
        buttonSave              = findViewById(R.id.buttonSave);
        buttonCancel            = findViewById(R.id.buttonCancel);
        buttonEdit              = findViewById(R.id.buttonEdit);
        buttonCamera            = findViewById(R.id.buttonCamera);
        buttonGallery           = findViewById(R.id.buttonGallery);
        buttonEnrollIris        = findViewById(R.id.buttonEnrollIris);
        layoutPasswordSection   = findViewById(R.id.layoutPasswordSection);
        layoutActionButtons     = findViewById(R.id.layoutActionButtons);
        layoutAvatarButtons     = findViewById(R.id.layoutAvatarButtons);
    }

    private void setupGenderSpinner() {
        ArrayAdapter<CharSequence> adapter = ArrayAdapter.createFromResource(this,
                R.array.gender_array, android.R.layout.simple_spinner_item);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinnerGender.setAdapter(adapter);
    }

    // ==================== LOAD DATA ====================

    private void loadUserData() {
        FacePhotoFiles.deleteTemp(photoPath);
        pendingFaceEmbedding = null;
        Cursor cursor = dbHelper.getAdminByEmail(currentUserEmail);
        if (cursor != null && cursor.moveToFirst()) {
            editTextEmail.setText(cursor.getString(cursor.getColumnIndexOrThrow("email")));
            editTextFullName.setText(cursor.getString(cursor.getColumnIndexOrThrow("full_name")));
            editTextDob.setText(cursor.getString(cursor.getColumnIndexOrThrow("date_of_birth")));
            editTextPhone.setText(cursor.getString(cursor.getColumnIndexOrThrow("phone")));

            String gender = cursor.getString(cursor.getColumnIndexOrThrow("gender"));
            setSpinnerValue(spinnerGender, gender);

            editTextDescription.setText(cursor.getString(cursor.getColumnIndexOrThrow("description")));

            String role = cursor.getString(cursor.getColumnIndexOrThrow("role"));
            currentUserRole = role;
            textViewRole.setText("Vai trò: " + ("SUPER_ADMIN".equals(role) ? "Super Admin" : "Admin"));

            if ("SUPER_ADMIN".equals(role)) {
                textViewEmployeeCode.setVisibility(View.GONE);
            } else {
                int codeIdx = cursor.getColumnIndex(DatabaseHelper.COL_ADMIN_CODE);
                if (codeIdx != -1) {
                    String adminCode = cursor.getString(codeIdx);
                    if (!TextUtils.isEmpty(adminCode)) {
                        textViewEmployeeCode.setText("Mã số giảng viên: " + adminCode);
                        textViewEmployeeCode.setVisibility(View.VISIBLE);
                    } else {
                        textViewEmployeeCode.setVisibility(View.GONE);
                    }
                } else {
                    textViewEmployeeCode.setVisibility(View.GONE);
                }
            }

            photoPath = cursor.getString(cursor.getColumnIndexOrThrow("photo_path"));
            loadAvatarImage(cursor.getString(cursor.getColumnIndexOrThrow("full_name")));

            cursor.close();
        } else if (cursor != null) {
            cursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }

        // Trạng thái mống mắt
        boolean hasIris = dbHelper.hasAdminEnrolledIris(currentUserEmail);
        if (hasIris) {
            textViewIrisStatus.setText("Đã ghi danh mống mắt");
            textViewIrisStatus.setTextColor(0xFF4CAF50);
            buttonEnrollIris.setText("Ghi danh lại");
        } else {
            textViewIrisStatus.setText("Chưa ghi danh");
            textViewIrisStatus.setTextColor(0xFF999999);
            buttonEnrollIris.setText("Ghi danh mống mắt");
        }
    }

    private void loadAvatarImage(String fullName) {
        if (!TextUtils.isEmpty(photoPath) && new File(photoPath).exists()) {
            Bitmap bmp = ImageCache.loadBitmapSafe(photoPath, 192, 192);
            if (bmp != null) {
                imageViewAvatar.setImageBitmap(bmp);
                return;
            }
        }
        imageViewAvatar.setImageBitmap(InitialsAvatarHelper.generateAvatar(fullName, 192));
    }

    private void setSpinnerValue(Spinner spinner, String value) {
        ArrayAdapter adapter = (ArrayAdapter) spinner.getAdapter();
        for (int i = 0; i < adapter.getCount(); i++) {
            if (adapter.getItem(i).toString().equalsIgnoreCase(value)) {
                spinner.setSelection(i);
                return;
            }
        }
    }

    // ==================== LISTENERS ====================

    private void setupListeners() {

        buttonEdit.setOnClickListener(v -> setEditMode());

        buttonCancel.setOnClickListener(v -> {
            loadUserData();
            setViewMode();
        });

        checkBoxShowPassword.setOnCheckedChangeListener((btn, checked) -> {
            int type = checked
                    ? InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
                    : InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD;
            editTextPassword.setInputType(type);
            editTextConfirmPassword.setInputType(type);
            if (editTextPassword.getText() != null) {
                editTextPassword.setSelection(editTextPassword.getText().length());
            }
            if (editTextConfirmPassword.getText() != null) {
                editTextConfirmPassword.setSelection(editTextConfirmPassword.getText().length());
            }
        });

        // ── Nút Camera → FaceCaptureActivity (MODE_REGISTER, folder admins) ──
        buttonCamera.setOnClickListener(v -> openFaceCapture());

        // ── Nút Thư viện → chọn ảnh rồi detect + check trùng ──
        buttonGallery.setOnClickListener(v -> openGallery());

        buttonEnrollIris.setOnClickListener(v -> enrollIrisForCurrentUser());
        buttonEnrollIris.setOnLongClickListener(v -> {
            boolean current = dbHelper.hasAdminEnrolledIris(currentUserEmail);
            dbHelper.updateAdminIrisEnrollmentStatus(currentUserEmail, !current);
            loadUserData();
            Toast.makeText(this, "Trạng thái ghi danh mống mắt thử nghiệm: " + (!current ? "Đã ghi danh" : "Chưa ghi danh"), Toast.LENGTH_SHORT).show();
            return true;
        });

        buttonSave.setOnClickListener(v -> {
            if (new com.iritech.irissample.sync.data.AndroidSyncPrefs(this).isServerMode()) attemptSave();
            else showBiometricAuthentication();
        });
    }

    // ==================== MỞ FACE CAPTURE (CAMERA) ====================

    /**
     * Mở FaceCaptureActivity ở chế độ đăng ký (chụp thủ công).
     * Folder = admins → file lưu vào admins/face_<adminId>.jpg
     */
    private void openFaceCapture() {
        String adminId = dbHelper.getAdminIdByEmail(currentUserEmail);
        Intent intent  = new Intent(this, FaceCaptureActivity.class);
        intent.putExtra(FaceCaptureActivity.EXTRA_STUDENT_ID,     adminId);
        intent.putExtra(FaceCaptureActivity.EXTRA_EXISTING_PHOTO, photoPath);
        intent.putExtra(FaceCaptureActivity.EXTRA_MODE,   FaceCaptureActivity.MODE_REGISTER);
        intent.putExtra(FaceCaptureActivity.EXTRA_FOLDER, FaceCaptureActivity.FOLDER_ADMINS);
        startActivityForResult(intent, REQUEST_CODE_FACE_CAPTURE);
    }

    // ==================== MỞ THƯ VIỆN ẢNH ====================

    private boolean checkStoragePermission() { return true; }


    private void openGallery() {
        Intent pick = new Intent(Intent.ACTION_GET_CONTENT).setType("image/*").addCategory(Intent.CATEGORY_OPENABLE);
        startActivityForResult(pick, REQUEST_GALLERY_PICK);
    }

    // ==================== XỬ LÝ KẾT QUẢ ====================

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);

        // ── Kết quả từ FaceCaptureActivity (camera) ──────────────────────────
        if (requestCode == REQUEST_CODE_FACE_CAPTURE) {
            if (resultCode == RESULT_OK && data != null) {
                String capturedPath = data.getStringExtra(FaceCaptureActivity.RESULT_PHOTO_PATH);
                if (capturedPath != null && FaceSimilarityCalculator.isValidEmbedding(
                        data.getFloatArrayExtra(FaceCaptureActivity.RESULT_FACE_EMBEDDING))) {
                    FacePhotoFiles.deleteTemp(photoPath);
                    photoPath = capturedPath;
                    pendingFaceEmbedding = data.getFloatArrayExtra(FaceCaptureActivity.RESULT_FACE_EMBEDDING);
                    imageViewAvatar.setImageURI(Uri.fromFile(new File(photoPath)));
                } else {
                    Toast.makeText(this, "Không nhận được ảnh hợp lệ.", Toast.LENGTH_SHORT).show();
                }
            }
            return;
        }

        // ── Kết quả từ thư viện ảnh ──────────────────────────────────────────
        if (requestCode == REQUEST_GALLERY_PICK && resultCode == RESULT_OK && data != null) {
            if (data.getData() != null && !faceBusy) readGalleryFace(data.getData());
        }

        // ── Kết quả ghi danh mống mắt ────────────────────────────────────────
        /*if (requestCode == REQUEST_CODE_ENROLL_IRIS && resultCode == RESULT_OK && data != null) {
            int code = data.getIntExtra(Constants.EXTRA_RESULT_CODE, -1);
            if (code == 0) {
                if (dbHelper.updateAdminIrisEnrollment(currentUserEmail)) {
                    textViewIrisStatus.setText("Đã ghi danh mống mắt");
                    textViewIrisStatus.setTextColor(0xFF4CAF50);
                    buttonEnrollIris.setText("Ghi danh lại");
                    Toast.makeText(this, "Ghi danh mống mắt thành công!", Toast.LENGTH_SHORT).show();
                } else {
                    Toast.makeText(this, "Lỗi cập nhật database", Toast.LENGTH_SHORT).show();
                }
            } else {
                String msg = data.getStringExtra(Constants.EXTRA_RESULT_MSG);
                new AlertDialog.Builder(this)
                        .setTitle("Lỗi ghi danh mống mắt")
                        .setMessage("Mã lỗi: " + code + "\n\n" + (msg != null ? msg : "Không rõ"))
                        .setPositiveButton("OK", null)
                        .show();
            }
        }*/
    }

    // ==================== XỬ LÝ ẢNH TỪ THƯ VIỆN ====================

    /**
     * Kiểm tra khớp chủ (nếu đã có avatar) hoặc check trùng (nếu chưa có).
     * Chạy trên background thread.
     */
    private void readGalleryFace(Uri uri) {
        String adminId = dbHelper.getAdminIdByEmail(currentUserEmail);
        setFaceBusy(true);
        faceWorker.execute(() -> {
            Bitmap raw = null, crop = null;
            try {
                raw = FacePhotoFiles.decode(this, uri);
                List<Face> faces = Tasks.await(faceDetector.process(InputImage.fromBitmap(raw, 0)));
                if (faceDestroyed) return;
                if (faces.size() != 1) throw new IllegalArgumentException("Hãy chọn ảnh chỉ có một khuôn mặt");
                Rect bounds = new Rect(faces.get(0).getBoundingBox());
                if (!bounds.intersect(0, 0, raw.getWidth(), raw.getHeight())) throw new IllegalArgumentException("Vùng mặt không hợp lệ");
                crop = Bitmap.createBitmap(raw, bounds.left, bounds.top, bounds.width(), bounds.height());
                FaceRepository repo = FaceRepository.getInstance(this);
                repo.syncLegacyDataIfRequired(this, faceMatchHelper);
                float[] vector = faceMatchHelper.getFaceEmbedding(crop);
                float[] previous = repo.getEmbedding(adminId, "admins");
                if (previous != null && !FaceSimilarityCalculator.isMatch(previous, vector)) {
                    throw new IllegalArgumentException("Khuôn mặt không khớp với tài khoản hiện tại");
                }
                DuplicateCheckResult duplicate = repo.checkDuplicateFace(vector, "admins", adminId);
                if (duplicate.isDuplicate()) throw new IllegalArgumentException("Khuôn mặt đã tồn tại: " + duplicate.getMatchedEntityId());
                String staged = FacePhotoFiles.stage(this, "admins", crop);
                if (faceDestroyed) FacePhotoFiles.deleteTemp(staged);
                else runOnUiThread(() -> {
                    if (faceDestroyed || isFinishing()) { FacePhotoFiles.deleteTemp(staged); return; }
                    FacePhotoFiles.deleteTemp(photoPath);
                    photoPath = staged;
                    pendingFaceEmbedding = vector;
                    imageViewAvatar.setImageURI(Uri.fromFile(new File(staged)));
                    setFaceBusy(false);
                });
            } catch (Exception e) { postFaceUi(() -> { setFaceBusy(false); showError(UserErrorMessages.from(e, "Không thể xử lý hoặc lưu thông tin tài khoản. Vui lòng thử lại.")); }); }
            finally {
                if (crop != null && crop != raw) crop.recycle();
                if (raw != null) raw.recycle();
            }
        });
    }

    private void postFaceUi(Runnable action) {
        runOnUiThread(() -> { if (!faceDestroyed && !isFinishing()) action.run(); });
    }
    private void setFaceBusy(boolean busy) {
        faceBusy = busy;
        buttonSave.setEnabled(!busy);
        buttonCamera.setEnabled(!busy);
        buttonGallery.setEnabled(!busy);
        buttonCancel.setEnabled(!busy);
    }

    private void setViewMode() {
        isEditMode = false;
        buttonEdit.setVisibility(View.VISIBLE);
        layoutActionButtons.setVisibility(View.GONE);
        layoutPasswordSection.setVisibility(View.GONE);
        layoutAvatarButtons.setVisibility(View.GONE);
        editTextEmail.setEnabled(false);
        editTextEmail.setFocusable(false);
        editTextEmail.setClickable(false);
        editTextEmail.setInputType(InputType.TYPE_NULL);
        editTextEmail.setTextColor(getColor(R.color.colorTextSecondary));
        editTextFullName.setEnabled(false);
        editTextDob.setEnabled(false);
        editTextPhone.setEnabled(false);
        spinnerGender.setEnabled(false);
        editTextDescription.setEnabled(false);
        textViewError.setVisibility(View.GONE);
        editTextPassword.setText("");
        editTextConfirmPassword.setText("");
    }

    private void setEditMode() {
        isEditMode = true;
        buttonEdit.setVisibility(View.GONE);
        layoutActionButtons.setVisibility(View.VISIBLE);
        layoutPasswordSection.setVisibility(new com.iritech.irissample.sync.data.AndroidSyncPrefs(this).isServerMode()
                ? View.GONE : View.VISIBLE);
        layoutAvatarButtons.setVisibility(View.VISIBLE);
        if ("ADMIN".equals(currentUserRole)) {
            editTextEmail.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS);
            editTextEmail.setEnabled(true);
            editTextEmail.setFocusableInTouchMode(true);
            editTextEmail.setClickable(true);
            editTextEmail.setTextColor(getColor(R.color.colorTextPrimary));
        }
        editTextFullName.setEnabled(true);
        editTextDob.setEnabled(true);
        editTextPhone.setEnabled(true);
        spinnerGender.setEnabled(true);
        editTextDescription.setEnabled(true);
        textViewError.setVisibility(View.GONE);
    }

    // ==================== LƯU THÔNG TIN ====================

    private void showBiometricAuthentication() {
        BiometricAuthHelper.showBiometricPrompt(
                this,
                "Xác thực để lưu",
                "Sử dụng vân tay, khuôn mặt hoặc Device PIN",
                currentUserEmail,
                dbHelper,
                new BiometricAuthHelper.AuthCallback() {
                    @Override public void onAuthSuccess()               { attemptSave(); }
                    @Override public void onAuthFailed()                { Toast.makeText(ProfileActivity.this, "Đã hủy xác thực", Toast.LENGTH_SHORT).show(); }
                    @Override public void onAuthError(String errorMsg)  { Toast.makeText(ProfileActivity.this, errorMsg, Toast.LENGTH_LONG).show(); }
                }
        );
    }

    private void attemptSave() {
        if (!java.util.Objects.equals(currentUserEmail, AccessPolicy.email())
                || !AccessPolicy.can(dbHelper, AccessPolicy.Action.PROFILE, null)) return;
        textViewError.setVisibility(View.GONE);

        String password        = editTextPassword.getText().toString().trim();
        String confirmPassword = editTextConfirmPassword.getText().toString().trim();
        String fullName        = editTextFullName.getText().toString().trim();
        String newEmail        = editTextEmail.getText().toString().trim();
        String dob             = editTextDob.getText().toString().trim();
        String phone           = editTextPhone.getText().toString().trim();
        String gender          = spinnerGender.getSelectedItem().toString();
        String description     = editTextDescription.getText().toString().trim();

        boolean vName = FormValidator.required(editTextFullName, "Vui lòng nhập họ và tên");
        if (!vName) {
            editTextFullName.requestFocus();
            return;
        }
        if (!android.util.Patterns.EMAIL_ADDRESS.matcher(newEmail).matches()) {
            editTextEmail.setError("Email không hợp lệ");
            editTextEmail.requestFocus();
            return;
        }
        if (!"ADMIN".equals(currentUserRole) && !newEmail.equals(currentUserEmail)) return;

        if (isFirstLogin && "ADMIN".equals(currentUserRole) && password.isEmpty()
                && !new com.iritech.irissample.sync.data.AndroidSyncPrefs(this).isServerMode()) {
            editTextPassword.setBackgroundResource(R.drawable.edit_text_error);
            editTextPassword.setError("Vui lòng đổi mật khẩu trong lần đăng nhập đầu tiên");
            editTextPassword.requestFocus();
            return;
        }

        if (!phone.isEmpty() && !phone.matches("^0\\d{9}$")) {
            editTextPhone.setBackgroundResource(R.drawable.edit_text_error);
            editTextPhone.setError("Số điện thoại phải gồm 10 chữ số và bắt đầu bằng 0");
            editTextPhone.requestFocus();
            return;
        }

        if (!TextUtils.isEmpty(password) || !TextUtils.isEmpty(confirmPassword)) {
            boolean vPass = FormValidator.required(editTextPassword, "Vui lòng nhập mật khẩu");
            boolean vConfirm = FormValidator.required(editTextConfirmPassword, "Vui lòng xác nhận mật khẩu");
            if (!vPass || !vConfirm) {
                if (!vPass) editTextPassword.requestFocus();
                else editTextConfirmPassword.requestFocus();
                return;
            }
            if (password.length() < 6) {
                editTextPassword.setBackgroundResource(R.drawable.edit_text_error);
                editTextPassword.setError("Mật khẩu phải có ít nhất 6 ký tự");
                editTextPassword.requestFocus();
                return;
            }
            if (!password.equals(confirmPassword)) {
                editTextConfirmPassword.setBackgroundResource(R.drawable.edit_text_error);
                editTextConfirmPassword.setError("Mật khẩu xác nhận không khớp");
                editTextConfirmPassword.requestFocus();
                return;
            }
            if (validationHelper.isSameAsOldPassword(currentUserEmail, password)) {
                editTextPassword.setBackgroundResource(R.drawable.edit_text_error);
                editTextPassword.setError("Mật khẩu mới không được giống với mật khẩu cũ");
                editTextPassword.requestFocus();
                return;
            }
        }

        if (faceBusy) return;
        final String stagedPhoto = photoPath;
        final float[] vector = pendingFaceEmbedding == null ? null : pendingFaceEmbedding.clone();
        setFaceBusy(true);
        faceWorker.execute(() -> {
            String preparedPhoto = null;
            try {
                if (!java.util.Objects.equals(currentUserEmail, AccessPolicy.email())
                        || !AccessPolicy.can(dbHelper, AccessPolicy.Action.PROFILE, null))
                    throw new SecurityException("Không có quyền sửa hồ sơ");
                FaceRepository repo = FaceRepository.getInstance(this);
                repo.syncLegacyDataIfRequired(this, faceMatchHelper);
                if (vector != null) preparedPhoto = FacePhotoFiles.prepareCommit(this, "admins", stagedPhoto);
                String finalPhoto = preparedPhoto == null ? stagedPhoto : preparedPhoto;
                DuplicateCheckResult duplicate = repo.updateAdmin(currentUserEmail, newEmail,
                        TextUtils.isEmpty(password) ? null : password,
                        fullName, dob, phone, gender, finalPhoto, description, vector);
                if (duplicate.isDuplicate()) throw new IllegalArgumentException("Khuôn mặt đã tồn tại: " + duplicate.getMatchedEntityId());
                com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                FacePhotoFiles.deleteTemp(stagedPhoto);
                postFaceUi(() -> {
                    photoPath = finalPhoto;
                    pendingFaceEmbedding = null;
                    setFaceBusy(false);

            if (isFirstLogin) {
                dbHelper.markFirstLoginComplete(newEmail);
                Toast.makeText(this, "Đã hoàn thành thiết lập tài khoản!", Toast.LENGTH_LONG).show();
                isFirstLogin = false;
            } else {
                Toast.makeText(this, "Cập nhật thành công", Toast.LENGTH_SHORT).show();
            }
            if (!newEmail.equals(currentUserEmail)) {
                currentUserEmail = newEmail;
                AccessPolicy.signIn(newEmail);
                AccessPolicy.saveSession(this);
            }
            loadUserData();
            setViewMode();

                });
            } catch (Exception e) {
                if (preparedPhoto != null) new File(preparedPhoto).delete();
                postFaceUi(() -> { setFaceBusy(false); showError(UserErrorMessages.from(e, "Không thể xử lý hoặc lưu thông tin tài khoản. Vui lòng thử lại.")); });
            }
        });
    }

    private void showError(String message) {
        textViewError.setText(message);
        textViewError.setVisibility(View.VISIBLE);
    }

    // ==================== QUYỀN / IRIS ====================

    @Override
    public void onRequestPermissionsResult(int requestCode,
                                           String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_STORAGE_PERMISSION) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                openGallery();
            } else {
                Toast.makeText(this, "Cần quyền truy cập bộ nhớ", Toast.LENGTH_SHORT).show();
            }
        } else if (requestCode == REQUEST_IRIS_SDK_PERMISSION) {
            // fire-and-forget
        } else if (requestCode == REQUEST_IRIS_PERMISSIONS) {
            boolean allGranted = grantResults.length > 0;
            for (int r : grantResults) if (r != PackageManager.PERMISSION_GRANTED) { allGranted = false; break; }
            if (allGranted && pendingIrisIntent != null) {
                //LicenseCheckHelper.checkLicenseAndStartCapture(this, pendingIrisIntent, REQUEST_CODE_ENROLL_IRIS);
                pendingIrisIntent = null;
            } else {
                Toast.makeText(this, "Cần cấp quyền Camera và bộ nhớ để ghi danh mống mắt.", Toast.LENGTH_LONG).show();
            }
        }
    }

    private boolean isIrisHardwareSupported() {
        boolean isEmulator = android.os.Build.FINGERPRINT.startsWith("generic")
                || android.os.Build.MODEL.contains("google_sdk")
                || android.os.Build.MODEL.contains("Emulator")
                || android.os.Build.HARDWARE.contains("goldfish")
                || android.os.Build.HARDWARE.contains("ranchu");
        return !isEmulator;
    }

    private void enrollIrisForCurrentUser() {
        String safeUserId = currentUserEmail.replace("@", "_at_").replace(".", "_");
        boolean hasIris   = dbHelper.hasAdminEnrolledIris(currentUserEmail);

        if (!isIrisHardwareSupported()) {
            new AlertDialog.Builder(this)
                    .setTitle("Thiết bị không hỗ trợ mống mắt")
                    .setMessage("Thiết bị hiện tại (Emulator) không hỗ trợ phần cứng quét mống mắt hoặc SDK chưa được kết nối.\n\nTrạng thái hiện tại: " + (hasIris ? "Đã ghi danh" : "Chưa ghi danh") + "\nBạn có muốn chuyển đổi trạng thái giả lập (Mock Mode) không?")
                    .setPositiveButton(hasIris ? "Chuyển thành 'Chưa ghi danh'" : "Chuyển thành 'Đã ghi danh'", (d, w) -> {
                        boolean newStatus = !hasIris;
                        dbHelper.updateAdminIrisEnrollmentStatus(currentUserEmail, newStatus);
                        loadUserData();
                        Toast.makeText(this, "Đã cập nhật Mock Mode: " + (newStatus ? "Đã ghi danh" : "Chưa ghi danh"), Toast.LENGTH_SHORT).show();
                    })
                    .setNeutralButton("Đóng", null)
                    .show();
            return;
        }

        if (hasIris) {
            new AlertDialog.Builder(this)
                    .setTitle("Ghi danh lại mống mắt")
                    .setMessage("Template cũ sẽ bị thay thế. Tiếp tục?")
                    .setPositiveButton("Tiếp tục", (d, w) -> startIrisEnroll(safeUserId))
                    .setNegativeButton("Hủy", null)
                    .show();
        } else {
            startIrisEnroll(safeUserId);
        }
    }

    private void startIrisEnroll(String safeUserId) {
        /*Intent intent = new Intent(getApplicationContext(), CaptureActivity.class);
        intent.setAction(Constants.ACTION_ENROLL);
        intent.putExtra(Constants.EXTRA_USER_ID, safeUserId);
        checkIrisPermissionsAndStart(intent);*/
    }

    private void checkIrisPermissionsAndStart(Intent intent) {
        boolean hasWrite  = ContextCompat.checkSelfPermission(this,
                Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED;
        boolean hasCamera = ContextCompat.checkSelfPermission(this,
                Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;

        if (hasWrite && hasCamera) {
            //LicenseCheckHelper.checkLicenseAndStartCapture(this, intent, REQUEST_CODE_ENROLL_IRIS);
            return;
        }
        pendingIrisIntent = intent;
        ActivityCompat.requestPermissions(this,
                new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE, Manifest.permission.CAMERA},
                REQUEST_IRIS_PERMISSIONS);
    }
    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("pending_photo", photoPath);
        state.putFloatArray("pending_face", pendingFaceEmbedding);
        super.onSaveInstanceState(state);
    }

}
