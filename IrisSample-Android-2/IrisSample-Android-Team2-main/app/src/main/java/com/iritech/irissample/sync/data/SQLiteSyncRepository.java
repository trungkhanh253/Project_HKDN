
package com.iritech.irissample.sync.data;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.util.Log;

import com.iritech.irissample.DatabaseHelper;
import com.iritech.irissample.CheckinCredential;
import com.iritech.irissample.PasswordHash;
import com.iritech.irissample.database.face.FaceEmbeddingConverter;
import com.iritech.irissample.sync.model.SyncChange;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;

public class SQLiteSyncRepository implements SyncRepository, AutoCloseable {

    private static final String TAG = "SQLiteSyncRepository";
    private static final int MAX_RETRIES = 5;
    // Deferred partial patches must retain explicit nulls (including avatar removals).
    private static final com.google.gson.Gson SYNC_JSON = new com.google.gson.GsonBuilder().serializeNulls().create();

    private final DatabaseHelper dbHelper;
    private final Context context;

    private static final Set<String> SYNC_TABLES =
            new HashSet<>(Arrays.asList(
                    "admin",
                    "subjects",
                    "students",
                    "enrollments",
                    "checkin_history",
                    "email_recipients"
            ));

    public SQLiteSyncRepository(Context context) {
        this.context = context.getApplicationContext();
        this.dbHelper = DatabaseHelper.getInstance(
                context.getApplicationContext()
        );
    }

    @Override
    public void close() {
        // DatabaseHelper là singleton dùng chung toàn ứng dụng, không đóng kết nối ở đây
        // để tránh gây IllegalStateException cho các Activity và luồng nền khác.
    }

    @Override
    public long getLastSeq() {
        return dbHelper.getLastSeq();
    }

    @Override
    public void setLastSeq(long seq) {
        dbHelper.setLastSeq(seq);
    }


    @Override
    public List<SyncChange> getPendingChanges(int limit) {
        List<SyncChange> changes = new ArrayList<>();
        List<String> missingPayloadIds = new ArrayList<>();

        if (limit <= 0) {
            return changes;
        }

        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.execSQL("UPDATE sync_outbox SET status='PENDING' " +
                        "WHERE status='FAILED' AND retry_count < " + MAX_RETRIES + " AND next_retry_at <= ?",
                new Object[]{System.currentTimeMillis()});

        String sql =
                "SELECT change_id, uuid, table_name, operation, " +
                        "payload, updated_at, password_changed " +
                        "FROM sync_outbox " +
                        "WHERE status = 'PENDING' AND next_retry_at <= " + System.currentTimeMillis() + " " +
                        "ORDER BY change_id ASC";

        try (Cursor cursor = db.rawQuery(
                sql,
                null
        )) {
            while (changes.size() < limit && cursor.moveToNext()) {

                String changeId = cursor.getString(0);
                String uuid = cursor.getString(1);
                String tableName = cursor.getString(2);
                String operation = cursor.getString(3);
                String payloadText = cursor.getString(4);
                long updatedAt = cursor.getLong(5);
                boolean passwordChanged = cursor.getInt(6) != 0;

                JsonObject payload = null;

                if (!"DELETE".equalsIgnoreCase(operation)) {

                    try {
                        if (payloadText != null && !payloadText.trim().isEmpty()) {
                            payload = new JsonParser().parse(payloadText).getAsJsonObject();
                        } else {
                            payload = loadPayload(db, tableName, uuid);
                        }
                    } catch (RuntimeException e) {
                        android.util.Log.w("SYNC_REPO", "Invalid payload for change_id=" + changeId, e);
                    }

                    if (payload == null) {
                        missingPayloadIds.add(changeId);
                        continue;
                    }
                    // Stored payloads are partial repair patches. Do not attach
                    // unrelated local media; full row payloads already include it.
                    payload = sanitizePushPayload(tableName, payload,
                            "INSERT".equalsIgnoreCase(operation) || passwordChanged);
                }

                SyncChange change = new SyncChange(
                        changeId,
                        uuid,
                        tableName,
                        operation,
                        payload,
                        updatedAt
                );

                changes.add(change);
            }
        }

        // Quarantine broken rows after closing the read cursor. Otherwise the
        // same first page can block every valid change behind it indefinitely.
        markFailed(missingPayloadIds, "Local payload is missing or invalid");

        return changes;
    }


    @Override
    public int getPendingCount() {
        return countByStatus("PENDING");
    }

    @Override
    public int getFailedCount() {
        return countByStatus("FAILED");
    }

    public boolean hasDueFailedChanges() {
        try (Cursor cursor = dbHelper.getReadableDatabase().rawQuery(
                "SELECT 1 FROM sync_outbox WHERE status='FAILED' AND retry_count < " + MAX_RETRIES + " AND next_retry_at <= ? LIMIT 1",
                new String[]{String.valueOf(System.currentTimeMillis())})) {
            return cursor.moveToFirst();
        }
    }

    public void retryFailedChanges() {
        dbHelper.getWritableDatabase().execSQL(
                "UPDATE sync_outbox SET status='PENDING', retry_count=0, next_retry_at=0, last_error=NULL " +
                        "WHERE status='FAILED'");
    }

    private int countByStatus(String status) {

        SQLiteDatabase db = dbHelper.getReadableDatabase();

        try (Cursor cursor = db.rawQuery(
                "SELECT COUNT(*) FROM sync_outbox WHERE status = ?",
                new String[]{status}
        )) {
            if (cursor.moveToFirst()) {
                return cursor.getInt(0);
            }
        }

        return 0;
    }

    @Override
    public void enqueueAllForSync() {
        dbHelper.enqueueAllForSync();
    }


    @Override
    public void markSynced(List<String> changeIds) {
        if (changeIds == null || changeIds.isEmpty()) return;

        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();

        try {
            for (String changeId : changeIds) {
                db.delete(
                        "sync_outbox",
                        "change_id = ? AND status = 'PENDING'",
                        new String[]{changeId}
                );
            }

            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    @Override
    public void markFailed(
            List<String> changeIds,
            String errorMessage
    ) {
        if (changeIds == null || changeIds.isEmpty()) return;

        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();

        try {
            for (String changeId : changeIds) {
                db.execSQL("UPDATE sync_outbox SET status='FAILED', " +
                                "retry_count=MIN(retry_count + 1, 16), last_error=?, " +
                                "next_retry_at=? + MIN(3600000, 60000 * (1 << MIN(retry_count, 6))) " +
                                "WHERE change_id=? AND status='PENDING'",
                        new Object[]{errorMessage, System.currentTimeMillis(), changeId});
            }

            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }

    @Override
    public void recordBatchFailure(
            List<String> changeIds,
            String errorMessage
    ) {
        if (changeIds == null || changeIds.isEmpty()) return;

        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();

        try {
            for (String changeId : changeIds) {
                db.execSQL(
                        "UPDATE sync_outbox " +
                                "SET retry_count = MIN(retry_count + 1, 16), " +
                                "last_error = ?, " +
                                "next_retry_at = ? + MIN(3600000, 60000 * (1 << MIN(retry_count, 6))), " +
                                "status = CASE " +
                                "WHEN retry_count + 1 >= ? THEN 'FAILED' " +
                                "ELSE 'PENDING' END " +
                                "WHERE change_id = ? AND status = 'PENDING'",
                        new Object[]{
                                errorMessage,
                                System.currentTimeMillis(),
                                MAX_RETRIES,
                                changeId
                        }
                );
            }

            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
        }
    }




    @Override
    public void applyPulledChanges(
            List<SyncChange> changes,
            long newSeq
    ) {
        if (changes == null) {
            throw new IllegalArgumentException(
                    "changes cannot be null"
            );
        }

        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();

        try {
            long currentSeq = 0;

            try (Cursor cursor = db.rawQuery(
                    "SELECT meta_value FROM sync_meta " +
                            "WHERE meta_key = 'last_seq'",
                    null
            )) {
                if (cursor.moveToFirst()) {
                    currentSeq = Long.parseLong(cursor.getString(0));
                }
            }

            if (newSeq < currentSeq) {
                throw new IllegalArgumentException(
                        "newSeq cannot be smaller than currentSeq"
                );
            }

            long previousSeq = currentSeq;

            // Kiểm tra thứ tự các thay đổi trước khi ghi SQLite
            for (SyncChange change : changes) {
                if (change == null || !change.isValidChange()) {
                    throw new IllegalArgumentException(
                            "Invalid pulled change"
                    );
                }

                Long seq = change.getSeq();

                if (seq == null ||
                        seq <= previousSeq ||
                        seq > newSeq) {
                    throw new IllegalArgumentException(
                            "Invalid pull sequence: " + seq
                    );
                }

                previousSeq = seq;
            }

            if (!changes.isEmpty() && previousSeq != newSeq) {
                throw new IllegalArgumentException(
                        "newSeq does not match last change seq"
                );
            }

            // Chặn trigger tạo outbox khi Pull
            ContentValues suppression = new ContentValues();
            suppression.put("is_suppressed", 1);

            int affected = db.update(
                    "sync_state",
                    suppression,
                    "id = 1",
                    null
            );

            if (affected != 1) {
                throw new IllegalStateException(
                        "sync_state is not initialized"
                );
            }

            // Apply server changes held while the same row had a local outbox entry.
            try (Cursor deferred = db.rawQuery(
                    "SELECT seq, change_json FROM sync_deferred ORDER BY seq", null)) {
                while (deferred.moveToNext()) {
                    SyncChange saved = SYNC_JSON.fromJson(
                            deferred.getString(1), SyncChange.class);
                    if (saved == null || !saved.isValidChange()) {
                        throw new IllegalStateException("Invalid deferred server change");
                    }
                    if (hasLocalPendingChange(db, saved)) continue;
                    // Remove first so upsert can requeue a row whose parent is
                    // still missing. The transaction restores it on failure.
                    db.delete("sync_deferred", "seq=?",
                            new String[]{String.valueOf(deferred.getLong(0))});
                    if (saved.isDelete()) deleteRemoteChange(db, saved);
                    else upsertRemoteChange(db, saved);
                }
            }

            // Áp dụng các thay đổi theo thứ tự ưu tiên bảng cha trước, bảng con sau
            List<SyncChange> sortedChanges = new java.util.ArrayList<>(changes);
            java.util.Collections.sort(sortedChanges, (c1, c2) ->
                    Integer.compare(getTablePriority(c1.getTableName()), getTablePriority(c2.getTableName())));

            for (SyncChange change : sortedChanges) {
                String table = change.getTableName();

                if (!SYNC_TABLES.contains(table)) {
                    throw new IllegalArgumentException(
                            "Unsupported table: " + table
                    );
                }

                if (hasLocalPendingChange(db, change)) {
                    ContentValues deferred = new ContentValues();
                    deferred.put("seq", change.getSeq());
                    deferred.put("change_json", SYNC_JSON.toJson(change));
                    db.insertWithOnConflict("sync_deferred", null, deferred,
                            SQLiteDatabase.CONFLICT_REPLACE);
                    continue;
                }

                if (change.isDelete()) {
                    deleteRemoteChange(db, change);
                } else {
                    upsertRemoteChange(db, change);
                }
            }

            // Lưu last_seq trong cùng transaction
            ContentValues meta = new ContentValues();
            meta.put("meta_key", "last_seq");
            meta.put("meta_value", String.valueOf(newSeq));

            db.insertWithOnConflict(
                    "sync_meta",
                    null,
                    meta,
                    SQLiteDatabase.CONFLICT_REPLACE
            );

            // Bật lại trigger
            suppression.put("is_suppressed", 0);

            db.update(
                    "sync_state",
                    suppression,
                    "id = 1",
                    null
            );

            db.setTransactionSuccessful();

        } finally {
            db.endTransaction();
        }
    }




    private JsonObject loadPayload(
            SQLiteDatabase db,
            String tableName,
            String uuid
    ) {
        if (!SYNC_TABLES.contains(tableName)) {
            throw new IllegalArgumentException(
                    "Unsupported sync table: " + tableName
            );
        }

        try (Cursor cursor = db.query(
                tableName,
                null,
                "uuid = ?",
                new String[]{uuid},
                null,
                null,
                null,
                "1"
        )) {
            if (!cursor.moveToFirst()) {
                return null;
            }

            return cursorToJson(cursor);
        }
    }

    private JsonObject cursorToJson(Cursor cursor) {
        JsonObject json = new JsonObject();

        for (int i = 0; i < cursor.getColumnCount(); i++) {
            String column = cursor.getColumnName(i);

            switch (cursor.getType(i)) {
                case Cursor.FIELD_TYPE_NULL:
                    json.add(column, JsonNull.INSTANCE);
                    break;

                case Cursor.FIELD_TYPE_INTEGER:
                    json.addProperty(column, cursor.getLong(i));
                    break;

                case Cursor.FIELD_TYPE_FLOAT:
                    json.addProperty(column, cursor.getDouble(i));
                    break;

                case Cursor.FIELD_TYPE_STRING:
                    json.addProperty(column, cursor.getString(i));
                    break;

                case Cursor.FIELD_TYPE_BLOB:
                    // Task 2: Chuyển đổi BLOB embedding thành JsonArray 192 float cho sinh viên
                    if ("embedding".equals(column)) {
                        byte[] blob = cursor.getBlob(i);
                        if (blob != null) {
                            float[] floats = FaceEmbeddingConverter.toFloatArray(blob);
                            if (floats == null) throw new IllegalArgumentException("Invalid local face embedding");
                            if (floats != null && floats.length == FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE) {
                                JsonArray jsonArray = new JsonArray();
                                for (float f : floats) {
                                    jsonArray.add(f);
                                }
                                json.add("face_embedding", jsonArray);
                            }
                        }
                    }
                    break;
            }
        }

        if (cursor.getColumnIndex("student_id") >= 0 && cursor.getColumnIndex("embedding") >= 0) {
            int photo = cursor.getColumnIndex("photo_path");
            if (photo >= 0) StudentPhotoCodec.addLocalPhoto(context, cursor.isNull(photo) ? null : cursor.getString(photo), json);
        }
        return json;
    }


    /** Vector-only repair patches leave newer server profile fields untouched. */
    public void prepareFaceRecovery(java.util.Map<String, SyncChange> remoteStudents) {
        prepareMediaRecovery(remoteStudents, true, false);
    }

    public void prepareMediaRecovery(java.util.Map<String, SyncChange> remoteStudents, boolean faces, boolean photos) {
        SQLiteDatabase db = dbHelper.getWritableDatabase();
        db.beginTransaction();
        try (Cursor c = db.rawQuery("SELECT student_id,uuid,embedding,photo_path FROM students WHERE embedding IS NOT NULL OR photo_path IS NOT NULL", null)) {
            while (c.moveToNext()) {
                SyncChange remote = remoteStudents.get(c.getString(1));
                if (remote == null || remote.isDelete() || hasLocalPendingChange(db, remote)) continue;
                JsonObject patch = new JsonObject();
                patch.addProperty("student_id", c.getString(0));
                JsonElement stored = remote.getPayload().get("face_embedding");
                if (faces && !c.isNull(2) && (stored == null || stored.isJsonNull())) {
                    float[] vector = FaceEmbeddingConverter.toFloatArray(c.getBlob(2));
                    if (vector == null) throw new IllegalArgumentException("Invalid local face embedding");
                    JsonArray array = new JsonArray();
                    for (float component : vector) array.add(new com.google.gson.JsonPrimitive(component));
                    patch.add("face_embedding", array);
                }
                JsonElement remotePhoto = remote.getPayload().get("photo_base64");
                JsonElement deletedPhoto = remote.getPayload().get("photo_deleted");
                boolean photoDeleted = deletedPhoto != null && deletedPhoto.isJsonPrimitive()
                        && deletedPhoto.getAsJsonPrimitive().isBoolean() && deletedPhoto.getAsBoolean();
                if (photos && !photoDeleted && !c.isNull(3) && (remotePhoto == null || remotePhoto.isJsonNull()))
                    StudentPhotoCodec.addLocalPhoto(context, c.getString(3), patch);
                if (patch.entrySet().size() == 1) continue;
                patch.addProperty("media_backfill", true);
                ContentValues outbox = new ContentValues();
                outbox.put("uuid", c.getString(1));
                outbox.put("table_name", "students");
                outbox.put("operation", "UPDATE");
                outbox.put("payload", patch.toString());
                outbox.put("updated_at", Math.max(System.currentTimeMillis(), remote.getUpdatedAt() + 1));
                db.insertOrThrow("sync_outbox", null, outbox);
            }
            dbHelper.setLastSeq(0);
            db.setTransactionSuccessful();
        } finally { db.endTransaction(); }
    }

    private boolean isCheckinHash(String table, JsonElement value) {
        return "students".equals(table) && value != null && value.isJsonPrimitive()
                && value.getAsJsonPrimitive().isString()
                && CheckinCredential.isSyncHash(value.getAsString());
    }

    private boolean hasNewerRecreatedRow(SQLiteDatabase db, SyncChange change) {
        JsonObject payload = change.getPayload();
        String table = change.getTableName();
        if ((!"students".equals(table) && !"enrollments".equals(table))
                || change.getUpdatedAt() <= 0 || payload == null) {
            return false;
        }
        String[] naturalKey = naturalKey(table, payload);
        if (naturalKey == null) return false;
        List<String> args = new ArrayList<>(Arrays.asList(naturalKey).subList(1, naturalKey.length));
        args.add(change.getUuid());
        args.add(String.valueOf(change.getUpdatedAt()));
        // A delayed tombstone belongs to the old UUID, not a newer re-enrollment
        // sharing the same student/subject key, even after its outbox was sent.
        try (Cursor cursor = db.query(table, new String[]{"uuid"},
                naturalKey[0] + " AND uuid <> ? AND updated_at > ?",
                args.toArray(new String[0]), null, null, null, "1")) {
            return cursor.moveToFirst();
        }
    }

    private void deleteRemoteChange(
            SQLiteDatabase db,
            SyncChange change
    ) {
        if (hasNewerRecreatedRow(db, change)) return;

        JsonObject payload = change.getPayload();
        if (payload != null && "students".equals(change.getTableName())
                && payload.has("student_id")) {
            String id = payload.get("student_id").getAsString();
            db.delete("checkin_history", "student_id = ?", new String[]{id});
            db.delete("enrollments", "student_id = ?", new String[]{id});
        }
        if (payload != null && "subjects".equals(change.getTableName())
                && payload.has("subject_id")) {
            String id = payload.get("subject_id").getAsString();
            db.delete("checkin_history", "subject_id = ?", new String[]{id});
            db.delete("enrollments", "subject_id = ?", new String[]{id});
            db.delete("email_recipients", "subject_id = ?", new String[]{id});
        }
        int deleted = db.delete(
                change.getTableName(),
                "uuid = ?",
                new String[]{change.getUuid()}
        );
        if (deleted == 0 && payload != null) {
            String[] naturalKey = naturalKey(change.getTableName(), payload);
            if (naturalKey != null) {
                db.delete(change.getTableName(), naturalKey[0],
                        java.util.Arrays.copyOfRange(naturalKey, 1, naturalKey.length));
            }
        }
    }


    private void upsertRemoteChange(
            SQLiteDatabase db,
            SyncChange change
    ) {
        String table = change.getTableName();
        String uuid = change.getUuid();
        JsonObject payload = change.getPayload();

        if (!SYNC_TABLES.contains(table)) {
            throw new IllegalArgumentException(
                    "Unsupported sync table: " + table
            );
        }

        if (uuid == null || uuid.trim().isEmpty() || payload == null) {
            throw new IllegalArgumentException(
                    "Missing uuid or payload"
            );
        }

        if ("enrollments".equals(table)
                && payload.has("student") && payload.get("student").isJsonObject()) {
            JsonObject student = payload.getAsJsonObject("student");
            if (student.has("uuid") && !student.get("uuid").isJsonNull()) {
                SyncChange parent = new SyncChange(student.get("uuid").getAsString(),
                        student.get("uuid").getAsString(), "students", "INSERT",
                        student, change.getUpdatedAt());
                if (!hasLocalPendingChange(db, parent)) upsertRemoteChange(db, parent);
            }
        }

        // The server returns the latest state of each row. A parent that was
        // deleted after its children may appear only as a tombstone in this
        // pull page. SQLite cannot retain those orphan child rows.
        if (("enrollments".equals(table) || "checkin_history".equals(table))
                && (!parentExists(db, "students", "student_id", payload)
                || !parentExists(db, "subjects", "subject_id", payload))) {
            if (change.getSeq() != null) {
                ContentValues deferred = new ContentValues();
                deferred.put("seq", change.getSeq());
                deferred.put("change_json", SYNC_JSON.toJson(change));
                db.insertWithOnConflict("sync_deferred", null, deferred,
                        SQLiteDatabase.CONFLICT_REPLACE);
            }
            return;
        }
        if ("email_recipients".equals(table)
                && !parentExists(db, "subjects", "subject_id", payload)) {
            if (change.getSeq() != null) {
                ContentValues deferred = new ContentValues();
                deferred.put("seq", change.getSeq());
                deferred.put("change_json", SYNC_JSON.toJson(change));
                db.insertWithOnConflict("sync_deferred", null, deferred,
                        SQLiteDatabase.CONFLICT_REPLACE);
            }
            return;
        }

        // Kiểm tra dữ liệu đã tồn tại theo UUID chưa
        boolean exists;
        String where = "uuid = ?";
        String[] whereArgs = new String[]{uuid};

        try (Cursor cursor = db.query(
                table,
                new String[]{"uuid"},
                "uuid = ?",
                new String[]{uuid},
                null,
                null,
                null
        )) {
            exists = cursor.moveToFirst();
        }

        // A second device may already have the same business row with a
        // locally generated UUID (for example the seeded admin account).
        if (!exists) {
            String[] naturalKey = naturalKey(table, payload);
            if (naturalKey != null) {
                try (Cursor cursor = db.query(table, new String[]{"uuid"},
                        naturalKey[0], java.util.Arrays.copyOfRange(naturalKey, 1, naturalKey.length),
                        null, null, null, "1")) {
                    if (cursor.moveToFirst()) {
                        exists = true;
                        where = naturalKey[0];
                        whereArgs = java.util.Arrays.copyOfRange(naturalKey, 1, naturalKey.length);
                    }
                }
            }
        }

        // Chỉ lấy các cột thật sự tồn tại trong SQLite
        Set<String> allowedColumns = getTableColumns(db, table);

        ContentValues values = new ContentValues();

        for (String key : payload.keySet()) {

            // A path received from another phone is never a readable avatar on this device.
            if ("students".equals(table) && "photo_path".equals(key)) continue;

            if (!allowedColumns.contains(key)) {
                continue;
            }

            if (isRestrictedColumn(key)) {
                if ("checkin_password".equals(key) && isCheckinHash(table, payload.get(key))) {
                    values.put(key, payload.get(key).getAsString());
                }
                continue;
            }

            // UUID và thời gian lấy từ SyncChange
            if ("uuid".equals(key) || "updated_at".equals(key)) {
                continue;
            }

            if ("checkin_id".equals(key) || "email_id".equals(key)) {
                continue;
            }

            JsonElement element = payload.get(key);

            if (element == null || element.isJsonNull()) {
                values.putNull(key);
            } else if (element.isJsonPrimitive()) {
                if (element.getAsJsonPrimitive().isBoolean()) {
                    values.put(key, element.getAsBoolean() ? 1 : 0);
                } else if (element.getAsJsonPrimitive().isNumber()) {
                    String number = element.getAsString();

                    if (number.matches("-?\\d+")) {
                        values.put(key, Long.parseLong(number));
                    } else {
                        values.put(key, Double.parseDouble(number));
                    }
                } else {
                    values.put(key, element.getAsString());
                }
            } else {
                throw new IllegalArgumentException(
                        "Unsupported JSON value for column: " + key
                );
            }
        }

        // A student synthesized from an enrollment has no sequence of its own.
        if (DatabaseHelper.TABLE_STUDENTS.equals(table)) {
            String cachedPhoto = StudentPhotoCodec.cacheRemotePhoto(context, uuid, payload);
            if (cachedPhoto != null) values.put("photo_path", cachedPhoto);
            else if (payload.has("photo_base64")) values.putNull("photo_path");
            JsonElement faceEmbedding = payload.get("face_embedding");
            if (faceEmbedding != null && !faceEmbedding.isJsonNull()) {
                byte[] embedding = decodeRemoteFaceEmbedding(faceEmbedding);
                if (embedding != null) {
                    values.put(DatabaseHelper.COL_FACE_EMBEDDING, embedding);
                } else {
                    throw new IllegalArgumentException("Invalid student face embedding during pull");
                }
            }
        }

        values.put("uuid", uuid);
        values.put("updated_at", change.getUpdatedAt());

        // Teacher sync only includes the signed-in admin. A subject created
        // by another admin must not reference an admin absent from this scope.
        if ("subjects".equals(table)
                && values.getAsString(DatabaseHelper.COL_SUBJECT_CREATED_BY) != null) {
            try (Cursor creator = db.query("admin", new String[]{"admin_id"},
                    "admin_id=?", new String[]{values.getAsString(DatabaseHelper.COL_SUBJECT_CREATED_BY)},
                    null, null, null, "1")) {
                if (!creator.moveToFirst()) values.putNull(DatabaseHelper.COL_SUBJECT_CREATED_BY);
            }
        }

        if ("subjects".equals(table)
                && values.getAsString(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID) != null) {
            try (Cursor instructor = db.query("admin", new String[]{"admin_id"},
                    "admin_id=?", new String[]{values.getAsString(DatabaseHelper.COL_SUBJECT_INSTRUCTOR_ID)},
                    null, null, null, "1")) {
                if (!instructor.moveToFirst()) {
                    if (change.getSeq() != null) {
                        ContentValues deferred = new ContentValues();
                        deferred.put("seq", change.getSeq());
                        deferred.put("change_json", SYNC_JSON.toJson(change));
                        db.insertWithOnConflict("sync_deferred", null, deferred, SQLiteDatabase.CONFLICT_REPLACE);
                    }
                    return;
                }
            }
        }

        if (exists) {
            int updated = db.update(
                    table,
                    values,
                    where,
                    whereArgs
            );

            if (updated != 1) {
                throw new IllegalStateException(
                        "Failed to update " + table + ": " + uuid
                );
            }

        } else {
            long inserted = db.insertOrThrow(
                    table,
                    null,
                    values
            );

            if (inserted == -1) {
                throw new IllegalStateException(
                        "Failed to insert " + table + ": " + uuid
                );
            }
        }
    }

    private static byte[] decodeRemoteFaceEmbedding(JsonElement element) {
        if (!element.isJsonArray()) {
            return null;
        }
        JsonArray array = element.getAsJsonArray();
        if (array.size() != FaceEmbeddingConverter.EXPECTED_EMBEDDING_SIZE) {
            return null;
        }

        float[] embedding = new float[array.size()];
        for (int i = 0; i < embedding.length; i++) {
            JsonElement component = array.get(i);
            if (!component.isJsonPrimitive() || !component.getAsJsonPrimitive().isNumber()) {
                return null;
            }

            float value;
            try {
                value = component.getAsFloat();
            } catch (NumberFormatException e) {
                return null;
            }
            if (Float.isNaN(value) || Float.isInfinite(value)) {
                return null;
            }
            embedding[i] = value;
        }
        return FaceEmbeddingConverter.fromFloatArray(embedding);
    }

    private static int getTablePriority(String table) {
        if ("admin".equals(table)) return 1;
        if ("subjects".equals(table)) return 2;
        if ("students".equals(table)) return 3;
        if ("enrollments".equals(table)) return 4;
        if ("checkin_history".equals(table)) return 5;
        if ("email_recipients".equals(table)) return 6;
        return 99;
    }

    private boolean parentExists(SQLiteDatabase db, String table, String column, JsonObject payload) {
        JsonElement id = payload.get(column);
        if (id == null || id.isJsonNull() || !id.isJsonPrimitive()) return false;
        try (Cursor cursor = db.query(table, new String[]{column}, column + " = ?",
                new String[]{id.getAsString()}, null, null, null, "1")) {
            return cursor.moveToFirst();
        }
    }
    private String[] naturalKey(String table, JsonObject payload) {
        if ("admin".equals(table)) return key(payload, "admin_id");
        if ("subjects".equals(table)) return key(payload, "subject_id");
        if ("students".equals(table)) return key(payload, "student_id");
        if ("enrollments".equals(table)) return key(payload, "student_id", "subject_id");
        if ("email_recipients".equals(table)) return key(payload, "subject_id", "email_address");
        return null;
    }
    private String[] key(JsonObject payload, String... columns) {
        String[] result = new String[columns.length + 1];
        StringBuilder clause = new StringBuilder();
        for (int i = 0; i < columns.length; i++) {
            JsonElement value = payload.get(columns[i]);
            if (value == null || value.isJsonNull() || !value.isJsonPrimitive()) return null;
            if (i > 0) clause.append(" AND ");
            clause.append(columns[i]).append(" = ?");
            result[i + 1] = value.getAsString();
        }
        result[0] = clause.toString();
        return result;
    }
    private Set<String> getTableColumns(
            SQLiteDatabase db,
            String table
    ) {
        Set<String> columns = new HashSet<>();

        try (Cursor cursor = db.rawQuery(
                "PRAGMA table_info(" + table + ")",
                null
        )) {
            int nameIndex = cursor.getColumnIndexOrThrow("name");

            while (cursor.moveToNext()) {
                columns.add(cursor.getString(nameIndex));
            }
        }

        return columns;
    }
    private boolean isRestrictedColumn(String column) {
        return "password".equals(column)
                || "reset_token".equals(column)
                || "checkin_password".equals(column)
                || "face_embedding".equals(column)
                || "embedding".equals(column);
    }

    private boolean hasLocalPendingChange(
            SQLiteDatabase db,
            SyncChange change
    ) {
        String table = change.getTableName();
        String uuid = change.getUuid();
        String[] naturalKey = change.getPayload() == null
                ? null : naturalKey(table, change.getPayload());
        String condition = "uuid = ?";
        List<String> args = new ArrayList<>();
        args.add(table);
        args.add(uuid);
        if (naturalKey != null) {
            condition += " OR uuid IN (SELECT uuid FROM " + table + " WHERE " + naturalKey[0] + ")";
            args.addAll(Arrays.asList(naturalKey).subList(1, naturalKey.length));
        }
        try (Cursor cursor = db.rawQuery(
                "SELECT 1 FROM sync_outbox " +
                        "WHERE table_name = ? AND status IN ('PENDING', 'FAILED') " +
                        "AND (" + condition + ") " +
                        "LIMIT 1",
                args.toArray(new String[0])
        )) {
            return cursor.moveToFirst();
        }
    }
    private JsonObject sanitizePushPayload(
            String tableName,
            JsonObject payload,
            boolean includePassword
    ) {
        if (payload == null) {
            throw new IllegalArgumentException(
                    "Payload cannot be null: " + tableName
            );
        }

        JsonObject sanitized = payload.deepCopy();
        if ("students".equals(tableName)) sanitized.remove("photo_path");

        if (includePassword && "admin".equals(tableName) && sanitized.has("password")
                && !sanitized.get("password").isJsonNull()) {
            String value = sanitized.get("password").getAsString();
            if (!value.isEmpty() && !PasswordHash.isHash(value)) {
                sanitized.addProperty("password", PasswordHash.create(value));
            }
        } else {
            sanitized.remove("password");
        }
        sanitized.remove("reset_token");
        JsonElement checkinPassword = sanitized.get("checkin_password");
        if (!isCheckinHash(tableName, checkinPassword)) {
            sanitized.remove("checkin_password");
            if ("students".equals(tableName) && checkinPassword != null
                    && checkinPassword.isJsonPrimitive() && checkinPassword.getAsJsonPrimitive().isString()) {
                String value = checkinPassword.getAsString();
                if (!value.isEmpty() && !PasswordHash.isHash(value) && !CheckinCredential.encoded(value)) {
                    sanitized.addProperty("checkin_password", PasswordHash.create(value));
                }
            }
        }
        if ("students".equals(tableName) && sanitized.has("face_embedding")) {
            if (decodeRemoteFaceEmbedding(sanitized.get("face_embedding")) == null) {
                throw new IllegalArgumentException("Invalid student face embedding during push");
            }
        } else {
            sanitized.remove("face_embedding");
        }
        sanitized.remove("embedding");

        return sanitized;
    }
}
