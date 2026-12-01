package com.iritech.irissample;

import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import com.iritech.irissample.auth.MeResponse;
import com.iritech.irissample.sync.data.AndroidSyncPrefs;

/** Updates only the verified account. Never clears a server cache or edits sync cursors. */
final class ServerLoginCache {
    private ServerLoginCache() { }

    static void save(DatabaseHelper helper, AndroidSyncPrefs prefs, MeResponse.AdminInfo admin, String password) {
        String previous = prefs.getServerAccountId();
        if ((previous != null && !previous.equals(admin.adminId))
                || (previous == null && helper.getLastSeq() > 0) || prefs.isScopeInvalid()) {
            throw new IllegalStateException("Account scope requires coordination");
        }
        String hash = PasswordHash.create(password);
        helper.applyRemote(() -> {
            SQLiteDatabase db = helper.getWritableDatabase();
            if (previous == null) {
                for (String table : new String[]{"students", "subjects", "enrollments", "checkin_history", "email_recipients"}) {
                    try (Cursor c = db.rawQuery("SELECT 1 FROM " + table + " LIMIT 1", null)) {
                        if (c.moveToFirst()) throw new IllegalStateException("Unknown local data scope");
                    }
                }
            }
            try (Cursor c = db.rawQuery("SELECT 1 FROM sync_outbox WHERE table_name='admin' "
                    + "AND status IN ('PENDING','FAILED') AND uuid IN "
                    + "(SELECT uuid FROM admin WHERE admin_id=? OR email=?) LIMIT 1",
                    new String[]{admin.adminId, admin.email})) {
                if (c.moveToFirst()) throw new IllegalStateException("Unsent account changes");
            }
            ContentValues values = new ContentValues();
            values.put("email", admin.email);
            values.put("full_name", admin.fullName);
            values.put("role", admin.role);
            values.put("password", hash);
            values.put("is_first_login", admin.isFirstLogin);
            if (admin.uuid != null && !admin.uuid.trim().isEmpty()) values.put("uuid", admin.uuid);
            int updated = db.update("admin", values, "admin_id=?", new String[]{admin.adminId});
            if (updated == 0) {
                values.put("admin_id", admin.adminId);
                db.insertOrThrow("admin", null, values);
            } else if (updated != 1) throw new IllegalStateException("Account update failed");
        });
    }
}
