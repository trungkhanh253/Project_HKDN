package com.iritech.irissample.database.face;

import java.util.List;

/** Pure production matching path, shared by local regression tests and CV03. */
public final class FaceMatcher {
    private FaceMatcher() { }
    public static DuplicateCheckResult findBestMatch(float[] query, List<FaceEmbeddingEntity> candidates,
                                                      String userType, String excludeId) {
        if (!FaceSimilarityCalculator.isValidEmbedding(query)) {
            throw new IllegalArgumentException("Expected a finite, non-zero float[192]");
        }
        FaceEmbeddingEntity best = null;
        double bestScore = -Double.MAX_VALUE;
        for (FaceEmbeddingEntity candidate : candidates) {
            if (userType != null && !userType.equals(candidate.getUserType())) continue;
            if (excludeId != null && excludeId.equals(candidate.getEntityId())
                    && userType != null && userType.equals(candidate.getUserType())) continue;
            float[] stored = FaceEmbeddingConverter.toFloatArray(candidate.getEmbeddingBlob());
            if (stored == null) continue;
            double score = FaceSimilarityCalculator.calculateCosineSimilarity(query, stored);
            if (score > bestScore) { best = candidate; bestScore = score; }
        }
        if (best == null) return DuplicateCheckResult.noDuplicate();
        return new DuplicateCheckResult(bestScore >= FaceSimilarityCalculator.SIMILARITY_THRESHOLD,
                best.getEntityId(), best.getFullName(), bestScore);
    }
}
