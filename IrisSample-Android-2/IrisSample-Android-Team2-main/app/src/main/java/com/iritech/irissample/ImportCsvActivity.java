package com.iritech.irissample;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AppCompatActivity;
import com.iritech.irissample.database.StudentEntity;
import com.iritech.irissample.database.face.FaceRepository;
import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class ImportCsvActivity extends AppCompatActivity {
    private static final int REQUEST_CODE_PICK_CSV = 1;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private String subjectId;
    private String currentUserEmail;
    private android.app.ProgressDialog progress;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        subjectId = getIntent().getStringExtra("subject_id");
        currentUserEmail = getIntent().getStringExtra("USER_EMAIL");
        if (!canImportStudents()) {
            Toast.makeText(this, "Bạn không có quyền import sinh viên", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        if (state == null) {
            Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*");
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            startActivityForResult(intent, REQUEST_CODE_PICK_CSV);
        }
    }

    @Override protected void onActivityResult(int request, int result, @Nullable Intent data) {
        super.onActivityResult(request, result, data);
        if (request != REQUEST_CODE_PICK_CSV) return;
        if (result != Activity.RESULT_OK || data == null || data.getData() == null
                || !canImportStudents()) {
            finish();
            return;
        }
        Uri uri = data.getData();
        progress = new android.app.ProgressDialog(this);
        progress.setMessage(getString(R.string.csv_import_processing));
        progress.setIndeterminate(true);
        progress.setCancelable(false);
        progress.show();
        worker.execute(() -> importCsv(uri));
    }

    private void importCsv(Uri uri) {
        if (!canImportStudents()) {
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing()) return;
                dismissProgress();
                finish();
                Toast.makeText(this, "Bạn không có quyền import sinh viên", Toast.LENGTH_LONG).show();
            });
            return;
        }
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            if (in == null) throw new IllegalArgumentException("Không thể mở file CSV");
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
                StudentCsvParser.Result parsed = StudentCsvParser.parse(reader);
                FaceRepository repo = FaceRepository.getInstance(this);
                StudentImport.Result outcome = StudentImport.save(parsed, repo, subjectId, this::canImportStudents);
                if (outcome.added > 0) com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                int count = 0, existing = 0, failed = parsed.skipped;
                for (StudentEntity student : parsed.students) {
                    try {
                        boolean isNew = repo.students().getById(student.studentId) == null;
                        if (!isNew) {
                            new com.iritech.irissample.database.StudentRepository(
                                    com.iritech.irissample.database.face.FaceDatabase.getInstance(this))
                                    .enrollExisting(student.studentId, subjectId);
                            existing++;
                            continue;
                        }
                        repo.saveStudent(student, subjectId, false, false);
                        count++;
                    } catch (RuntimeException saveError) { failed++; }
                }
                if (count + existing > 0) {
                    com.iritech.irissample.sync.worker.SyncWorkScheduler.triggerSyncIfServerMode(this);
                }
                final int imported = count, alreadyPresent = existing, skipped = failed;
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    dismissProgress();
                    new android.app.AlertDialog.Builder(this).setTitle("Kết quả Import CSV")
                            .setMessage(outcome.summary()).setPositiveButton("OK", (dialog, which) -> {
                                if (outcome.added + outcome.existing > 0) setResult(RESULT_OK);
                                finish();
                            }).setOnCancelListener(dialog -> {
                                if (outcome.added + outcome.existing > 0) setResult(RESULT_OK);
                                finish();
                            }).show();
                });
            }
        } catch (Exception e) {
            runOnUiThread(() -> {
                if (isDestroyed() || isFinishing()) return;
                dismissProgress();
                finish();
                Toast.makeText(this, UserErrorMessages.from(e, "Không thể nhập dữ liệu CSV. Vui lòng kiểm tra file và thử lại."), Toast.LENGTH_LONG).show();
            });
        }
    }

    private boolean canImportStudents() {
        return AccessPolicy.matchesIntentEmail(getIntent())
                && AccessPolicy.can(DatabaseHelper.getInstance(this), AccessPolicy.Action.STUDENT_IMPORT, subjectId);
    }

    private void dismissProgress() {
        if (progress != null) {
            progress.dismiss();
            progress = null;
        }
    }

    @Override protected void onDestroy() {
        dismissProgress();
        worker.shutdown();
        super.onDestroy();
    }
}
