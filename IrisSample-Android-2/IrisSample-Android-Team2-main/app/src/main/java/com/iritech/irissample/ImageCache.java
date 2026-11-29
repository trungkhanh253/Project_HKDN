package com.iritech.irissample;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;
import java.io.File;

/**
 * Bộ nhớ đệm ảnh (RAM Memory Cache) bằng LruCache chuẩn của Android.
 * Giúp tải avatar và ảnh sinh viên, admin siêu tốc (0ms disk I/O khi cuộn),
 * chống giật lag (frame drop / jank) trên màn hình 90Hz/120Hz của điện thoại Android hiện nay.
 */
public final class ImageCache {

    // Cấp phát 1/8 dung lượng heap tối đa của ứng dụng cho cache ảnh
    private static final int MAX_CACHE_SIZE_BYTES = (int) (Runtime.getRuntime().maxMemory() / 8);

    private static final LruCache<String, Bitmap> sMemoryCache = new LruCache<String, Bitmap>(MAX_CACHE_SIZE_BYTES) {
        @Override
        protected int sizeOf(String key, Bitmap bitmap) {
            return bitmap.getByteCount();
        }
    };

    private ImageCache() {
    }

    public static Bitmap get(String path) {
        if (path == null) return null;
        return sMemoryCache.get(path);
    }

    public static void put(String path, Bitmap bitmap) {
        if (path != null && bitmap != null) {
            sMemoryCache.put(path, bitmap);
        }
    }

    /**
     * Tải thumbnail ảnh với bộ đệm bộ nhớ đệm RAM.
     * Sử dụng RGB_565 tiết kiệm 50% RAM so với ARGB_8888.
     */
    public static Bitmap loadThumbnail(String path, int sampleSize) {
        if (path == null || path.isEmpty()) return null;

        Bitmap cached = get(path);
        if (cached != null && !cached.isRecycled()) {
            return cached;
        }

        File file = new File(path);
        if (!file.exists()) return null;

        try {
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = sampleSize > 0 ? sampleSize : 4;
            opts.inPreferredConfig = Bitmap.Config.RGB_565;
            Bitmap bitmap = BitmapFactory.decodeFile(path, opts);
            if (bitmap != null) {
                put(path, bitmap);
            }
            return bitmap;
        } catch (Throwable t) {
            return null;
        }
    }

    /**
     * Tải ảnh an toàn theo kích thước yêu cầu, tự động tính inSampleSize và nén RGB_565
     * giúp giảm 50% RAM, lưu vào LruCache và chống hoàn toàn lỗi OutOfMemoryError.
     */
    public static Bitmap loadBitmapSafe(String path, int reqWidth, int reqHeight) {
        if (path == null || path.isEmpty()) return null;

        String cacheKey = path + "_" + reqWidth + "x" + reqHeight;
        Bitmap cached = get(cacheKey);
        if (cached != null && !cached.isRecycled()) {
            return cached;
        }

        File file = new File(path);
        if (!file.exists()) return null;

        try {
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(path, options);

            int inSampleSize = 1;
            if (options.outHeight > reqHeight || options.outWidth > reqWidth) {
                final int halfHeight = options.outHeight / 2;
                final int halfWidth = options.outWidth / 2;
                while ((halfHeight / inSampleSize) >= reqHeight && (halfWidth / inSampleSize) >= reqWidth) {
                    inSampleSize *= 2;
                }
            }

            options.inSampleSize = Math.max(1, inSampleSize);
            options.inJustDecodeBounds = false;
            options.inPreferredConfig = Bitmap.Config.RGB_565;

            Bitmap bitmap = BitmapFactory.decodeFile(path, options);
            if (bitmap != null) {
                put(cacheKey, bitmap);
            }
            return bitmap;
        } catch (Throwable t) {
            return null;
        }
    }

    public static void clear() {
        sMemoryCache.evictAll();
    }
}
