package com.iritech.irissample;

import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.graphics.YuvImage;
import android.hardware.Camera;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.widget.Button;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.face.Face;
import com.google.mlkit.vision.face.FaceDetection;
import com.google.mlkit.vision.face.FaceDetector;
import com.google.mlkit.vision.face.FaceDetectorOptions;
import com.iritech.irissample.database.face.DuplicateCheckResult;
import com.iritech.irissample.database.face.FaceRepository;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.Executors;

public class FaceCaptureActivity extends AppCompatActivity
        implements SurfaceHolder.Callback, Camera.PreviewCallback {

    private static final String TAG = "FaceCaptureActivity";
    private static final int REQUEST_CAMERA_PERMISSION = 100;

    // ── Extras truyền vào ──────────────────────────────────────────────────────
    public static final String EXTRA_STUDENT_ID     = "student_id";
    public static final String EXTRA_ENTITY_ID      = "entity_id";
    public static final String EXTRA_EXISTING_PHOTO = "existing_photo";
    public static final String EXTRA_MODE           = "mode";

    public static final String EXTRA_FOLDER  = "folder";
    public static final String FOLDER_STUDENTS = "students";
    public static final String FOLDER_ADMINS   = "admins";

    public static final String MODE_REGISTER = "register";
    public static final String MODE_CHECKIN  = "checkin";

    // ── Extras trả về ──────────────────────────────────────────────────────────
    public static final String RESULT_PHOTO_PATH     = "photo_path";
    public static final String RESULT_FACE_MATCHED   = "face_matched";
    public static final String RESULT_FACE_EMBEDDING = "face_embedding";

    // ── Views ──────────────────────────────────────────────────────────────────
    private SurfaceView surfaceView;
    private TextView    tvStatus;
    private Button      btnCapture;
    private Button      btnCancel;

    // ── Camera & AI ───────────────────────────────────────────────────────────
    private Camera          camera;
    private FaceDetector    faceDetector;
    private FaceMatchHelper faceMatchHelper;
    private ExecutorService backgroundExecutor;
    private volatile boolean stopped;
    private volatile boolean ready;
    private float[] referenceEmbedding;
    private int imageRotation = 270;

    // ── Trạng thái ────────────────────────────────────────────────────────────
    private volatile boolean isSafeToCapture   = false;
    private volatile boolean isProcessingFrame = false;

    // ── Dữ liệu từ Intent ─────────────────────────────────────────────────────
    private String  entityId;           // student_id hoặc admin_id
    private String  existingPhotoPath;
    private boolean isAutoCheckinMode = false;
    private String  targetFolder;       // "students" hoặc "admins"

    // ── Timeout (chỉ dùng ở chế độ checkin) ──────────────────────────────────
    private final Handler timeoutHandler = new Handler(Looper.getMainLooper());
    private Runnable timeoutRunnable;
    private boolean  isTimeoutStarted = false;

    // ==================== LIFECYCLE ====================

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_face_capture);

        entityId          = getIntent().getStringExtra(EXTRA_STUDENT_ID);
        existingPhotoPath = getIntent().getStringExtra(EXTRA_EXISTING_PHOTO);
        String mode       = getIntent().getStringExtra(EXTRA_MODE);
        targetFolder      = getIntent().getStringExtra(EXTRA_FOLDER);

        if (targetFolder == null || targetFolder.isEmpty()) {
            targetFolder = FOLDER_STUDENTS;
        }
        DatabaseHelper accessDb = DatabaseHelper.getInstance(this);
        android.content.ComponentName callingActivity = getCallingActivity();
        String caller = callingActivity == null ? null : callingActivity.getClassName();
        boolean allowed = false;
        if (FOLDER_ADMINS.equals(targetFolder)) {
            if (LoginActivity.class.getName().equals(caller) && AccessPolicy.email() == null
                    && MODE_CHECKIN.equals(mode)) {
                allowed = true;
            } else if (ProfileActivity.class.getName().equals(caller)) {
                allowed = AccessPolicy.can(accessDb, AccessPolicy.Action.PROFILE, null)
                        && java.util.Objects.equals(entityId,
                        accessDb.getAdminIdByEmail(AccessPolicy.email()));
            } else if (AdminDetailActivity.class.getName().equals(caller)) {
                allowed = AccessPolicy.can(accessDb, AccessPolicy.Action.ADMIN_MANAGE, null)
                        && "ADMIN".equals(accessDb.getRoleByAdminId(entityId));
            }
        } else if (FOLDER_STUDENTS.equals(targetFolder)) {
            String subjectId = getIntent().getStringExtra("subject_id");
            if (AddStudentActivity.class.getName().equals(caller)) {
                allowed = AccessPolicy.can(accessDb, subjectId == null
                        ? AccessPolicy.Action.STUDENT_GLOBAL_VIEW : AccessPolicy.Action.STUDENT_EDIT, subjectId)
                        && AccessPolicy.canEditStudent(accessDb, subjectId, entityId);
            } else if (StudentListActivity.class.getName().equals(caller)
                    || StudentManagementActivity.class.getName().equals(caller)) {
                allowed = MODE_CHECKIN.equals(mode)
                        && AccessPolicy.can(accessDb, AccessPolicy.Action.ATTENDANCE, subjectId)
                        && AccessPolicy.canEditStudent(accessDb, subjectId, entityId);
            }
        }
        if (!allowed) {
            finish();
            return;
        }

        surfaceView = findViewById(R.id.surfaceView);
        tvStatus    = findViewById(R.id.tvStatus);
        btnCapture  = findViewById(R.id.btnCapture);
        btnCancel   = findViewById(R.id.btnCancel);

        backgroundExecutor = Executors.newSingleThreadExecutor();

        // Đồng bộ dữ liệu khuôn mặt cũ (nếu có trong SQLite mà chưa có trong Room) trên background thread
        backgroundExecutor.execute(() -> {
            try {
                faceMatchHelper = FaceMatchHelper.getInstance(getApplicationContext());
                FaceRepository repo = FaceRepository.getInstance(this);
                repo.syncLegacyDataIfRequired(this, faceMatchHelper);
                referenceEmbedding = repo.getEmbedding(entityId, targetFolder);
                if (MODE_CHECKIN.equals(mode) && !FaceSimilarityCalculator.isValidEmbedding(referenceEmbedding)) {
                    throw new IllegalStateException("Tài khoản chưa có vector hợp lệ. Vui lòng đăng ký lại khuôn mặt.");
                }
                ready = true;
                runOnUiThread(() -> {
                    if (stopped) return;
                    if (mode == null && FaceSimilarityCalculator.isValidEmbedding(referenceEmbedding)) {
                        isAutoCheckinMode = true;
                        btnCapture.setVisibility(View.GONE);
                        btnCancel.setVisibility(View.GONE);
                    }
                    if (isAutoCheckinMode) startTimeoutCount();
                });
            } catch (Exception e) {
                Log.e(TAG, "Face initialization failed", e);
                runOnUiThread(() -> {
                    if (stopped) return;
                    tvStatus.setText("Không thể xử lý khuôn mặt. Vui lòng thử lại.");
                    if (MODE_CHECKIN.equals(mode)) {
                        Toast.makeText(FaceCaptureActivity.this,
                                "Không thể xử lý khuôn mặt. Vui lòng thử lại.", Toast.LENGTH_LONG).show();
                        setResult(RESULT_CANCELED);
                        finish();
                    }
                });
            }
        });

        FaceDetectorOptions options = new FaceDetectorOptions.Builder()
                .setPerformanceMode(FaceDetectorOptions.PERFORMANCE_MODE_FAST)
                .setMinFaceSize(0.25f)
                .build();
        faceDetector = FaceDetection.getClient(options);

        surfaceView.getHolder().addCallback(this);

        if (MODE_CHECKIN.equals(mode)) {
            isAutoCheckinMode = true;
        } else if (MODE_REGISTER.equals(mode)) {
            isAutoCheckinMode = false;
        } else {
            isAutoCheckinMode = (existingPhotoPath != null
                    && !existingPhotoPath.isEmpty()
                    && new File(existingPhotoPath).exists());
        }

        if (isAutoCheckinMode) {
            btnCapture.setVisibility(View.GONE);
            btnCancel.setVisibility(View.GONE);
            tvStatus.setText("Đang tự động quét khuôn mặt...");
        } else {
            btnCapture.setVisibility(View.VISIBLE);
            btnCancel.setVisibility(View.VISIBLE);
            btnCapture.setEnabled(true);
            tvStatus.setText("Nhìn thẳng camera và bấm nút để chụp ảnh đại diện");
        }

        btnCapture.setOnClickListener(v -> {
            if (isSafeToCapture && ready) capturePhotoManual();
        });

        btnCancel.setOnClickListener(v -> {
            stopTimeout();
            setResult(RESULT_CANCELED);
            finish();
        });

        checkCameraPermission();
    }

    @Override
    protected void onDestroy() {
        stopped = true;
        stopTimeout();
        timeoutHandler.removeCallbacksAndMessages(null);
        releaseCamera();
        if (backgroundExecutor != null) {
            backgroundExecutor.execute(() -> {
                if (faceMatchHelper != null) faceMatchHelper.close();
                if (faceDetector != null) faceDetector.close();
            });
            backgroundExecutor.shutdown();
        }
        super.onDestroy();
    }

    // ==================== TIMEOUT ====================

    @Override protected void onPause() {
        releaseCamera();
        super.onPause();
    }

    @Override protected void onResume() {
        super.onResume();
        if (surfaceView != null && ContextCompat.checkSelfPermission(this, android.Manifest.permission.CAMERA)
                == PackageManager.PERMISSION_GRANTED) startCamera();
    }

    /** Submit an toàn: không ném RejectedExecutionException khi Activity đã destroy/shutdown executor. */
    private boolean submitBackground(Runnable task) {
        ExecutorService ex = backgroundExecutor;
        if (stopped || ex == null || ex.isShutdown()) return false;
        try {
            ex.execute(task);
            return true;
        } catch (RejectedExecutionException e) {
            return false;
        }
    }

    private void startTimeoutCount() {
        if (isTimeoutStarted) return;
        isTimeoutStarted = true;

        timeoutRunnable = () -> {
            isSafeToCapture   = false;
            isProcessingFrame = true;
            runOnUiThread(() -> {
                tvStatus.setText("Hết thời gian! Xác thực không thành công.");
                Toast.makeText(FaceCaptureActivity.this,
                        "Quá thời gian quét! Tự động thoát...", Toast.LENGTH_LONG).show();

                Intent result = new Intent();
                result.putExtra(EXTRA_ENTITY_ID, entityId);
                result.putExtra(EXTRA_STUDENT_ID, entityId);
                result.putExtra(RESULT_FACE_MATCHED, false);
                setResult(RESULT_OK, result);
                finish();
            });
        };
        timeoutHandler.postDelayed(timeoutRunnable, 10000);
    }

    private void stopTimeout() {
        if (timeoutHandler != null && timeoutRunnable != null) {
            timeoutHandler.removeCallbacks(timeoutRunnable);
        }
        isTimeoutStarted = false;
    }

    // ==================== QUYỀN CAMERA ====================

    private void checkCameraPermission() {
        if (ContextCompat.checkSelfPermission(this, android.Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this,
                    new String[]{android.Manifest.permission.CAMERA},
                    REQUEST_CAMERA_PERMISSION);
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions,
                                           @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_CAMERA_PERMISSION) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startCamera();
            } else {
                Toast.makeText(this, "Ứng dụng cần quyền truy cập Camera", Toast.LENGTH_SHORT).show();
                finish();
            }
        }
    }

    // ==================== CAMERA ====================

    private void startCamera() {
        if (camera != null || stopped || !surfaceView.getHolder().getSurface().isValid()) return;
        try {
            int cameraCount   = Camera.getNumberOfCameras();
            int frontCameraId = -1;

            for (int i = 0; i < cameraCount; i++) {
                Camera.CameraInfo info = new Camera.CameraInfo();
                Camera.getCameraInfo(i, info);
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) {
                    frontCameraId = i;
                }
            }

            if (frontCameraId == -1) {
                Log.w(TAG, "Không tìm thấy camera trước, fallback ID=0");
                frontCameraId = 0;
            }

            camera = Camera.open(frontCameraId);
            camera.setPreviewDisplay(surfaceView.getHolder());
            setCameraDisplayOrientation();

            Camera.Parameters parameters = camera.getParameters();
            List<Camera.Size> supported  = parameters.getSupportedPreviewSizes();
            Camera.Size optimalSize      = null;
            for (Camera.Size size : supported) {
                if (size.width <= 1024 && size.height <= 768) {
                    if (optimalSize == null || size.width > optimalSize.width) {
                        optimalSize = size;
                    }
                }
            }
            if (optimalSize != null) {
                parameters.setPreviewSize(optimalSize.width, optimalSize.height);
                camera.setParameters(parameters);
            }

            camera.setPreviewCallback(this);
            camera.startPreview();
            isSafeToCapture = true;

        } catch (Exception e) {
            Log.e(TAG, "Camera error", e);
            Toast.makeText(this, "Không thể mở camera trước", Toast.LENGTH_SHORT).show();
            finish();
        }
    }

    private void setCameraDisplayOrientation() {
        Camera.CameraInfo info = new Camera.CameraInfo();
        int cameraId = 0;
        for (int i = 0; i < Camera.getNumberOfCameras(); i++) {
            Camera.getCameraInfo(i, info);
            if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) {
                cameraId = i;
                break;
            }
        }
        Camera.getCameraInfo(cameraId, info);
        int rotation = getWindowManager().getDefaultDisplay().getRotation();
        int degrees = 0;
        switch (rotation) {
            case Surface.ROTATION_0:   degrees = 0;   break;
            case Surface.ROTATION_90:  degrees = 90;  break;
            case Surface.ROTATION_180: degrees = 180; break;
            case Surface.ROTATION_270: degrees = 270; break;
        }
        int result;
        if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) {
            imageRotation = (info.orientation + degrees) % 360;
            result = (360 - imageRotation) % 360;
        } else {
            imageRotation = (info.orientation - degrees + 360) % 360;
            result = imageRotation;
        }
        camera.setDisplayOrientation(result);
    }

    // ==================== LUỒNG PREVIEW (TỰ ĐỘNG CHECKIN) ====================

    @Override
    public void onPreviewFrame(byte[] data, Camera camera) {
        if (stopped || !ready || !isAutoCheckinMode || isProcessingFrame || !isSafeToCapture) return;
        isProcessingFrame = true;
        byte[] frame = data.clone(); // Camera may reuse its callback buffer before ML Kit completes.

        try {
            Camera.Parameters parameters = camera.getParameters();
            Camera.Size size = parameters.getPreviewSize();

            InputImage image = InputImage.fromByteArray(
                    frame, size.width, size.height, imageRotation, InputImage.IMAGE_FORMAT_NV21);

            faceDetector.process(image)
                    .addOnSuccessListener(faces -> {
                        if (stopped) return;
                        if (faces == null || faces.size() != 1) {
                            isProcessingFrame = false;
                            return;
                        }

                        Face detectedFace = faces.get(0);
                        submitBackground(() -> {
                            try {
                                YuvImage yuvImage = new YuvImage(
                                        frame, ImageFormat.NV21, size.width, size.height, null);
                                ByteArrayOutputStream os = new ByteArrayOutputStream();
                                yuvImage.compressToJpeg(
                                        new Rect(0, 0, size.width, size.height), 75, os);
                                byte[] jpegBytes = os.toByteArray();

                                Bitmap srcBitmap = BitmapFactory.decodeByteArray(
                                        jpegBytes, 0, jpegBytes.length);
                                if (srcBitmap == null) {
                                    isProcessingFrame = false;
                                    return;
                                }

                                // srcBitmap luôn được recycle bên trong helper (kể cả khi createBitmap ném lỗi).
                                Bitmap rotatedBitmap = rotateAndRecycleSource(srcBitmap, imageRotation);

                                Rect bounds = detectedFace.getBoundingBox();
                                int x = Math.max(0, bounds.left);
                                int y = Math.max(0, bounds.top);
                                int w = Math.min(bounds.width(),  rotatedBitmap.getWidth()  - x);
                                int h = Math.min(bounds.height(), rotatedBitmap.getHeight() - y);

                                if (w > 0 && h > 0) {
                                    // rotatedBitmap luôn được recycle trong helper (kể cả khi lỗi/OOM).
                                    Bitmap croppedFace = cropAndRecycleSource(rotatedBitmap, x, y, w, h);
                                    verifyFaceAuto(croppedFace);
                                } else {
                                    rotatedBitmap.recycle();
                                    isProcessingFrame = false;
                                }
                            } catch (Exception e) {
                                Log.e(TAG, "Auto checkin background error", e);
                                isProcessingFrame = false;
                            }
                        });
                    })
                    .addOnFailureListener(e -> {
                        Log.e(TAG, "Auto checkin MLKit error", e);
                        isProcessingFrame = false;
                    });

        } catch (Exception e) {
            Log.e(TAG, "onPreviewFrame error", e);
            isProcessingFrame = false;
        }
    }

    /**
     * Xoay bitmap và đảm bảo {@code src} được recycle trong mọi trường hợp:
     * thành công (nếu bitmap mới là đối tượng khác) hoặc createBitmap ném lỗi.
     * OutOfMemoryError được bọc thành RuntimeException để các khối catch(Exception)
     * ở nơi gọi vẫn chạy và reset trạng thái (isProcessingFrame / resetCaptureState).
     */
    private static Bitmap rotateAndRecycleSource(Bitmap src, int rotationDegrees) {
        Matrix matrix = new Matrix();
        matrix.postRotate(rotationDegrees);
        Bitmap rotated;
        try {
            rotated = Bitmap.createBitmap(src, 0, 0, src.getWidth(), src.getHeight(), matrix, true);
        } catch (OutOfMemoryError oom) {
            src.recycle();
            throw new RuntimeException("Hết bộ nhớ khi xoay bitmap", oom);
        } catch (RuntimeException e) {
            src.recycle();
            throw e;
        }
        if (rotated != src) src.recycle();
        return rotated;
    }

    /**
     * Cắt vùng mặt và đảm bảo {@code src} được recycle trong mọi trường hợp
     * (thành công hoặc createBitmap ném lỗi). OutOfMemoryError được bọc thành
     * RuntimeException để các khối catch(Exception) ở nơi gọi vẫn chạy.
     */
    private static Bitmap cropAndRecycleSource(Bitmap src, int x, int y, int w, int h) {
        Bitmap cropped;
        try {
            cropped = Bitmap.createBitmap(src, x, y, w, h);
        } catch (OutOfMemoryError oom) {
            src.recycle();
            throw new RuntimeException("Hết bộ nhớ khi cắt khuôn mặt", oom);
        } catch (RuntimeException e) {
            src.recycle();
            throw e;
        }
        if (cropped != src) src.recycle();
        return cropped;
    }

    private void verifyFaceAuto(Bitmap currentFaceCrop) {
        if (stopped) { currentFaceCrop.recycle(); return; }
        boolean matched;
        try { matched = FaceVerification.matches(faceMatchHelper, referenceEmbedding, currentFaceCrop); }
        finally { currentFaceCrop.recycle(); }

        if (matched) {
            stopTimeout();
            isSafeToCapture = false;
            runOnUiThread(() -> {
                if (stopped) return;
                tvStatus.setText("Xác thực thành công!");
                Intent result = new Intent();
                result.putExtra(EXTRA_ENTITY_ID, entityId);
                result.putExtra(EXTRA_STUDENT_ID, entityId);
                result.putExtra(RESULT_FACE_MATCHED, true);
                setResult(RESULT_OK, result);
                finish();
            });
        } else {
            runOnUiThread(() -> tvStatus.setText("Khuôn mặt không khớp. Đang quét lại..."));
            timeoutHandler.postDelayed(() -> isProcessingFrame = false, 500);
        }
    }

    // ==================== LUỒNG CHỤP THỦ CÔNG (REGISTER) ====================

    private void capturePhotoManual() {
        isSafeToCapture = false;
        btnCapture.setEnabled(false);
        tvStatus.setText("Đang phân tích ảnh...");

        if (camera == null) {
            Log.e(TAG, "camera NULL khi capturePhotoManual");
            resetCaptureState();
            return;
        }

        camera.setPreviewCallback(null);

        timeoutHandler.postDelayed(() -> {
            if (camera == null) {
                resetCaptureState();
                return;
            }
            try {
                camera.takePicture(
                        null,
                        null,
                        (data, cam) -> {
                            if (data == null || data.length == 0) {
                                runOnUiThread(() -> {
                                    tvStatus.setText("Lỗi lấy dữ liệu ảnh! Hãy thử lại.");
                                    resetCaptureState();
                                });
                                return;
                            }
                            submitBackground(() -> decodeAndRotateBitmap(data));
                        }
                );
            } catch (Exception e) {
                Log.e(TAG, "Lỗi camera.takePicture", e);
                runOnUiThread(() -> {
                    tvStatus.setText("Không thể kết nối phần cứng camera!");
                    resetCaptureState();
                });
            }
        }, 300);
    }

    private void decodeAndRotateBitmap(byte[] data) {
        try {
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(data, 0, data.length, options);
            options.inJustDecodeBounds = false;
            options.inSampleSize = 1;
            while (Math.max(options.outWidth, options.outHeight) / options.inSampleSize > 1600) options.inSampleSize *= 2;
            Bitmap srcBitmap = BitmapFactory.decodeByteArray(data, 0, data.length, options);
            if (srcBitmap == null) {
                runOnUiThread(() -> {
                    tvStatus.setText("Lỗi giải mã hình ảnh!");
                    resetCaptureState();
                });
                return;
            }

            // srcBitmap luôn được recycle bên trong helper (kể cả khi createBitmap ném lỗi).
            Bitmap rotatedBitmap = rotateAndRecycleSource(srcBitmap, imageRotation);

            runOnUiThread(() -> {
                if (stopped) rotatedBitmap.recycle();
                else detectFaceOnMainThread(rotatedBitmap);
            });

        } catch (Exception e) {
            Log.e(TAG, "Lỗi decodeAndRotateBitmap", e);
            runOnUiThread(() -> {
                tvStatus.setText("Lỗi xử lý ảnh.");
                resetCaptureState();
            });
        }
    }

    private void detectFaceOnMainThread(Bitmap rotatedBitmap) {
        InputImage image = InputImage.fromBitmap(rotatedBitmap, 0);

        faceDetector.process(image)
                .addOnSuccessListener(faces -> {
                    if (stopped) { rotatedBitmap.recycle(); return; }
                    if (faces == null || faces.size() != 1) {
                        rotatedBitmap.recycle();
                        tvStatus.setText("Hãy chụp ảnh chỉ có một khuôn mặt.");
                        resetCaptureState();
                        return;
                    }

                    Face detectedFace = faces.get(0);
                    Rect bounds = detectedFace.getBoundingBox();
                    int x = Math.max(0, bounds.left);
                    int y = Math.max(0, bounds.top);
                    int w = Math.min(bounds.width(),  rotatedBitmap.getWidth()  - x);
                    int h = Math.min(bounds.height(), rotatedBitmap.getHeight() - y);

                    if (w <= 0 || h <= 0) {
                        rotatedBitmap.recycle();
                        tvStatus.setText("Vùng khuôn mặt không hợp lệ! Hãy thử lại.");
                        resetCaptureState();
                        return;
                    }

                    Bitmap croppedFace;
                    try {
                        // rotatedBitmap luôn được recycle trong helper (kể cả khi lỗi/OOM).
                        croppedFace = cropAndRecycleSource(rotatedBitmap, x, y, w, h);
                    } catch (RuntimeException cropError) {
                        tvStatus.setText("Vùng khuôn mặt không hợp lệ! Hãy thử lại.");
                        resetCaptureState();
                        return;
                    }

                    if (!submitBackground(() -> processEmbeddingAndSave(croppedFace))) {
                        croppedFace.recycle();
                        isProcessingFrame = false;
                    }
                })
                .addOnFailureListener(e -> {
                    rotatedBitmap.recycle();
                    if (stopped) return;
                    Log.e(TAG, "MLKit faceDetector thất bại", e);
                    tvStatus.setText("Không thể phân tích khuôn mặt. Vui lòng thử lại.");
                    resetCaptureState();
                });
    }

    private void processEmbeddingAndSave(Bitmap croppedFace) {
        try {
            if (stopped) return;
            float[] currentEmbedding = faceMatchHelper.getFaceEmbedding(croppedFace);
            if (!FaceSimilarityCalculator.isValidEmbedding(currentEmbedding)) {
                throw new IllegalStateException("Không thể trích xuất vector khuôn mặt");
            }
            FaceRepository repo = FaceRepository.getInstance(this);
            float[] previous = repo.getEmbedding(entityId, targetFolder);
            if (previous != null && !FaceSimilarityCalculator.isMatch(previous, currentEmbedding)) {
                throw new IllegalArgumentException("Khuôn mặt không khớp với tài khoản hiện tại");
            }
            DuplicateCheckResult duplicate = checkDuplicateFace(currentEmbedding, entityId);
            if (duplicate.isDuplicate()) {
                throw new IllegalArgumentException("Khuôn mặt đã tồn tại: " + duplicate.getMatchedEntityId());
            }
            savePhotoAndReturn(croppedFace, currentEmbedding);
        } catch (Exception e) {
            Log.e(TAG, "Face capture failed", e);
            runOnUiThread(() -> {
                if (!stopped) {
                    tvStatus.setText("Không thể xử lý khuôn mặt. Vui lòng thử lại.");
                    resetCaptureState();
                }
            });
        } finally {
            if (!croppedFace.isRecycled()) croppedFace.recycle();
        }
    }

    // ==================== CÁC HÀM BỔ TRỢ ====================

    /** Match stored vectors; display photos are not part of the matching decision. */
    private DuplicateCheckResult checkDuplicateFace(float[] newEmbedding, String currentEntityId) {
        return FaceRepository.getInstance(this).checkDuplicateFace(newEmbedding, targetFolder, currentEntityId);
    }

    /**
     * Quá tải tương thích ngược (nhận Bitmap) nếu có nơi gọi cũ
     */
    private String checkDuplicateFace(Bitmap newFaceCrop) {
        if (newFaceCrop == null) return null;
        float[] newEmbedding = faceMatchHelper.getFaceEmbedding(newFaceCrop);
        if (!FaceSimilarityCalculator.isValidEmbedding(newEmbedding)) return null;
        DuplicateCheckResult result = checkDuplicateFace(newEmbedding, entityId);
        return result.isDuplicate() ? result.getMatchedEntityId() : null;
    }

    private void resetCaptureState() {
        runOnUiThread(() -> {
            if (stopped || isFinishing()) return;
            try {
                if (camera != null) {
                    camera.startPreview();
                    camera.setPreviewCallback(this);
                }
            } catch (Exception e) {
                Log.e(TAG, "Lỗi restart preview", e);
            }
            isSafeToCapture   = true;
            isProcessingFrame = false;
            btnCapture.setEnabled(true);
        });
    }

    /**
     * Lưu ảnh vào file TẠM THỜI (không xóa file avatar chính thức cũ).
     * Chỉ thực hiện đổi tên và xóa file cũ bên màn hình AddStudentActivity khi nhấn Lưu.
     */
    private void savePhotoAndReturn(Bitmap bitmap, float[] embedding) throws IOException {
        String path = FacePhotoFiles.stage(this, targetFolder, bitmap);
        runOnUiThread(() -> {
            if (stopped || isFinishing()) { FacePhotoFiles.deleteTemp(path); return; }
            Intent result = new Intent();
            result.putExtra(EXTRA_ENTITY_ID, entityId);
            result.putExtra(EXTRA_STUDENT_ID, entityId);
            result.putExtra(RESULT_PHOTO_PATH, path);
            result.putExtra(RESULT_FACE_MATCHED, true);
            result.putExtra(RESULT_FACE_EMBEDDING, embedding);
            setResult(RESULT_OK, result);
            finish();
        });
    }

    // ==================== SURFACE CALLBACKS ====================

    @Override
    public void surfaceCreated(@NonNull SurfaceHolder holder) {
        if (ContextCompat.checkSelfPermission(this, android.Manifest.permission.CAMERA)
                == PackageManager.PERMISSION_GRANTED) {
            startCamera();
        }
    }

    @Override
    public void surfaceChanged(@NonNull SurfaceHolder holder, int format, int width, int height) {
        if (camera != null) {
            try {
                camera.stopPreview();
                camera.setPreviewDisplay(holder);
                camera.setPreviewCallback(this);
                camera.startPreview();
                isSafeToCapture = true;
            } catch (Exception e) {
                Log.e(TAG, "surfaceChanged error", e);
            }
        }
    }

    @Override
    public void surfaceDestroyed(@NonNull SurfaceHolder holder) {
        releaseCamera();
    }

    private void releaseCamera() {
        if (camera != null) {
            isSafeToCapture = false;
            try {
                camera.setPreviewCallback(null);
                camera.stopPreview();
            } catch (RuntimeException e) { Log.w(TAG, "Camera already stopped", e); }
            finally { camera.release(); camera = null; }
        }
    }
}
