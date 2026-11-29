package com.iritech.irissample;

import com.iritech.irissample.database.face.*;
import org.junit.Test;
import java.util.*;
import static org.junit.Assert.*;

/** Tests call the production matcher, rather than a separate simulated implementation. */
public class FaceDuplicateDetectionTest {
    private float[] vector(int axis) { float[] v = new float[192]; v[axis] = 1f; return v; }
    private FaceEmbeddingEntity face(String id, String type, float[] vector) {
        return new FaceEmbeddingEntity(id, type, id, "/missing/photo.jpg",
                FaceEmbeddingConverter.fromFloatArray(vector), 0);
    }
    @Test public void emptyDatabase() {
        assertFalse(FaceMatcher.findBestMatch(vector(0), Collections.emptyList(), "students", null).isDuplicate());
    }
    @Test public void duplicateWorksWithoutPhotoFile() {
        DuplicateCheckResult r = FaceMatcher.findBestMatch(vector(0),
                Collections.singletonList(face("S1", "students", vector(0))), "students", null);
        assertTrue(r.isDuplicate()); assertEquals("S1", r.getMatchedEntityId());
    }
    @Test public void differentFacesDoNotMatch() {
        assertFalse(FaceMatcher.findBestMatch(vector(0),
                Collections.singletonList(face("S1", "students", vector(1))), "students", null).isDuplicate());
    }
    @Test public void excludesOnlySelfInSelectedType() {
        List<FaceEmbeddingEntity> faces = Arrays.asList(face("same", "students", vector(0)), face("same", "admins", vector(0)));
        assertFalse(FaceMatcher.findBestMatch(vector(0), faces, "students", "same").isDuplicate());
        assertTrue(FaceMatcher.findBestMatch(vector(0), faces, "admins", null).isDuplicate());
    }
    @Test public void userTypesStayIsolated() {
        assertFalse(FaceMatcher.findBestMatch(vector(0),
                Collections.singletonList(face("A1", "admins", vector(0))), "students", null).isDuplicate());
    }
    @Test public void findsBestRatherThanFirstAboveThreshold() {
        float[] close = vector(0); close[1] = 0.5f;
        DuplicateCheckResult r = FaceMatcher.findBestMatch(vector(0),
                Arrays.asList(face("near", "students", close), face("best", "students", vector(0))), "students", null);
        assertEquals("best", r.getMatchedEntityId()); assertEquals(1.0, r.getSimilarity(), 1e-12);
    }
    @Test public void corruptStoredBlobIsSkipped() {
        FaceEmbeddingEntity bad = new FaceEmbeddingEntity("bad", "students", null, null, new byte[17], 0);
        assertEquals("good", FaceMatcher.findBestMatch(vector(0),
                Arrays.asList(bad, face("good", "students", vector(0))), "students", null).getMatchedEntityId());
    }
    @Test public void invalidQueryFailsClosed() {
        for (float[] bad : Arrays.asList(null, new float[191], new float[192], new float[]{Float.NaN})) {
            assertThrows(IllegalArgumentException.class,
                    () -> FaceMatcher.findBestMatch(bad, Collections.emptyList(), "students", null));
        }
    }
    @Test public void thousandVectorsFindLastMatch() {
        List<FaceEmbeddingEntity> faces = new ArrayList<>();
        for (int i = 0; i < 999; i++) faces.add(face("S" + i, "students", vector(1 + i % 191)));
        faces.add(face("target", "students", vector(0)));
        assertEquals("target", FaceMatcher.findBestMatch(vector(0), faces, "students", null).getMatchedEntityId());
    }
}
