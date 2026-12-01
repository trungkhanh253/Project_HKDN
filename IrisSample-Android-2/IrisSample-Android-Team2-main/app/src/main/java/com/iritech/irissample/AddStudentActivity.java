package com.iritech.irissample;

import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.Toast;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AppCompatActivity;
import androidx.cardview.widget.CardView;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.face.Face;
import com.google.android.gms.tasks.Tasks;
import java.util.List;
import com.google.mlkit.vision.face.FaceDetection;
import com.google.mlkit.vision.face.FaceDetector;
import com.google.mlkit.vision.face.FaceDetectorOptions;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.DuplicateCheckResult;
import com.iritech.irissample.database.face.FaceRepository;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;
import java.io.File;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class AddStudentActivity extends AppCompatActivity {
    private static final int REQUEST_IMAGE_PICK = 2001, REQUEST_CODE_FACE_CAPTURE = 2005;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private EditText edtStudentId, edtStudentName, edtStudentEmail, edtStudentPhone, edtCheckinPassword;
    private Button btnSaveStudent;
    private CardView cardAvatar;
    private ImageView imgAvatar;
    private FaceDetector faceDetector;
    private FaceMatchHelper faceMatchHelper;
    private String subjectId, editStudentId, selectedPhotoPath;
    private float[] pendingFaceEmbedding;
    private boolean isEditMode, newPhoto, busy;
    private volatile boolean destroyed, saved;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.activity_add_student);
        edtStudentId = findViewById(R.id.edtStudentId);
        edtStudentName = findViewById(R.id.edtStudentName);
        edtStudentEmail = findViewById(R.id.edtStudentEmail);
        edtStudentPhone = findViewById(R.id.edtStudentPhone);
        edtCheckinPassword = findViewById(R.id.edtCheckinPassword);
        btnSaveStudent = findViewById(R.id.btnSaveStudent);
        cardAvatar = findViewById(R.id.cardAvatar);
        imgAvatar = findViewById(R.id.imgAvatar);
        subjectId = getIntent().getStringExtra("subject_id");
        editStudentId = getIntent().getStringExtra("student_id");
        if (!AccessPolicy.require(this, DatabaseHelper.getInstance(this),
                subjectId == null || subjectId.isEmpty()
                        ? AccessPolicy.Action.STUDENT_GLOBAL_VIEW : AccessPolicy.Action.STUDENT_EDIT,
                subjectId)) return;
        isEditMode = editStudentId != null && !editStudentId.isEmpty();
        if (isEditMode && !AccessPolicy.canEditStudent(DatabaseHelper.getInstance(this),
                subjectId, editStudentId)) {
            finish();
            return;
        }
        faceDetector = FaceDetection.getClient(new FaceDetectorOptions.Builder()
                .setPerformanceMode(FaceDetectorOptions.PERFORMANCE_MODE_ACCURATE).build());
        worker.execute(() -> faceMatchHelper = FaceMatchHelper.getInstance(getApplicationContext()));
        edtCheckinPassword.setSaveEnabled(false);
        if (android.os.Build.VERSION.SDK_INT >= 26) edtCheckinPassword.setImportantForAutofill(android.view.View.IMPORTANT_FOR_AUTOFILL_NO);
        ((android.widget.TextView) findViewById(R.id.lblStudentId)).setText(StudentFormValidation.label(this, R.string.student_id_label, true));
        ((android.widget.TextView) findViewById(R.id.lblStudentName)).setText(StudentFormValidation.label(this, R.string.student_name_label, true));
        ((android.widget.TextView) findViewById(R.id.lblStudentPassword)).setText(StudentFormValidation.label(this, R.string.student_password_label, !isEditMode));
        if (isEditMode) {
            edtCheckinPassword.setHint(R.string.student_password_keep);
            edtStudentId.setEnabled(false);
            btnSaveStudent.setText("Cập nhật thông tin");
            if (state == null) loadStudent();
        }
        if (state != null) {
            selectedPhotoPath = state.getString("selected_photo");
            pendingFaceEmbedding = state.getFloatArray("pending_embedding");
            newPhoto = state.getBoolean("new_photo");
            showPhoto();
        }
        cardAvatar.setOnClickListener(v -> {
            if (busy) return;
            new AlertDialog.Builder(this).setTitle("Ảnh đại diện")
                    .setItems(new String[]{"Chụp ảnh bằng Camera", "Chọn ảnh từ thiết bị"}, (dialog, which) -> {
                        if (which == 0) {
                            Intent intent = new Intent(this, FaceCaptureActivity.class);
                            intent.putExtra(FaceCaptureActivity.EXTRA_STUDENT_ID, edtStudentId.getText().toString().trim());
                            intent.putExtra(FaceCaptureActivity.EXTRA_MODE, FaceCaptureActivity.MODE_REGISTER);
                            intent.putExtra(FaceCaptureActivity.EXTRA_FOLDER, FaceCaptureActivity.FOLDER_STUDENTS);
                            intent.putExtra("subject_id", subjectId);
                            startActivityForResult(intent, REQUEST_CODE_FACE_CAPTURE);
                        } else {
                            Intent intent = new Intent(Intent.ACTION_GET_CONTENT).setType("image/*");
                            intent.addCategory(Intent.CATEGORY_OPENABLE);
                            startActivityForResult(intent, REQUEST_IMAGE_PICK);
                        }
                    }).show();
        });
        btnSaveStudent.setOnClickListener(v -> saveStudent());
    }

    private void loadStudent() {
        setBusy(true);
        worker.execute(() -> {
            try {
                StudentEntity student = FaceRepository.getInstance(this).students().getById(editStudentId);
                if (student == null) throw new IllegalStateException("Không tìm thấy sinh viên");
                ui(() -> {
                    edtStudentId.setText(student.studentId);
                    edtStudentName.setText(student.fullName);
                    edtStudentEmail.setText(student.email);
                    edtStudentPhone.setText(student.phone);
                    edtCheckinPassword.setText("");
                    edtCheckinPassword.setHint("Để trống nếu giữ mật khẩu điểm danh cũ");
                    selectedPhotoPath = student.photoPath;
                    showPhoto();
                    setBusy(false);
                });
            } catch (Exception e) { fail(e); }
        });
    }

    @Override protected void onResume() {
        super.onResume();
        if (isEditMode) {
            com.iritech.irissample.sync.worker.SyncWorkScheduler.startForegroundAutoSync(this, this::refreshSyncedAvatar);
            refreshSyncedAvatar();
        }
    }

    private void refreshSyncedAvatar() {
        if (destroyed || busy || newPhoto || worker.isShutdown()) return;
        worker.execute(() -> {
            StudentEntity student = FaceRepository.getInstance(this).students().getById(editStudentId);
            if (student == null) return;
            ui(() -> {
                if (!busy && !newPhoto && !java.util.Objects.equals(selectedPhotoPath, student.photoPath)) {
                    selectedPhotoPath = student.photoPath;
                    showPhoto();
                }
            });
        });
    }

    @Override protected void onPause() {
        com.iritech.irissample.sync.worker.SyncWorkScheduler.stopForegroundAutoSync();
        super.onPause();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putString("selected_photo", selectedPhotoPath);
        state.putFloatArray("pending_embedding", pendingFaceEmbedding);
        state.putBoolean("new_photo", newPhoto);
        super.onSaveInstanceState(state);
    }

    @Override protected void onActivityResult(int request, int result, @Nullable Intent data) {
        super.onActivityResult(request, result, data);
        if (result != RESULT_OK || data == null) return;
        if (request == REQUEST_CODE_FACE_CAPTURE) {
            String path = data.getStringExtra(FaceCaptureActivity.RESULT_PHOTO_PATH);
            float[] vector = data.getFloatArrayExtra(FaceCaptureActivity.RESULT_FACE_EMBEDDING);
            if (path == null || !new File(path).isFile() || !FaceSimilarityCalculator.isValidEmbedding(vector)) {
                FacePhotoFiles.deleteTemp(path);
                toast("Không nhận được ảnh và vector hợp lệ. Hãy chụp lại.");
                return;
            }
            selectPhoto(path, vector);
        } else if (request == REQUEST_IMAGE_PICK && data.getData() != null) {
            Uri uri = data.getData();
            String id = edtStudentId.getText().toString().trim();
            setBusy(true);
            worker.execute(() -> {
                Bitmap raw = null, crop = null;
                try {
                    raw = FacePhotoFiles.decode(this, uri);
                    List<Face> faces = Tasks.await(faceDetector.process(InputImage.fromBitmap(raw, 0)));
                    if (destroyed) return;
                    if (faces.size() != 1) throw new IllegalArgumentException("Hãy chọn ảnh chỉ có một khuôn mặt");
                    Rect rect = new Rect(faces.get(0).getBoundingBox());
                    if (!rect.intersect(0, 0, raw.getWidth(), raw.getHeight())) {
                        throw new IllegalArgumentException("Vùng khuôn mặt không hợp lệ");
                    }
                    crop = Bitmap.createBitmap(raw, rect.left, rect.top, rect.width(), rect.height());
                    FaceRepository repo = FaceRepository.getInstance(this);
                    repo.syncLegacyDataIfRequired(this, faceMatchHelper);
                    float[] vector = faceMatchHelper.getFaceEmbedding(crop);
                    float[] previous = repo.getEmbedding(id, "students");
                    if (previous != null && !FaceSimilarityCalculator.isMatch(previous, vector)) {
                        throw new IllegalArgumentException("Khuôn mặt không khớp với sinh viên hiện tại");
                    }
                    DuplicateCheckResult duplicate = repo.checkDuplicateFace(vector, "students", id);
                    if (duplicate.isDuplicate()) throw new IllegalArgumentException("Khuôn mặt đã tồn tại: " + duplicate.getMatchedEntityId());
                    String path = FacePhotoFiles.stage(this, "students", crop);
                    if (destroyed) FacePhotoFiles.deleteTemp(path);
                    else runOnUiThread(() -> {
                        if (destroyed || isFinishing()) FacePhotoFiles.deleteTemp(path);
                        else selectPhoto(path, vector);
                    });
                } catch (Exception e) { fail(e); }
                finally {
                    if (crop != null && crop != raw) crop.recycle();
                    if (raw != null) raw.recycle();
                }
            });
        }
    }

    private void selectPhoto(String path, float[] vector) {
        FacePhotoFiles.deleteTemp(selectedPhotoPath);
        selectedPhotoPath = path;
        pendingFaceEmbedding = vector;
        newPhoto = true;
        showPhoto();
        setBusy(false);
    }

    private void showPhoto() {
        Bitmap bitmap = ImageCache.loadBitmapSafe(selectedPhotoPath, 256, 256);
        if (bitmap != null) imgAvatar.setImageBitmap(bitmap);
        else imgAvatar.setImageResource(android.R.drawable.ic_menu_camera);
    }

    private void saveStudent() {
        if (!AccessPolicy.can(DatabaseHelper.getInstance(this),
                subjectId == null || subjectId.isEmpty()
                        ? AccessPolicy.Action.STUDENT_GLOBAL_VIEW : AccessPolicy.Action.STUDENT_EDIT,
                subjectId)) return;
        if (!AccessPolicy.canEditStudent(DatabaseHelper.getInstance(this), subjectId,
                edtStudentId.getText().toString().trim())) return;
        if (busy) return;
        String id = edtStudentId.getText().toString().trim();
        String email = edtStudentEmail.getText().toString().trim(), phone = edtStudentPhone.getText().toString().trim();
        String password = edtCheckinPassword.getText().toString().trim();
        boolean vId = FormValidator.required(edtStudentId, "Vui lòng nhập mã sinh viên");
        boolean vName = FormValidator.required(edtStudentName, "Vui lòng nhập họ và tên");
        boolean vPass = isEditMode || FormValidator.required(edtCheckinPassword, "Vui lòng nhập mật khẩu điểm danh");

        if (!vId || !vName || !vPass) {
            if (!vId) {
                edtStudentId.requestFocus();
            } else if (!vName) {
                edtStudentName.requestFocus();
            } else {
                edtCheckinPassword.requestFocus();
            }
            return;
        }

        if (!StudentFormValidation.check(edtStudentId, edtStudentName, edtStudentEmail,
                edtStudentPhone, edtCheckinPassword, isEditMode)) return;
        String name = edtStudentName.getText().toString();

        if (!email.isEmpty() && !email.matches("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")) {
            edtStudentEmail.setBackgroundResource(R.drawable.edit_text_error);
            edtStudentEmail.setError("Email không hợp lệ");
            edtStudentEmail.requestFocus();
            return;
        }
        if (!phone.isEmpty() && !phone.matches("^0\\d{9}$")) {
            edtStudentPhone.setBackgroundResource(R.drawable.edit_text_error);
            edtStudentPhone.setError("Số điện thoại không hợp lệ (phải gồm 10 chữ số và bắt đầu bằng 0)");
            edtStudentPhone.requestFocus();
            return;
        }
        String staged = selectedPhotoPath;
        float[] vector = pendingFaceEmbedding == null ? null : pendingFaceEmbedding.clone();
        boolean photoChanged = newPhoto;
        setBusy(true);
        worker.execute(() -> {
            String committedPhoto = null;
            try {
                if (!AccessPolicy.canEditStudent(DatabaseHelper.getInstance(this), subjectId, id))
                    throw new SecurityException("Không có quyền sửa sinh viên");
                FaceRepository repo = FaceRepository.getInstance(this);
                boolean reenroll = !isEditMode && repo.students().getById(id) != null;
                if (reenroll) {
                    if (subjectId == null || subjectId.trim().isEmpty())
                        throw new IllegalArgumentException("Mã sinh viên đã tồn tại trong hệ thống");
                    // Removing from a subject keeps the profile. Reuse it without
                    // changing its credentials, avatar or other enrollments.
                    repo.students().enrollExisting(id, subjectId);
                } else {
                    repo.syncLegacyDataIfRequired(this, faceMatchHelper);
                    if (photoChanged) {
                        if (!FaceSimilarityCalculator.isValidEmbedding(vector)) throw new IllegalArgumentException("Vector ảnh không hợp lệ");
                        committedPhoto = FacePhotoFiles.prepareCommit(this, "students", staged);
                    }
                    StudentEntity student = new StudentEntity(id, name, email, phone,
                            photoChanged ? committedPhoto : staged, password, vector);
                    DuplicateCheckResult duplicate = repo.saveStudentWithPassword(student, subjectId, isEditMode, photoChanged);
                    if (duplicate.isDuplicate()) throw new IllegalArgumentException("Khuôn mặt đã tồn tại: " + duplicate.getMatchedEntityId());
                }
                com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                saved = true;
                FacePhotoFiles.deleteTemp(staged);
                ui(() -> {
                    toast(reenroll ? "Đã ghi danh sinh viên vào môn học; giữ nguyên hồ sơ cũ"
                            : isEditMode ? "Cập nhật thành công" : "Thêm sinh viên thành công");
                    setResult(RESULT_OK);
                    finish();
                });
            } catch (Exception e) {
                if (committedPhoto != null) new File(committedPhoto).delete();
                fail(e);
            }
        });
    }

    private void setBusy(boolean value) {
        busy = value;
        btnSaveStudent.setEnabled(!value);
        cardAvatar.setEnabled(!value);
    }
    private void toast(String message) { Toast.makeText(this, message, Toast.LENGTH_LONG).show(); }
    private void ui(Runnable action) { runOnUiThread(() -> { if (!destroyed && !isFinishing()) action.run(); }); }
    private void fail(Exception e) {
        Log.e("AddStudentActivity", "Student operation failed", e);
        ui(() -> { setBusy(false); toast(UserErrorMessages.from(e, "Không thể lưu dữ liệu. Hãy thử lại.")); });
    }
    @Override protected void onDestroy() {
        destroyed = true;
        boolean changing = isChangingConfigurations();
        worker.execute(() -> {
            if (faceMatchHelper != null) faceMatchHelper.close();
            if (faceDetector != null) faceDetector.close();
            if (!saved && !changing) FacePhotoFiles.deleteTemp(selectedPhotoPath);
        });
        // Cleanup runs after all in-flight image work; closing never races inference.
        worker.shutdown();
        super.onDestroy();
    }
}
