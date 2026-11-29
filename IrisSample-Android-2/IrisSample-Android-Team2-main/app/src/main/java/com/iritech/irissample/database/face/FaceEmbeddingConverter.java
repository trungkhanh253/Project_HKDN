package com.iritech.irissample.database.face;

import androidx.room.TypeConverter;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/**
 * TypeConverter cho Room: Chuyển đổi giữa float[] (192 vector) và byte[] (BLOB).
 * BLOB is a compact binary encoding, NOT encryption.
 */
public class FaceEmbeddingConverter {

    public static final int EXPECTED_EMBEDDING_SIZE = 192;
    public static final int EXPECTED_BYTE_SIZE = EXPECTED_EMBEDDING_SIZE * 4; // 768 bytes

    @TypeConverter
    public static byte[] fromFloatArray(float[] embedding) {
        if (embedding == null) {
            return null;
        }

        // Kiểm tra tính hợp lệ của mảng vector (kích thước, NaN, Infinity)
        if (!FaceSimilarityCalculator.isValidEmbedding(embedding)) {
            return null;
        }

        for (float v : embedding) {
            if (Float.isNaN(v) || Float.isInfinite(v)) {
                return null;
            }
        }

        ByteBuffer buffer = ByteBuffer.allocate(EXPECTED_BYTE_SIZE);
        buffer.order(ByteOrder.LITTLE_ENDIAN);
        for (float v : embedding) {
            buffer.putFloat(v);
        }
        return buffer.array();
    }

    @TypeConverter
    public static float[] toFloatArray(byte[] bytes) {
        if (bytes == null || bytes.length != EXPECTED_BYTE_SIZE) {
            return null;
        }

        ByteBuffer buffer = ByteBuffer.wrap(bytes);
        buffer.order(ByteOrder.LITTLE_ENDIAN);

        float[] floats = new float[EXPECTED_EMBEDDING_SIZE];
        for (int i = 0; i < EXPECTED_EMBEDDING_SIZE; i++) {
            float val = buffer.getFloat();
            if (Float.isNaN(val) || Float.isInfinite(val)) {
                return null; // Dữ liệu bị lỗi hỏng
            }
            floats[i] = val;
        }
        return FaceSimilarityCalculator.isValidEmbedding(floats) ? floats : null;
    }
}
