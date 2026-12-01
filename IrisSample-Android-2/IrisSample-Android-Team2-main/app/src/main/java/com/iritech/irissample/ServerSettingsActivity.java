
package com.iritech.irissample;

import android.os.Bundle;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;

import com.iritech.irissample.sync.data.AndroidSyncPrefs;
import com.iritech.irissample.sync.data.SQLiteSyncRepository;
import com.iritech.irissample.sync.api.SyncApiFactory;

import java.net.HttpURLConnection;
import java.net.URL;
import java.util.UUID;
import com.iritech.irissample.sync.worker.SyncWorker;

import android.widget.RadioButton;
import com.iritech.irissample.sync.worker.SyncWorkScheduler;

import androidx.appcompat.widget.SwitchCompat;
import androidx.work.WorkManager;
import androidx.lifecycle.LiveData;
import androidx.work.WorkInfo;

import java.util.List;

public class ServerSettingsActivity extends AppCompatActivity {

    private EditText editServerUrl;
    private TextView txtConnectionStatus;
    private AndroidSyncPrefs prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_server_settings);

        prefs = new AndroidSyncPrefs(this);

        SwitchCompat switchAutoSync = findViewById(R.id.switchAutoSync);

        TextView txtAutoSyncStatus =
                findViewById(R.id.txtAutoSyncStatus);

        observeAutoSyncStatus(txtAutoSyncStatus);

        RadioButton radioStandalone =
                findViewById(R.id.radioStandalone);

        RadioButton radioServer =
                findViewById(R.id.radioServer);

        // Hiển thị chế độ đã lưu
        if (prefs.isServerMode()) {
            radioServer.setChecked(true);
        } else {
            radioStandalone.setChecked(true);
        }

        // Lưu chế độ khi người dùng chọn
        radioStandalone.setOnClickListener(v -> {
            prefs.setServerMode(false);
            prefs.setAutoSyncEnabled(false);

            switchAutoSync.setChecked(false);

            SyncWorkScheduler.cancelAllSync(
                    getApplicationContext()
            );

            Toast.makeText(
                    this,
                    "Đã chuyển sang Standalone Mode",
                    Toast.LENGTH_SHORT
            ).show();
        });

        radioServer.setOnClickListener(v -> {
            if (!prefs.isServerMode() && !prefs.isInitialImportDone()) {
                DatabaseHelper.getInstance(this).enqueueAllForSync();
                prefs.setInitialImportDone(true);
            }
            prefs.setServerMode(true);
            SyncWorkScheduler.triggerSyncIfServerMode(this);

            Toast.makeText(
                    this,
                    "Đã chuyển sang chế độ máy chủ",
                    Toast.LENGTH_SHORT
            ).show();
        });


        editServerUrl = findViewById(R.id.editServerUrl);
        txtConnectionStatus = findViewById(R.id.txtConnectionStatus);

        Button btnSaveServer = findViewById(R.id.btnSaveServer);
        Button btnTestConnection = findViewById(R.id.btnTestConnection);

        Button btnSyncNow = findViewById(R.id.btnSyncNow);
        TextView txtSyncStatus = findViewById(R.id.txtSyncStatus);

        String manualWorkId = getPreferences(MODE_PRIVATE).getString("manual_sync_id", null);
        if (manualWorkId != null) {
            try {
                observeSyncStatus(UUID.fromString(manualWorkId), btnSyncNow, txtSyncStatus);
            } catch (IllegalArgumentException ignored) {
                getPreferences(MODE_PRIVATE).edit().remove("manual_sync_id").apply();
            }
        }

        String savedUrl = prefs.getServerUrl();
        editServerUrl.setText(savedUrl.isEmpty()
                ? "http://10.0.2.2:5000/"
                : savedUrl);

        btnSaveServer.setOnClickListener(v -> {
            try {
                String url = validateUrl();
                String oldRawUrl = prefs.getServerUrl();
                String oldUrl = oldRawUrl == null || oldRawUrl.trim().isEmpty()
                        ? "" : SyncApiFactory.normalizeAndValidateBaseUrl(oldRawUrl);

                if (!url.equals(oldUrl)) {
                    com.iritech.irissample.sync.manager.SyncManager running =
                            com.iritech.irissample.sync.manager.SyncManager.getInstanceOrNull();
                    if (running != null && running.isSyncingNow()) {
                        editServerUrl.setError("Đang đồng bộ. Vui lòng thử lại sau khi hoàn tất.");
                        return;
                    }
                    if (oldRawUrl != null && !oldRawUrl.trim().isEmpty()
                            && prefs.isInitialImportDone()) {
                        SQLiteSyncRepository repo = new SQLiteSyncRepository(this);
                        if (repo.getPendingCount() > 0 || repo.getFailedCount() > 0) {
                            editServerUrl.setError("Còn dữ liệu chưa gửi lên máy chủ cũ. Hãy đồng bộ trước khi đổi máy chủ.");
                            return;
                        }
                    }
                    SyncWorkScheduler.cancelAllSync(getApplicationContext());
                    if (oldRawUrl != null && !oldRawUrl.trim().isEmpty()
                            && prefs.isInitialImportDone()) {
                        DatabaseHelper.getInstance(this).clearServerCache();
                        prefs.setLastSeq(0);
                        prefs.setLastSyncTime(0);
                        prefs.setScopeSignature(null);
                        prefs.setScopeInvalid(false);
                        prefs.setInitialImportDone(true);
                    }
                    prefs.setAutoSyncEnabled(false);
                    switchAutoSync.setChecked(false);
                    prefs.clearAuthSession();
                }

                prefs.setServerUrl(url);
                SyncApiFactory.clearCache();

                Toast.makeText(this,
                        "Đã lưu cấu hình máy chủ",
                        Toast.LENGTH_SHORT).show();
            } catch (IllegalArgumentException e) {
                editServerUrl.setError(e.getMessage());
            }
        });

        btnTestConnection.setOnClickListener(v -> testConnection());


        btnSyncNow.setOnClickListener(v -> {
            if (!prefs.isServerMode()) {
                txtSyncStatus.setText("Vui lòng bật chế độ máy chủ");
                Toast.makeText(this,
                        "Chỉ đồng bộ khi sử dụng chế độ máy chủ",
                        Toast.LENGTH_SHORT).show();
                return;
            }

            String token = prefs.getAuthToken();

            if (token == null || token.trim().isEmpty()) {
                txtSyncStatus.setText("Chưa đăng nhập máy chủ");
                Toast.makeText(this,
                        "Cần đăng nhập máy chủ trước khi đồng bộ",
                        Toast.LENGTH_SHORT).show();
                return;
            }

            txtSyncStatus.setText("Đang gửi yêu cầu đồng bộ...");

            try {
                new SQLiteSyncRepository(this).retryFailedChanges();
                UUID workId = SyncWorkScheduler.triggerImmediateSync(getApplicationContext());
                getPreferences(MODE_PRIVATE).edit().putString("manual_sync_id", workId.toString()).apply();
                observeSyncStatus(workId, btnSyncNow, txtSyncStatus);

            } catch (Exception e) {
                txtSyncStatus.setText(
                        "Không thể yêu cầu đồng bộ. Vui lòng thử lại."
                );
            }
        });


        switchAutoSync.setChecked(prefs.isAutoSyncEnabled());

        switchAutoSync.setOnCheckedChangeListener((buttonView, isChecked) -> {

            if (!isChecked) {
                WorkManager.getInstance(getApplicationContext())
                        .cancelUniqueWork(
                                SyncWorkScheduler.PERIODIC_WORK_NAME
                        );

                prefs.setAutoSyncEnabled(false);

                Toast.makeText(this,
                        "Đã tắt tự động đồng bộ",
                        Toast.LENGTH_SHORT).show();
                return;
            }

            if (!prefs.isServerMode()) {
                switchAutoSync.setChecked(false);

                Toast.makeText(this,
                        "Vui lòng bật chế độ máy chủ",
                        Toast.LENGTH_SHORT).show();
                return;
            }

            String token = prefs.getAuthToken();

            if (token == null || token.trim().isEmpty()) {
                switchAutoSync.setChecked(false);

                Toast.makeText(this,
                        "Cần đăng nhập máy chủ trước khi bật đồng bộ tự động",
                        Toast.LENGTH_SHORT).show();
                return;
            }

            try {
                SyncWorkScheduler.schedulePeriodicSync(
                        getApplicationContext()
                );

                prefs.setAutoSyncEnabled(true);

                Toast.makeText(this,
                        "Đã lên lịch tự động đồng bộ",
                        Toast.LENGTH_SHORT).show();

            } catch (Exception e) {
                switchAutoSync.setChecked(false);

                Toast.makeText(this,
                        "Không thể bật đồng bộ tự động. Vui lòng thử lại.",
                        Toast.LENGTH_LONG).show();
            }
        });

    }


    private void observeAutoSyncStatus(TextView txtAutoSyncStatus) {

        WorkManager.getInstance(getApplicationContext())
                .getWorkInfosForUniqueWorkLiveData(
                        SyncWorkScheduler.PERIODIC_WORK_NAME
                )
                .observe(this, workInfos -> {

                    if (workInfos == null || workInfos.isEmpty()) {
                        txtAutoSyncStatus.setText(
                                "Chưa có lịch tự động đồng bộ"
                        );
                        return;
                    }

                    boolean hasActiveWork = false;
                    boolean isRunning = false;

                    for (WorkInfo info : workInfos) {
                        if (info.getState() == WorkInfo.State.RUNNING) {
                            isRunning = true;
                        }

                        if (info.getState() == WorkInfo.State.ENQUEUED
                                || info.getState() == WorkInfo.State.RUNNING) {
                            hasActiveWork = true;
                        }
                    }

                    if (isRunning) {
                        txtAutoSyncStatus.setText(
                                "đồng bộ tự động đang thực hiện đồng bộ..."
                        );
                    } else if (hasActiveWork) {
                        txtAutoSyncStatus.setText(
                                "Đã lên lịch đồng bộ tự động (chu kỳ 15 phút)"
                        );
                    } else {
                        txtAutoSyncStatus.setText(
                                "đồng bộ tự động hiện không có lịch hoạt động"
                        );
                    }
                });
    }


    private LiveData<WorkInfo> manualSyncWork;

    private void observeSyncStatus(UUID workId, Button button, TextView status) {
        if (manualSyncWork != null) manualSyncWork.removeObservers(this);
        button.setEnabled(false);
        status.setText("Đang chờ đồng bộ...");
        manualSyncWork = WorkManager.getInstance(this).getWorkInfoByIdLiveData(workId);
        manualSyncWork.observe(this, work -> {
            if (work == null) {
                button.setEnabled(true);
                status.setText("Không tìm thấy yêu cầu đồng bộ.");
                getPreferences(MODE_PRIVATE).edit().remove("manual_sync_id").apply();
                return;
            }
            button.setEnabled(work.getState().isFinished());
            switch (work.getState()) {
                case ENQUEUED:
                    status.setText(work.getRunAttemptCount() > 0
                            ? "Đang chờ lượt đồng bộ tiếp theo..." : "Đang chờ đồng bộ...");
                    break;
                case BLOCKED:
                    status.setText("Đang chờ lượt đồng bộ trước đó...");
                    break;
                case RUNNING:
                    status.setText("Đang đồng bộ...");
                    break;
                case SUCCEEDED:
                case FAILED:
                    String message = work.getOutputData().getString(SyncWorker.OUTPUT_MESSAGE);
                    status.setText(message != null ? message : work.getState() == WorkInfo.State.SUCCEEDED
                            ? "Đồng bộ thành công." : "Đồng bộ thất bại.");
                    break;
                case CANCELLED:
                    status.setText("Yêu cầu đồng bộ đã bị hủy.");
                    break;
            }
        });
    }

    private String validateUrl() {
        String raw = editServerUrl.getText().toString().trim();

        if (raw.isEmpty()) {
            throw new IllegalArgumentException("Vui lòng nhập Server URL");
        }

        return SyncApiFactory.normalizeAndValidateBaseUrl(raw);
    }

    private void testConnection() {
        final String baseUrl;

        try {
            baseUrl = validateUrl();
        } catch (IllegalArgumentException e) {
            editServerUrl.setError(e.getMessage());
            return;
        }

        txtConnectionStatus.setText("Đang kiểm tra kết nối...");

        new Thread(() -> {
            HttpURLConnection connection = null;
            String result;

            try {
                URL url = new URL(baseUrl + "health");
                connection = (HttpURLConnection) url.openConnection();
                connection.setRequestMethod("GET");
                connection.setConnectTimeout(5000);
                connection.setReadTimeout(5000);

                int status = connection.getResponseCode();

                if (status >= 200 && status < 300) {
                    result = "Kết nối thành công (HTTP " + status + ")";
                } else {
                    result = "Máy chủ phản hồi HTTP " + status;
                }
            } catch (Exception e) {
                result = "Kết nối thất bại. Vui lòng kiểm tra địa chỉ máy chủ và kết nối mạng.";
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }

            final String message = result;
            runOnUiThread(() -> txtConnectionStatus.setText(message));

        }).start();
    }
}
