package com.iritech.irissample.sync.data;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.Base64;
import com.google.gson.JsonObject;
import com.google.gson.JsonNull;
import java.io.*;
import java.security.MessageDigest;
import java.util.Locale;

/** Avatar bytes travel through authenticated sync; foreign device paths never identify local files. */
public final class StudentPhotoCodec {
    public static final int MAX_BYTES = 256 * 1024;
    private StudentPhotoCodec() { }

    public static String sha256(byte[] data) {
        try {
            StringBuilder result = new StringBuilder();
            for (byte b : MessageDigest.getInstance("SHA-256").digest(data))
                result.append(String.format(Locale.ROOT, "%02x", b & 255));
            return result.toString();
        } catch (java.security.NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
    }

    private static byte[] read(File file) throws IOException {
        if (file.length() > MAX_BYTES) throw new IOException("Ảnh quá lớn");
        try (InputStream in = new FileInputStream(file); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192]; int count;
            while ((count = in.read(buffer)) != -1) {
                if (out.size() + count > MAX_BYTES) throw new IOException("Ảnh quá lớn");
                out.write(buffer, 0, count);
            }
            return out.toByteArray();
        }
    }

    private static boolean inside(File file, File root) throws IOException {
        return root != null && file.getCanonicalPath().startsWith(root.getCanonicalPath() + File.separator);
    }

    public static void addLocalPhoto(Context context, String path, JsonObject payload) {
        if (path == null || path.isEmpty()) {
            payload.add("photo_base64", JsonNull.INSTANCE);
            payload.add("photo_sha256", JsonNull.INSTANCE);
            return;
        }
        File file = new File(path);
        if (!file.isFile()) return;
        try {
            if (!inside(file, context.getFilesDir()) && !inside(file, context.getExternalFilesDir(null))) return;
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inJustDecodeBounds = true; BitmapFactory.decodeFile(path, options);
            if (options.outWidth <= 0 || options.outHeight <= 0) throw new IOException("Không đọc được ảnh sinh viên");
            byte[] bytes;
            if ("image/jpeg".equals(options.outMimeType) && file.length() <= MAX_BYTES
                    && Math.max(options.outWidth, options.outHeight) <= 1024) {
                // Downloaded JPEGs are reused byte-for-byte: metadata edits do not recompress avatars.
                bytes = read(file);
            } else {
                options.inJustDecodeBounds = false; options.inSampleSize = 1;
                while (Math.max(options.outWidth, options.outHeight) / options.inSampleSize > 1024) options.inSampleSize *= 2;
                Bitmap bitmap = BitmapFactory.decodeFile(path, options);
                if (bitmap == null) throw new IOException("Không đọc được ảnh sinh viên");
                try {
                    float factor = Math.min(1f, 512f / Math.max(bitmap.getWidth(), bitmap.getHeight()));
                    Bitmap resized = Bitmap.createScaledBitmap(bitmap, Math.max(1, Math.round(bitmap.getWidth() * factor)),
                            Math.max(1, Math.round(bitmap.getHeight() * factor)), true);
                    try (ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                        if (!resized.compress(Bitmap.CompressFormat.JPEG, 85, out)) throw new IOException("Không mã hóa được ảnh");
                        bytes = out.toByteArray();
                    } finally { if (resized != bitmap) resized.recycle(); }
                } finally { bitmap.recycle(); }
            }
            if (bytes.length > MAX_BYTES) throw new IOException("Ảnh sinh viên vượt quá 256 KB");
            payload.addProperty("photo_base64", Base64.encodeToString(bytes, Base64.NO_WRAP));
            payload.addProperty("photo_sha256", sha256(bytes));
        } catch (IOException failure) { throw new IllegalArgumentException("Không thể chuẩn bị ảnh sinh viên để đồng bộ", failure); }
    }

    public static String cacheRemotePhoto(Context context, String uuid, JsonObject payload) {
        if (!payload.has("photo_base64") && !payload.has("photo_sha256")) return null;
        if (!payload.has("photo_base64") || !payload.has("photo_sha256"))
            throw new IllegalArgumentException("Thiếu dữ liệu hoặc mã kiểm tra ảnh sinh viên");
        if (payload.get("photo_base64").isJsonNull() && payload.get("photo_sha256").isJsonNull()) return null;
        try {
            if (!payload.get("photo_base64").isJsonPrimitive() || !payload.get("photo_base64").getAsJsonPrimitive().isString()
                    || !payload.get("photo_sha256").isJsonPrimitive()
                    || !payload.get("photo_sha256").getAsJsonPrimitive().isString()) throw new IOException("Ảnh không hợp lệ");
            String encoded = payload.get("photo_base64").getAsString();
            if (encoded.length() > 4 * ((MAX_BYTES + 2) / 3)) throw new IOException("Ảnh quá lớn");
            byte[] bytes = Base64.decode(encoded, Base64.DEFAULT);
            String hash = sha256(bytes);
            if (bytes.length > MAX_BYTES || !hash.equals(payload.get("photo_sha256").getAsString()))
                throw new IOException("Mã kiểm tra ảnh không khớp");
            BitmapFactory.Options bounds = new BitmapFactory.Options(); bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(bytes, 0, bytes.length, bounds);
            if (!"image/jpeg".equals(bounds.outMimeType) || bounds.outWidth <= 0 || bounds.outHeight <= 0
                    || Math.max(bounds.outWidth, bounds.outHeight) > 1024) throw new IOException("Ảnh không hợp lệ");
            Bitmap decoded = BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
            if (decoded == null) throw new IOException("Ảnh bị hỏng");
            decoded.recycle();
            File directory = new File(context.getFilesDir(), "synced-student-photos");
            if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Không tạo được bộ nhớ ảnh");
            File target = new File(directory, sha256(uuid.getBytes(java.nio.charset.StandardCharsets.UTF_8)) + "-" + hash + ".jpg");
            if (target.isFile() && hash.equals(sha256(read(target)))) return target.getAbsolutePath();
            File staged = File.createTempFile("download-", ".jpg", directory);
            try {
                try (FileOutputStream out = new FileOutputStream(staged)) { out.write(bytes); out.getFD().sync(); }
                if (!staged.renameTo(target)) throw new IOException("Không lưu được ảnh sinh viên");
            } finally { if (staged.isFile()) staged.delete(); }
            return target.getAbsolutePath();
        } catch (IOException | IllegalArgumentException failure) {
            throw new IllegalArgumentException("Không thể lưu ảnh sinh viên từ server", failure);
        }
    }
}
