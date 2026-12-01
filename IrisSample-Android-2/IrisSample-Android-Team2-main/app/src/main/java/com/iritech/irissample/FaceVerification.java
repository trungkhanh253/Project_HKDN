package com.iritech.irissample;

import android.graphics.Bitmap;
import com.iritech.irissample.database.face.FaceSimilarityCalculator;

/** Shared by live camera frames and device-level image pipeline tests. */
final class FaceVerification {
    static boolean matches(FaceMatchHelper model, float[] reference, Bitmap croppedFace) {
        return FaceSimilarityCalculator.isMatch(reference, model.getFaceEmbedding(croppedFace));
    }
}
