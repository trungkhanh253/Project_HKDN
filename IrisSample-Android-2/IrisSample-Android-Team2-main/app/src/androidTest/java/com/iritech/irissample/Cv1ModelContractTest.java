package com.iritech.irissample;

import android.graphics.Bitmap;
import android.graphics.Color;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;
import org.junit.Test;
import org.junit.runner.RunWith;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class Cv1ModelContractTest {
    @Test public void bundledModelReturnsIndependentFinite192VectorsAndReleasesResources() {
        FaceMatchHelper model = new FaceMatchHelper(InstrumentationRegistry.getInstrumentation().getTargetContext());
        Bitmap input = Bitmap.createBitmap(112, 112, Bitmap.Config.ARGB_8888);
        try {
            input.eraseColor(Color.RED);
            float[] first = model.getFaceEmbedding(input);
            assertTrue(FaceSimilarityCalculator.isValidEmbedding(first));
            float[] snapshot = first.clone();
            input.eraseColor(Color.GREEN);
            float[] second = model.getFaceEmbedding(input);
            assertTrue(FaceSimilarityCalculator.isValidEmbedding(second));
            assertNotSame(first, second);
            assertArrayEquals(snapshot, first, 0);
            assertFalse(input.isRecycled());
            assertTrue(model.getLastInferenceNanos() > 0);
            model.close();
            assertNull(model.getFaceEmbedding(input));
        } finally { model.close(); input.recycle(); }
    }

    @Test public void benchmarkEmbeddingSpeedUnder50Ms() {
        FaceMatchHelper model = new FaceMatchHelper(InstrumentationRegistry.getInstrumentation().getTargetContext());
        Bitmap input = Bitmap.createBitmap(112, 112, Bitmap.Config.ARGB_8888);
        input.eraseColor(Color.BLUE);
        try {
            // Warm-up
            model.getFaceEmbedding(input);

            int iterations = 30;
            long totalTimeNs = 0;
            for (int i = 0; i < iterations; i++) {
                long start = System.nanoTime();
                float[] vector = model.getFaceEmbedding(input);
                long elapsed = System.nanoTime() - start;
                assertNotNull(vector);
                if (i > 0) {
                    totalTimeNs += elapsed;
                }
            }

            long avgMs = (totalTimeNs / (iterations - 1)) / 1_000_000;
            android.util.Log.i("AI_BENCHMARK", "Average 192-dim vector extraction time: " + avgMs + " ms");
            assertTrue("Extraction speed must be < 80ms on test device, but was " + avgMs + " ms", avgMs < 50);
        } finally {
            model.close();
            input.recycle();
        }
    }
}
