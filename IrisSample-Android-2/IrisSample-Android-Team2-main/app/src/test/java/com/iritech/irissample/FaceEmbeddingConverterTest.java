package com.iritech.irissample;

import com.iritech.irissample.database.face.FaceEmbeddingConverter;

import org.junit.Test;

import static org.junit.Assert.*;

public class FaceEmbeddingConverterTest {
    @Test public void testZeroVectorRejected() {
        assertNull(FaceEmbeddingConverter.fromFloatArray(new float[192]));
        assertNull(FaceEmbeddingConverter.toFloatArray(new byte[768]));
    }

    @Test public void testCorruptFiniteSizeBlobRejected() {
        byte[] bytes = new byte[768];
        java.nio.ByteBuffer.wrap(bytes).order(java.nio.ByteOrder.LITTLE_ENDIAN).putFloat(Float.NaN);
        assertNull(FaceEmbeddingConverter.toFloatArray(bytes));
    }

    @Test
    public void testRoundtripConversion() {
        float[] original = new float[192];
        for (int i = 0; i < original.length; i++) {
            original[i] = (float) (i * 0.12345 - 10.0);
        }

        byte[] blob = FaceEmbeddingConverter.fromFloatArray(original);
        assertNotNull(blob);
        assertEquals(768, blob.length); // 192 * 4 bytes

        float[] restored = FaceEmbeddingConverter.toFloatArray(blob);
        assertNotNull(restored);
        assertEquals(original.length, restored.length);

        for (int i = 0; i < original.length; i++) {
            assertEquals(original[i], restored[i], 0.000001f);
        }
    }

    @Test
    public void testConvertNullReturnsNull() {
        assertNull(FaceEmbeddingConverter.fromFloatArray(null));
        assertNull(FaceEmbeddingConverter.toFloatArray(null));
    }

    @Test
    public void testConvertWrongLengthReturnsNull() {
        float[] shortArray = new float[100];
        assertNull(FaceEmbeddingConverter.fromFloatArray(shortArray));

        byte[] wrongBytes = new byte[500];
        assertNull(FaceEmbeddingConverter.toFloatArray(wrongBytes));
    }

    @Test
    public void testConvertNaNReturnsNull() {
        float[] nanArray = new float[192];
        nanArray[5] = Float.NaN;
        assertNull(FaceEmbeddingConverter.fromFloatArray(nanArray));
    }

    @Test
    public void testConvertInfinityReturnsNull() {
        float[] infArray = new float[192];
        infArray[10] = Float.POSITIVE_INFINITY;
        assertNull(FaceEmbeddingConverter.fromFloatArray(infArray));
    }
}
