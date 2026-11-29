package com.iritech.irissample;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.net.Uri;
import androidx.exifinterface.media.ExifInterface;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** Bounded image decoding and staged files; an unsuccessful form save never replaces the old photo. */
public final class FacePhotoFiles {
    private FacePhotoFiles() { }
    public static Bitmap decode(Context context, Uri uri) throws IOException {
        BitmapFactory.Options opts = new BitmapFactory.Options();
        opts.inJustDecodeBounds = true;
        try (InputStream in = context.getContentResolver().openInputStream(uri)) {
            BitmapFactory.decodeStream(in, null, opts);
        }
        opts.inSampleSize = 1;
        while (Math.max(opts.outWidth, opts.outHeight) / opts.inSampleSize > 1600) opts.inSampleSize *= 2;
        opts.inJustDecodeBounds = false;
        Bitmap bitmap;
        try (InputStream in = context.getContentResolver().openInputStream(uri)) {
            bitmap = BitmapFactory.decodeStream(in, null, opts);
        }
        if (bitmap == null) throw new IOException("Không thể đọc ảnh");
        try (InputStream in = context.getContentResolver().openInputStream(uri)) {
            ExifInterface exif = new ExifInterface(in);
            Matrix matrix = new Matrix();
            if (exif.isFlipped()) matrix.postScale(-1, 1);
            matrix.postRotate(exif.getRotationDegrees());
            if (!matrix.isIdentity()) {
                Bitmap rotated = Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, true);
                if (rotated != bitmap) bitmap.recycle();
                bitmap = rotated;
            }
        } catch (IOException ignored) { /* Images without EXIF still decode normally. */ }
        return bitmap;
    }

    public static File directory(Context context, String type) throws IOException {
        File root = context.getExternalFilesDir(null);
        if (root == null) root = context.getFilesDir();
        File dir = new File(root, type);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Không thể tạo thư mục ảnh");
        return dir;
    }

    public static String stage(Context context, String type, Bitmap bitmap) throws IOException {
        File temp = File.createTempFile("temp_avatar_", ".jpg", directory(context, type));
        try (FileOutputStream out = new FileOutputStream(temp)) {
            if (!bitmap.compress(Bitmap.CompressFormat.JPEG, 90, out)) throw new IOException("Không thể ghi ảnh");
        } catch (IOException e) { temp.delete(); throw e; }
        return temp.getAbsolutePath();
    }

    public static String prepareCommit(Context context, String type, String staged) throws IOException {
        File file = File.createTempFile("avatar_", ".jpg", directory(context, type));
        try (InputStream in = new FileInputStream(staged); FileOutputStream out = new FileOutputStream(file)) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = in.read(buffer)) != -1) out.write(buffer, 0, read);
        } catch (IOException e) { file.delete(); throw e; }
        return file.getAbsolutePath();
    }

    public static void deleteTemp(String path) {
        if (path != null && new File(path).getName().startsWith("temp_avatar_")) new File(path).delete();
    }
}
