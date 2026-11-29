package com.iritech.irissample;

import android.Manifest;
import android.content.Intent;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import android.app.ProgressDialog;
import android.content.DialogInterface;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import java.io.File;
import java.util.List;

/**
 * Activity quản lý Backup và Restore Database
 * CHỈ Super Admin mới có quyền truy cập activity này
 * 
 * Chức năng:
 * - Backup database ra file mã hóa
 * - Restore database từ bản sao lưu
 * - Xem thông tin backup
 * - Xóa backup cũ
 */
public class BackupRestoreActivity extends AppCompatActivity {
    
    private static final int REQUEST_STORAGE_PERMISSION = 200;
    private static final int EXPORT_BACKUP = 201, IMPORT_BACKUP = 202;
    private File pendingExport;
    
    private Button btnBackup;
    private Button btnRestore;
    private Button btnViewBackups;
    private Button btnDeleteBackups;
    private TextView textViewBackupInfo;
    private TextView textViewStatus;
    
    private BackupRestoreHelper backupHelper;
    private DatabaseHelper dbHelper;
    private String currentUserEmail;
    
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_backup_restore);
        
        // Khởi tạo helpers
        backupHelper = new BackupRestoreHelper(this);
        dbHelper = DatabaseHelper.getInstance(this);
        
        // Lấy email user hiện tại
        currentUserEmail = getIntent().getStringExtra("USER_EMAIL");
        if (!AccessPolicy.matchesIntentEmail(getIntent())
                || !AccessPolicy.require(this, dbHelper, AccessPolicy.Action.BACKUP, null)) {
            finish();
            return;
        }
        currentUserEmail = AccessPolicy.email();
        
        // Kiểm tra quyền Super Admin
        if (!isSuperAdmin()) {
            Toast.makeText(this, "Chỉ Super Admin mới có quyền truy cập!", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        
        initializeViews();
        setupListeners();
        if (savedInstanceState != null && savedInstanceState.getString("pending_export") != null) {
            pendingExport = new File(savedInstanceState.getString("pending_export"));
        }
        checkStoragePermission();
        updateBackupInfo();
    }
    
    private void initializeViews() {
        btnBackup = findViewById(R.id.btnBackup);
        btnRestore = findViewById(R.id.btnRestore);
        btnViewBackups = findViewById(R.id.btnViewBackups);
        btnDeleteBackups = findViewById(R.id.btnDeleteBackups);
        textViewBackupInfo = findViewById(R.id.textViewBackupInfo);
        textViewStatus = findViewById(R.id.textViewStatus);
    }
    
    private void setupListeners() {
        btnBackup.setOnClickListener(v -> showBackupDialog());
        btnRestore.setOnClickListener(v -> showRestoreDialog());
        btnViewBackups.setOnClickListener(v -> showBackupsList());
        btnDeleteBackups.setOnClickListener(v -> confirmDeleteAllBackups());
    }
    
    /**
     * Kiểm tra user có phải Super Admin không
     */
    private boolean isSuperAdmin() {
        if (currentUserEmail == null) {
            return false;
        }
        Cursor cursor = dbHelper.getAdminByEmail(currentUserEmail);
        if (cursor != null && cursor.moveToFirst()) {
            String role = cursor.getString(cursor.getColumnIndexOrThrow(DatabaseHelper.COL_ADMIN_ROLE));
            cursor.close();
            return "SUPER_ADMIN".equals(role);
        } else if (cursor != null) {
            cursor.close(); // truy vấn rỗng: vẫn phải đóng Cursor
        }
        return false;
    }
    
    /**
     * Kiểm tra quyền truy cập storage
     */
    private void checkStoragePermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && Build.VERSION.SDK_INT <= 28) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE)
                    != PackageManager.PERMISSION_GRANTED) {
                ActivityCompat.requestPermissions(this,
                        new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE,
                                Manifest.permission.READ_EXTERNAL_STORAGE},
                        REQUEST_STORAGE_PERMISSION);
            }
        }
    }
    
    @Override
    public void onRequestPermissionsResult(int requestCode, @NonNull String[] permissions,
                                          @NonNull int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_STORAGE_PERMISSION) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                Toast.makeText(this, "Quyền truy cập bộ nhớ đã được cấp", Toast.LENGTH_SHORT).show();
            } else {
                Toast.makeText(this, "Cần quyền truy cập bộ nhớ để sao lưu và khôi phục",
                        Toast.LENGTH_LONG).show();
            }
        }
    }
    
    /**
     * Hiển thị dialog để backup database
     */
    private void showBackupDialog() {
        AlertDialog.Builder builder = new AlertDialog.Builder(this);
        builder.setTitle("Sao lưu dữ liệu");
        builder.setMessage("Nhập mật khẩu Super Admin để mã hóa bản sao lưu.\n\n" +
                          "LƯU Ý: Hãy nhớ mật khẩu này! Bạn sẽ cần nó để khôi phục sau này.");
        
        // Tạo input field cho password
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setHint("Mật khẩu Super Admin");
        input.setBackgroundResource(R.drawable.edit_text_background);
        builder.setView(PasswordUi.withShowToggle(this, input));
        
        builder.setPositiveButton("Sao lưu", null);
        builder.setNegativeButton("Hủy", null);
        AlertDialog dialog = builder.create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(view -> {
            String password = input.getText().toString().trim();
            
            if (password.isEmpty()) {
                input.setError("Vui lòng nhập mật khẩu");
                input.requestFocus();
                return;
            }
            
            // Verify password trước khi backup
            if (!dbHelper.verifyAdminPassword(currentUserEmail, password)) {
                input.setError("Mật khẩu không đúng!");
                input.requestFocus();
                return;
            }
            
            dialog.dismiss();
            performBackup(password);
        }));
        dialog.show();
    }
    
    /**
     * Thực hiện backup database
     */
    private void performBackup(String password) {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) return;
        ProgressDialog progressDialog = new ProgressDialog(this);
        progressDialog.setMessage("Đang sao lưu dữ liệu...");
        activeProgress = progressDialog;
        progressDialog.setCancelable(false);
        progressDialog.show();
        
        // Chạy backup trong background thread
        new Thread(() -> {
            if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) {
                runOnUiThread(progressDialog::dismiss);
                return;
            }
            File backupFile = backupHelper.backupDatabase(password);
            
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed()) return;
                progressDialog.dismiss();
                
                if (backupFile != null) {
                    BackupRestoreHelper.BackupInfo info = backupHelper.getBackupInfo(backupFile);
                    pendingExport = backupFile;
                    
                    new AlertDialog.Builder(this)
                        .setTitle("Sao lưu thành công!")
                        .setMessage("Bản sao lưu đã được lưu tại:\n\n" +
                                   info.filePath + "\n\n" +
                                   "Kích thước: " + info.getFormattedSize() + "\n" +
                                   "Thời gian: " + info.getFormattedDate() + "\n\n" +
                                   "Hãy xuất file ra thiết bị để giữ bản sao lưu khi gỡ ứng dụng. Nhớ mật khẩu để khôi phục.")
                        .setPositiveButton("Lưu ra thiết bị", (d, w) -> exportBackup())
                        .setNegativeButton("Để sau", null)
                        .show();
                    
                    updateBackupInfo();
                } else {
                    new AlertDialog.Builder(this)
                        .setTitle("Sao lưu thất bại")
                        .setMessage("Không thể tạo bản sao lưu. Vui lòng kiểm tra:\n" +
                                   "- Quyền truy cập bộ nhớ\n" +
                                   "- Dung lượng đĩa còn trống")
                        .setPositiveButton("OK", null)
                        .show();
                }
            });
        }).start();
    }
    
    /**
     * Hiển thị dialog để restore database
     */
    private void showRestoreDialog() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*");
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        startActivityForResult(picker, IMPORT_BACKUP);
    }

    private void showRestoreDialog(File latestBackup) {
        BackupRestoreHelper.BackupInfo info = backupHelper.getBackupInfo(latestBackup);
        
        AlertDialog.Builder builder = new AlertDialog.Builder(this);
        builder.setTitle("Khôi phục dữ liệu");
        builder.setMessage("Tìm thấy bản sao lưu:\n\n" +
                          "Tên: " + info.fileName + "\n" +
                          "Kích thước: " + info.getFormattedSize() + "\n" +
                          "Thời gian: " + info.getFormattedDate() + "\n\n" +
                          "CẢNH BÁO: Khôi phục sẽ XÓA TOÀN BỘ dữ liệu hiện tại!\n\n" +
                          "Nhập mật khẩu Super Admin đã dùng để mã hóa file này:");
        
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setHint("Mật khẩu");
        input.setBackgroundResource(R.drawable.edit_text_background);
        builder.setView(PasswordUi.withShowToggle(this, input));
        
        builder.setPositiveButton("Khôi phục", null);
        builder.setNegativeButton("Hủy", null);
        AlertDialog dialog = builder.create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(view -> {
            String password = input.getText().toString().trim();
            
            if (password.isEmpty()) {
                input.setError("Vui lòng nhập mật khẩu");
                input.requestFocus();
                return;
            }
            
            dialog.dismiss();
            performRestore(latestBackup, password);
        }));
        dialog.show();
    }
    
    /**
     * Thực hiện restore database
     */
    private void performRestore(File backupFile, String password) {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) return;
        ProgressDialog progressDialog = new ProgressDialog(this);
        progressDialog.setMessage("Đang khôi phục dữ liệu...");
        activeProgress = progressDialog;
        progressDialog.setCancelable(false);
        progressDialog.show();
        
        // Chạy restore trong background thread
        new Thread(() -> {
            if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) {
                runOnUiThread(progressDialog::dismiss);
                return;
            }
            boolean success = backupHelper.restoreDatabase(backupFile, password);
            dbHelper = DatabaseHelper.getInstance(this);
            
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed()) return;
                progressDialog.dismiss();
                
                if (success) {
                    new AlertDialog.Builder(this)
                        .setTitle("Khôi phục thành công!")
                        .setMessage("Dữ liệu đã được khôi phục.\n\n" +
                                   "App sẽ khởi động lại để áp dụng thay đổi.")
                        .setCancelable(false)
                        .setPositiveButton("Khởi động lại", (dialog, which) -> {
                            // Restart app
                            restartApp();
                        })
                        .show();
                } else {
                    new AlertDialog.Builder(this)
                        .setTitle("Khôi phục thất bại")
                        .setMessage("Không thể khôi phục dữ liệu.\n\n" +
                                   "Nguyên nhân có thể:\n" +
                                   "- Sai mật khẩu\n" +
                                   "- Bản sao lưu bị hỏng\n" +
                                   "- File không phải do app này tạo ra")
                        .setPositiveButton("Thử lại", (dialog, which) -> showRestoreDialog())
                        .setNegativeButton("Hủy", null)
                        .show();
                }
            });
        }).start();
    }
    
    /**
     * Hiển thị danh sách các bản sao lưu
     */
    private void showBackupsList() {
        List<File> allBackups = backupHelper.getAllBackups();
        
        if (allBackups == null || allBackups.isEmpty()) {
            Toast.makeText(this, "Không có bản sao lưu nào", Toast.LENGTH_SHORT).show();
            return;
        }
        
        String[] items = new String[allBackups.size()];
        for (int i = 0; i < allBackups.size(); i++) {
            BackupRestoreHelper.BackupInfo info = backupHelper.getBackupInfo(allBackups.get(i));
            if (info != null) {
                items[i] = info.fileName + "\n(" + info.getFormattedSize() + " - " + info.getFormattedDate() + ")";
            } else {
                items[i] = allBackups.get(i).getName();
            }
        }
        
        new AlertDialog.Builder(this)
            .setTitle("Danh sách bản sao lưu (" + allBackups.size() + ")")
            .setItems(items, (dialog, which) -> {
                File selected = allBackups.get(which);
                BackupRestoreHelper.BackupInfo info = backupHelper.getBackupInfo(selected);
                if (info != null) {
                    new AlertDialog.Builder(this)
                        .setTitle("Chi tiết bản sao lưu")
                        .setMessage("Tên: " + info.fileName + "\n\n"
                                  + "Đường dẫn: " + info.filePath + "\n\n"
                                  + "Kích thước: " + info.getFormattedSize() + "\n\n"
                                  + "Thời gian: " + info.getFormattedDate())
                        .setPositiveButton("Phục hồi từ bản này", (d, w) -> showRestoreDialog(selected))
                        .setNegativeButton("Đóng", null)
                        .show();
                }
            })
            .setNegativeButton("Đóng", null)
            .show();
    }
    
    /**
     * Xác nhận xóa tất cả backup
     */
    private void confirmDeleteAllBackups() {
        new AlertDialog.Builder(this)
            .setTitle("Xóa tất cả bản sao lưu")
            .setMessage("Bạn có chắc muốn xóa TẤT CẢ bản sao lưu?\n\n" +
                       "Hành động này KHÔNG THỂ HOÀN TÁC!")
            .setPositiveButton("Xóa", (dialog, which) -> deleteAllBackups())
            .setNegativeButton("Hủy", null)
            .show();
    }
    
    /**
     * Xóa tất cả bản sao lưu
     */
    private void deleteAllBackups() {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) return;
        int backupCount = backupHelper.getAllBackups().size();
        int deletedCount = backupHelper.deleteAllBackups();
        int remainingCount = backupHelper.getAllBackups().size();
        String message;
        if (deletedCount > 0 && remainingCount > 0) {
            message = "Đã xóa " + deletedCount + " bản sao lưu, còn " + remainingCount + " bản chưa xóa được";
        } else if (deletedCount > 0) {
            message = "Đã xóa " + deletedCount + " bản sao lưu";
        } else if (backupCount > 0 || remainingCount > 0) {
            message = "Không thể xóa bản sao lưu. Vui lòng thử lại";
        } else {
            message = "Không có bản sao lưu nào để xóa";
        }
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
        updateBackupInfo();
    }
    
    /**
     * Cập nhật thông tin backup hiện tại
     */
    private void updateBackupInfo() {
        File latestBackup = backupHelper.findLatestBackup();
        btnRestore.setEnabled(true);
        
        if (latestBackup != null) {
            BackupRestoreHelper.BackupInfo info = backupHelper.getBackupInfo(latestBackup);
            textViewBackupInfo.setText("Bản sao lưu gần nhất:\n\n" +
                                      "Tên: " + info.fileName + "\n" +
                                      "Kích thước: " + info.getFormattedSize() + "\n" +
                                      "Thời gian: " + info.getFormattedDate());
            textViewBackupInfo.setVisibility(View.VISIBLE);
            
            btnDeleteBackups.setEnabled(true);
        } else {
            textViewBackupInfo.setText("Chưa có bản sao lưu nào");
            textViewBackupInfo.setVisibility(View.VISIBLE);
            
            btnDeleteBackups.setEnabled(false);
        }
    }
    
    /**
     * Restart app
     */
    private void restartApp() {
        android.content.Intent intent = getPackageManager()
            .getLaunchIntentForPackage(getPackageName());
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_CLEAR_TOP);
        intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(intent);
        finish();
        System.exit(0);
    }
    private void exportBackup() {
        if (!AccessPolicy.can(dbHelper, AccessPolicy.Action.BACKUP, null)) return;
        if (pendingExport == null) return;
        Intent picker = new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/octet-stream");
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.putExtra(Intent.EXTRA_TITLE, pendingExport.getName());
        startActivityForResult(picker, EXPORT_BACKUP);
    }

    private ProgressDialog activeProgress;

    @Override protected void onDestroy() {
        if (activeProgress != null && activeProgress.isShowing()) {
            try { activeProgress.dismiss(); } catch (IllegalArgumentException ignored) { }
        }
        activeProgress = null;
        super.onDestroy();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        if (pendingExport != null) state.putString("pending_export", pendingExport.getPath());
        super.onSaveInstanceState(state);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (result != RESULT_OK || data == null || data.getData() == null) return;
        if (request != EXPORT_BACKUP && request != IMPORT_BACKUP) return;
        android.net.Uri uri = data.getData();
        new Thread(() -> {
            try {
                File local = request == EXPORT_BACKUP ? pendingExport : new File(getCacheDir(), "selected_backup.enc");
                if (local == null) throw new java.io.IOException("Không tìm thấy bản sao lưu");
                try (InputStream in = request == EXPORT_BACKUP ? new FileInputStream(local) : getContentResolver().openInputStream(uri);
                     OutputStream out = request == EXPORT_BACKUP ? getContentResolver().openOutputStream(uri) : new FileOutputStream(local)) {
                    if (in == null || out == null) throw new java.io.IOException("Không thể mở file đã chọn");
                    byte[] buffer = new byte[8192];
                    int n;
                    while ((n = in.read(buffer)) != -1) out.write(buffer, 0, n);
                }
                runOnUiThread(() -> {
                    if (isDestroyed() || isFinishing()) return;
                    if (request == IMPORT_BACKUP) showRestoreDialog(local);
                    else Toast.makeText(this, "Đã xuất bản sao lưu. File này được giữ khi gỡ ứng dụng.", Toast.LENGTH_LONG).show();
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    if (!isDestroyed() && !isFinishing()) Toast.makeText(this, "Không thể đọc/ghi bản sao lưu", Toast.LENGTH_LONG).show();
                });
            }
        }).start();
    }

}
