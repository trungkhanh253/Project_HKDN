package com.iritech.irissample;

import com.iritech.irissample.database.face.FaceSimilarityCalculator;
import java.util.Arrays;
import java.util.Locale;
import org.junit.Test;
import static org.junit.Assert.*;

public class FaceCosineJvmBenchmarkTest {
    private static final int WARMUP = 1000;
    private static final int SAMPLES = 6000;

    @Test public void measuresIdenticalAndOrthogonalSyntheticVectors() {
        float[] a = new float[FaceSimilarityCalculator.VECTOR_DIMENSION];
        float[] b = new float[FaceSimilarityCalculator.VECTOR_DIMENSION];
        a[0] = 1f;
        b[1] = 1f;
        assertEquals(1.0, FaceSimilarityCalculator.calculateCosineSimilarity(a, a), 0.0);
        assertEquals(0.0, FaceSimilarityCalculator.calculateCosineSimilarity(a, b), 0.0);
        measure("same", a, a);
        measure("different", a, b);
    }

    private void measure(String scenario, float[] a, float[] b) {
        for (int i = 0; i < WARMUP; i++) FaceSimilarityCalculator.calculateCosineSimilarity(a, b);
        long[] elapsed = new long[SAMPLES];
        double consumed = 0;
        for (int i = 0; i < SAMPLES; i++) {
            long start = System.nanoTime();
            consumed += FaceSimilarityCalculator.calculateCosineSimilarity(a, b);
            elapsed[i] = System.nanoTime() - start;
        }
        assertTrue(Double.isFinite(consumed));
        Arrays.sort(elapsed);
        System.out.printf(Locale.US,
                "JVM_COSINE_192 scenario=%s warmup=%d samples=%d median_us=%.3f p95_us=%.3f min_us=%.3f max_us=%.3f java=%s os=%s cores=%d%n",
                scenario, WARMUP, SAMPLES, elapsed[SAMPLES / 2] / 1000.0,
                elapsed[(int) Math.ceil(SAMPLES * 0.95) - 1] / 1000.0,
                elapsed[0] / 1000.0, elapsed[SAMPLES - 1] / 1000.0,
                System.getProperty("java.version"), System.getProperty("os.name"), Runtime.getRuntime().availableProcessors());
    }
}
